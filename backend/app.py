"""
Thinx - Flask Backend API
Human Trafficking Research Platform
Connection Manager

This backend provides a RESTful API for managing AllegroGraph connections,
executing SPARQL queries, and mapping CSV/Excel data to the Common Data Model (CDM)
using local AI. All data processing is GDPR-compliant and happens on-premises.

CDM is defined in hds_cdm.ttl and models.py
"""

from flask import Flask, request, jsonify
from flask_cors import CORS
import os
import json
from pathlib import Path
from datetime import datetime
from werkzeug.exceptions import HTTPException
from flask import g
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from data_protection import protect_results
import config
import hashlib
import hmac
from models import Connection, ConnectionManager, UserManager
from utils.allegrograph import AllegroGraphClient
from utils.ai_mapper import SmartMapper
from utils.fair_data_point import FairDataPointClient
from dt2_mapping_record import save_mapping_decision, apply_with_decision_record

app = Flask(__name__)
app.config['SECRET_KEY'] = config.SECRET_KEY
_token_signer = URLSafeTimedSerializer(config.SECRET_KEY, salt='thinx-auth-v1')

IS_PRODUCTION = os.getenv('FLASK_ENV', 'production') == 'production'

# Enable CORS for the Vue.js frontend. The allowed origins come from the
# environment so that a deployment on a server does not need a code change
# (finding L2). Authentication uses a Bearer token in the Authorization header (D-S2, D-A1).
CORS(app,
     resources={r"/api/*": {
         "origins": [o.strip() for o in os.getenv(
             'CORS_ORIGINS', 'http://localhost,http://localhost:8080').split(',') if o.strip()],
         "methods": ["GET", "POST", "PUT", "DELETE", "OPTIONS"],
         "allow_headers": ["Content-Type", "Authorization"],
     }},
     supports_credentials=True)


def safe_error(exc, message='Request failed'):
    """Error payload for clients.

    Finding M6: raw exception text (including filesystem paths) used to be sent to
    whoever made the request. The detail now stays in the server log unless the
    service is explicitly running in development mode.
    """
    app.logger.exception(exc)
    detail = str(exc) if not IS_PRODUCTION else None
    return {'success': False, 'error': message if detail is None else f'{message}: {detail}'}

# Configuration
DATA_DIR = Path(__file__).parent / 'data'
DATA_DIR.mkdir(exist_ok=True)
CONNECTIONS_FILE = DATA_DIR / 'connections.json'
USERS_FILE = DATA_DIR / 'users.json'

# Initialize managers
connection_manager = ConnectionManager(CONNECTIONS_FILE)
user_manager = UserManager(USERS_FILE)

# Explicit anonymous endpoints; all other /api/* routes require authentication.
PUBLIC_API_ENDPOINTS = {'health_check', 'register', 'login'}
# Shared on-disk workspace operations currently have no per-researcher isolation.
# Deny them to researchers until workspace storage is partitioned by user.
ADMIN_ONLY_ENDPOINTS = {
    'get_all_users', 'update_user', 'delete_user', 'debug_types',
    'upload_file', 'validate_data', 'run_notebook', 'push_to_allegrograph',
    'get_file_columns', 'pull_model', 'apply_mapping', 'get_data_preview',
    'transform_column', 'suggest_mapping',
}

def token_version(user):
    # Keyed fingerprint: don't expose password hashes in plaintext token payloads.
    return hmac.new(
        config.SECRET_KEY.encode(),
        user['password_hash'].encode(),
        hashlib.sha256
    ).hexdigest()

def public_connection(connection):
    if connection is None:
        return None
    return {k: v for k, v in connection.items() if k not in {'password'}}

def owned_connection(connection_id):
    connection = connection_manager.get_connection(connection_id)
    if not connection or (not g.current_user.get('is_admin') and
                          connection.get('user_id') != g.current_user['id']):
        return None
    return connection

def chosen_connection(connection_id):
    if connection_id:
        return owned_connection(connection_id)
    # Global active connection is unsafe for multitenant researcher access.
    # Researchers use an active connection owned by their own account only.
    if not g.current_user.get('is_admin'):
        return next((c for c in connection_manager.get_all_connections(
            user_id=g.current_user['id']) if c.get('is_active')), None)
    return connection_manager.get_active_connection()

# Files written by the processing and RDF steps; they hold victim data in plaintext (S2).
INTERMEDIATE_FILES = ('victims.json', 'cleaned_data.json', 'final.json', 'Human_trafficking_output.ttl')

def remove_intermediate_files(base_dir):
    """Delete the intermediate files after a successful push (D-S5). Returns the removed names."""
    if config.KEEP_INTERMEDIATE_FILES:
        return []
    removed = []
    for name in INTERMEDIATE_FILES:
        path = Path(base_dir) / name
        try:
            if path.is_file():
                path.unlink()
                removed.append(name)
        except OSError as e:
            print(f"[Cleanup] Could not delete {path}: {e}")
    return removed

@app.before_request
def enforce_authentication():
    if request.method == 'OPTIONS':
        return None
    
    if not request.path.startswith('/api/') or request.endpoint in PUBLIC_API_ENDPOINTS:
        return None
    header = request.headers.get('Authorization', '')
    
    if not header.startswith('Bearer '):
        return jsonify({'success': False, 'error': 'Authentication required'}), 401
    try:
        payload = _token_signer.loads(header[7:], max_age=config.AUTH_TOKEN_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return jsonify({'success': False, 'error': 'Invalid or expired token'}), 401
    user = user_manager.get_user(payload.get('sub', '')) if isinstance(payload, dict) else None
    
    if not user or not hmac.compare_digest(str(payload.get('v', '')), token_version(user)):
        return jsonify({'success': False, 'error': 'Invalid session'}), 401
    g.current_user = user
    if request.endpoint in ADMIN_ONLY_ENDPOINTS and not user.get('is_admin'):
        return jsonify({'success': False, 'error': 'Admin privileges required'}), 403
    
    # Connection objects must only be addressed by their owner.
    connection_id = (request.view_args or {}).get('connection_id')
    if connection_id and not owned_connection(connection_id):
        return jsonify({'success': False, 'error': 'Connection not found'}), 404
    
    # Connection-based data operations require an authorized connection.
    if request.endpoint in {'execute_query', 'get_data', 'get_statistics'}:
        data = request.get_json(silent=True) if request.method == 'POST' else None
        selected = (data or {}).get('connection_id') or request.args.get('connection_id')
        if selected and not owned_connection(selected):
            return jsonify({'success': False, 'error': 'Connection not found'}), 404
        
    return None

# ============================================================================
# VALIDATION HELPERS
# ============================================================================

# Allowed file extensions for data uploads
ALLOWED_EXTENSIONS = {'.csv', '.xlsx', '.xls', '.json'}
MAX_FILE_SIZE = 100 * 1024 * 1024  # 100MB

# The only notebooks /api/run-notebook may execute (finding H3).
PIPELINE_NOTEBOOKS = {'processing.ipynb', 'json_creator.ipynb'}


def validate_file_upload(file):
    """
    Validate uploaded file for security and compatibility.
    
    Performs comprehensive validation:
    - Checks file exists and has filename
    - Validates file extension against whitelist
    - Ensures file is not empty
    - Checks file size is within limits
    
    Args:
        file: werkzeug.datastructures.FileStorage object from request.files
        
    Returns:
        tuple: (is_valid: bool, error_message: str or None)
        
    Example:
        >>> file = request.files['file']
        >>> valid, error = validate_file_upload(file)
        >>> if not valid:
        ...     return jsonify({'success': False, 'error': error}), 400
    """
    # Check if file exists
    if not file or file.filename == '':
        return False, 'No file selected'
    
    # Check file extension
    file_ext = Path(file.filename).suffix.lower()
    if file_ext not in ALLOWED_EXTENSIONS:
        allowed = ', '.join(ALLOWED_EXTENSIONS)
        return False, f'Unsupported file type. Allowed: {allowed}'
    
    # Check if file is empty (read a bit and reset)
    file.seek(0, os.SEEK_END)
    file_size = file.tell()
    file.seek(0)  # Reset to beginning
    
    if file_size == 0:
        return False, 'File is empty'
    
    # Check file size limit
    if file_size > MAX_FILE_SIZE:
        max_mb = MAX_FILE_SIZE / (1024 * 1024)
        return False, f'File too large. Maximum size: {max_mb}MB'
    
    return True, None


# ============================================================================
# GLOBAL ERROR HANDLERS
# ============================================================================

@app.errorhandler(Exception)
def handle_exception(error):
    """
    Global exception handler for all unhandled errors.
    
    Catches all exceptions including database failures, network errors,
    and unexpected runtime errors. Returns consistent JSON error response
    for client consumption.
    
    Args:
        error (Exception): The caught exception.
        
    Returns:
        tuple: (JSON response, HTTP status code)
        
    Note:
        This ensures production stability by preventing stack trace exposure
        and providing consistent error responses to the frontend.
    """
    # Handle HTTP exceptions (like 404, 405) separately
    if isinstance(error, HTTPException):
        return jsonify({
            'success': False,
            'error': error.description
        }), error.code
    
    # Log the error for debugging
    app.logger.error(f"Unhandled exception: {str(error)}", exc_info=True)

    # Return generic error response (finding M6: no exception text for clients
    # unless the service is explicitly running in development mode)
    return jsonify(safe_error(error, 'Internal server error')), 500


@app.errorhandler(404)
def not_found(error):
    """Handle 404 Not Found errors with consistent JSON response."""
    return jsonify({
        'success': False,
        'error': 'Resource not found'
    }), 404


@app.errorhandler(405)
def method_not_allowed(error):
    """Handle 405 Method Not Allowed errors with consistent JSON response."""
    return jsonify({
        'success': False,
        'error': 'Method not allowed for this endpoint'
    }), 405


# ============================================================================
# API ENDPOINTS
# ============================================================================

@app.route('/api/health', methods=['GET'])
def health_check():
    """
    Health check endpoint for Docker container monitoring.
    
    Returns:
        JSON response with service status and timestamp.
        
    Note:
        Used by Docker healthcheck to monitor container health.
    """
    return jsonify({
        'status': 'healthy',
        'service': 'flask_api',
        'timestamp': datetime.utcnow().isoformat()
    }), 200


# Authentication endpoints
@app.route('/api/register', methods=['POST'])
def register():
    """
    Register a new user account.
    
    Request JSON:
        {
            "username": str (min 3 characters),
            "password": str (min 6 characters)
        }
        
    Returns:
        JSON response:
        {
            "success": true,
            "user": {user object without password},
            "message": "User registered successfully"
        }
        
    Note:
        Passwords are hashed with PBKDF2-HMAC-SHA256 and a per-user salt. User data
        is stored locally only. The first account created becomes the administrator;
        after that, self-registration can be switched off with ALLOW_REGISTRATION=false.
    """
    try:
        data = request.get_json()
        username = data.get('username', '').strip()
        password = data.get('password', '')

        if not username or not password:
            return jsonify({
                'success': False,
                'error': 'Username and password are required'
            }), 400

        first_account = not user_manager.has_users()
        if not first_account and os.getenv('ALLOW_REGISTRATION', 'True').lower() != 'true':
            return jsonify({
                'success': False,
                'error': 'Self-registration is disabled. Ask an administrator for an account.'
            }), 403

        if len(username) < 3:
            return jsonify({
                'success': False,
                'error': 'Username must be at least 3 characters'
            }), 400
        
        min_length = int(os.getenv('MIN_PASSWORD_LENGTH', 12))
        if len(password) < min_length:
            return jsonify({
                'success': False,
                'error': f'Password must be at least {min_length} characters'
            }), 400

        user = user_manager.create_user(username, password)

        # Remove password hash from response
        user_data = {k: v for k, v in user.items() if k != 'password_hash'}

        return jsonify({
            'success': True,
            'user': user_data,
            'message': 'Administrator account created' if first_account else 'User registered successfully'
        }), 201
        
    except ValueError as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 400
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'Registration failed: {str(e)}'
        }), 500


@app.route('/api/login', methods=['POST'])
def login():
    """
    Authenticate user with username and password.
    
    Request JSON:
        {
            "username": str,
            "password": str
        }
        
    Returns:
        JSON response:
        {
            "success": true,
            "user": {user object without password},
            "message": "Login successful"
        }
        
    Note:
        All authentication is local. No external services involved.
        A successful login returns a signed, expiring Bearer token (D-S2). The token
        is checked on every request by enforce_authentication(); it becomes invalid
        when the password changes.
    """
    try:
        data = request.get_json(silent=True) or {}
        username = data.get('username', '').strip()
        password = data.get('password', '')
        
        if not username or not password:
            return jsonify({
                'success': False,
                'error': 'Username and password are required'
            }), 400
        
        user = user_manager.authenticate(username, password)
        
        if user:
            app.logger.info("login succeeded for '%s' from %s", username, request.remote_addr)
            # Remove password hash from response
            user_data = {k: v for k, v in user.items() if k != 'password_hash'}
            return jsonify({
                'success': True,
                'user': user_data,
                'access_token': _token_signer.dumps({'sub': user['id'], 'v': token_version(user)}),
                'token_type': 'Bearer',
                'expires_in': config.AUTH_TOKEN_MAX_AGE,
                'message': 'Login successful'
            }), 200
        else:
            app.logger.warning("login failed for '%s' from %s", username, request.remote_addr)
            return jsonify({
                'success': False,
                'error': 'Invalid username or password'
            }), 401

    except Exception as e:
        return jsonify(safe_error(e, 'Login failed')), 500


# Admin endpoints
@app.route('/api/admin/users', methods=['GET'])
def get_all_users():
    """Get all users (admin only)"""
    try:
        # In production, verify admin status from session/token
        users = user_manager.get_all_users()
        return jsonify({
            'success': True,
            'users': users
        }), 200
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'Failed to fetch users: {str(e)}'
        }), 500


@app.route('/api/admin/users/<user_id>', methods=['PUT'])
def update_user(user_id):
    """Update user details (admin only)"""
    try:
        data = request.get_json()
        updated_user = user_manager.update_user(user_id, data)
        
        if updated_user:
            return jsonify({
                'success': True,
                'user': updated_user,
                'message': 'User updated successfully'
            }), 200
        else:
            return jsonify({
                'success': False,
                'error': 'User not found'
            }), 404
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'Update failed: {str(e)}'
        }), 500


@app.route('/api/admin/users/<user_id>', methods=['DELETE'])
def delete_user(user_id):
    """Delete user (admin only)"""
    try:
        if user_manager.delete_user(user_id):
            return jsonify({
                'success': True,
                'message': 'User deleted successfully'
            }), 200
        else:
            return jsonify({
                'success': False,
                'error': 'User not found'
            }), 404
    except ValueError as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 400
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'Delete failed: {str(e)}'
        }), 500


@app.route('/api/debug/types', methods=['POST'])
def debug_types():
    """Debug endpoint to check what types exist in the repository"""
    try:
        data = request.get_json()
        connection_id = data.get('connection_id')
        
        if not connection_id:
            return jsonify({
                'success': False,
                'error': 'Connection ID required'
            }), 400
        
        connection = connection_manager.get_connection(connection_id)
        if not connection:
            return jsonify({
                'success': False,
                'error': 'Connection not found'
            }), 404
        
        ag_client = AllegroGraphClient(
            connection['host'],
            connection['port'],
            connection['repository'],
            connection['username'],
            connection['password']
        )
        
        # Get all distinct types
        types_query = """
        PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
        SELECT DISTINCT ?type (COUNT(?s) as ?count)
        WHERE { ?s rdf:type ?type }
        GROUP BY ?type
        """
        types = ag_client.execute_query(types_query)
        
        # Get sample victim data
        sample_query = """
        PREFIX ex: <http://example.org/ontology#>
        PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
        SELECT ?s ?p ?o
        WHERE { 
            ?s rdf:type ex:Victim .
            ?s ?p ?o 
        }
        LIMIT 20
        """
        samples = ag_client.execute_query(sample_query)
        
        return jsonify({
            'success': True,
            'types': types,
            'samples': samples
        }), 200
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/connections', methods=['GET'])
def get_connections():
    """
    Retrieve all AllegroGraph database connections for a user.
    
    Query Parameters:
        user_id (str, optional): Filter connections by user ID
        
    Returns:
        JSON response:
        {
            "success": true,
            "connections": [array of connection objects],
            "count": int
        }
        
    Note:
        Connection passwords are stored encrypted and never returned (D-S3).
    """
    try:
        user = g.current_user

        if user.get('is_admin'):
            connections = connection_manager.get_all_connections()
        else:
            connections = connection_manager.get_all_connections(
                user_id=user['id']
    )
        return jsonify({
            'success': True,
            'connections': [public_connection(c) for c in connections],
            'count': len(connections)
        }), 200
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/connections', methods=['POST'])
def create_connection():
    """
    Create new AllegroGraph database connection.
    
    Request JSON:
        {
            "name": str (required),
            "type": "allegrograph" | "fair",
            "host": str (required for allegrograph),
            "port": int (required for allegrograph),
            "repository": str (required for allegrograph),
            "username": str (required for allegrograph),
            "password": str (required for allegrograph),
            "user_id": str (required),
            "test_connection": bool (optional, default false)
        }
        
    Returns:
        JSON response:
        {
            "success": true,
            "message": "Connection created successfully",
            "connection": {connection object}
        }
        
    Note:
        Set test_connection=true to validate credentials before saving.
        All connection data stored locally for GDPR compliance.
    """
    try:
        data = request.get_json()
        
        # Validate required fields
        connection_type = data.get('type', 'allegrograph')
        user_id = g.current_user['id']  # Required for user ownership
        
        if not user_id:
            return jsonify({
                'success': False,
                'error': 'user_id is required'
            }), 400
        
        # Validate required fields based on connection type
        if connection_type == 'fair':
            required_fields = ['name', 'fair_url']
        else:
            required_fields = ['name', 'host', 'port', 'repository', 'username', 'password']
        
        missing_fields = [field for field in required_fields if field not in data]
        
        if missing_fields:
            return jsonify({
                'success': False,
                'error': f'Missing required fields: {", ".join(missing_fields)}'
            }), 400
        
        # Create connection object
        connection = Connection(
            name=data['name'],
            connection_type=connection_type,
            host=data.get('host', ''),
            port=data.get('port', 10035),
            repository=data.get('repository', ''),
            username=data.get('username', ''),
            password=data.get('password', ''),
            description=data.get('description', ''),
            user_id=user_id,
            # FAIR Data Point metadata
            catalog_id=data.get('catalog_id'),
            catalog_title=data.get('catalog_title'),
            catalog_publisher=data.get('catalog_publisher'),
            catalog_contact=data.get('catalog_contact'),
            catalog_license=data.get('catalog_license'),
            catalog_themes=data.get('catalog_themes', []),
            dataset_count=data.get('dataset_count', 0)
        )
        
        # Test AllegroGraph connection before saving (only if requested and type is allegrograph)
        # Set test_connection=false to skip validation and save anyway
        if connection_type == 'allegrograph':
            test_conn = data.get('test_connection', False)
            if test_conn:
                ag_client = AllegroGraphClient(
                    connection.host,
                    connection.port,
                    connection.repository,
                    connection.username,
                    connection.password
                )
                
                if not ag_client.test_connection():
                    return jsonify({
                        'success': False,
                        'error': 'Failed to connect to AllegroGraph with provided credentials'
                    }), 400
        
        # Save connection
        saved_connection = connection_manager.add_connection(connection)
        
        return jsonify({
            'success': True,
            'message': 'Connection created successfully',
            'connection': public_connection(saved_connection)
        }), 201
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/connections/<connection_id>', methods=['GET'])
def get_connection(connection_id):
    """Get a specific connection by ID"""
    try:
        connection = connection_manager.get_connection(connection_id)
        
        if not connection:
            return jsonify({
                'success': False,
                'error': 'Connection not found'
            }), 404
        
        return jsonify({
            'success': True,
            'connection': public_connection(connection)
        }), 200
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/connections/<connection_id>', methods=['PUT'])
def update_connection(connection_id):
    """Update an existing connection"""
    try:
        data = request.get_json()
        updated_connection = connection_manager.update_connection(connection_id, data)
        
        if not updated_connection:
            return jsonify({
                'success': False,
                'error': 'Connection not found'
            }), 404
        
        return jsonify({
            'success': True,
            'message': 'Connection updated successfully',
            'connection': public_connection(updated_connection)
        }), 200
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/connections/<connection_id>', methods=['DELETE'])
def delete_connection(connection_id):
    """Delete a connection"""
    try:
        success = connection_manager.delete_connection(connection_id)
        
        if not success:
            return jsonify({
                'success': False,
                'error': 'Connection not found'
            }), 404
        
        return jsonify({
            'success': True,
            'message': 'Connection deleted successfully'
        }), 200
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/connections/<connection_id>/activate', methods=['POST'])
def activate_connection(connection_id):
    """Set a connection as active"""
    try:
        success = connection_manager.set_active_connection(connection_id)
        
        if not success:
            return jsonify({
                'success': False,
                'error': 'Connection not found'
            }), 404
        
        return jsonify({
            'success': True,
            'message': 'Connection activated successfully'
        }), 200
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/connections/active', methods=['GET'])
def get_active_connection():
    """Get the currently active connection"""
    try:
        active_connection = connection_manager.get_active_connection()
        
        if not active_connection:
            return jsonify({
                'success': False,
                'error': 'No active connection'
            }), 404
        
        return jsonify({
            'success': True,
            'connection': public_connection(active_connection)
        }), 200
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/query', methods=['POST'])
def execute_query():
    """
    Execute SPARQL query on AllegroGraph database.
    
    Request JSON:
        {
            "query": str (SPARQL query),
            "connection_id": str (optional, uses active connection if not provided)
        }
        
    Returns:
        JSON response:
        {
            "success": true,
            "results": [array of query result objects]
        }
        
    Note:
        All queries execute within local network. No external data transmission.
        Supports full SPARQL 1.1 specification.
    """
    try:
        data = request.get_json()
        query = data.get('query')
        connection_id = data.get('connection_id')
        
        if not query:
            return jsonify({
                'success': False,
                'error': 'Query is required'
            }), 400
        
        # Get connection (use specified or active)
        if connection_id:
            connection = connection_manager.get_connection(connection_id)
        else:
            connection = connection_manager.get_active_connection()
        
        if not connection:
            return jsonify({
                'success': False,
                'error': 'No connection specified or active'
            }), 400
        
        # Execute query
        ag_client = AllegroGraphClient(
            connection['host'],
            connection['port'],
            connection['repository'],
            connection['username'],
            connection['password']
        )
        
        results = protect_results(ag_client.execute_query(query), g.current_user)
        
        return jsonify({
            'success': True,
            'results': results
        }), 200
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/data', methods=['GET'])
def get_data():
    """Get data from active connection with optional filters"""
    try:
        connection_id = request.args.get('connection_id')
        limit = request.args.get('limit', 100, type=int)
        offset = request.args.get('offset', 0, type=int)
        
        # Get connection
        if connection_id:
            connection = connection_manager.get_connection(connection_id)
        else:
            connection = connection_manager.get_active_connection()
        
        if not connection:
            return jsonify({
                'success': False,
                'error': 'No connection specified or active'
            }), 400
        
        # Create AllegroGraph client
        ag_client = AllegroGraphClient(
            connection['host'],
            connection['port'],
            connection['repository'],
            connection['username'],
            connection['password']
        )
        
        # Query for victim data
        query = f"""
        PREFIX hds: <http://example.org/hds#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT DISTINCT ?victim ?age ?gender ?nationality
        WHERE {{
            ?victim a hds:Victim .
            OPTIONAL {{ ?victim hds:age ?age }}
            OPTIONAL {{ ?victim hds:gender ?gender }}
            OPTIONAL {{ ?victim hds:nationality ?nationality }}
        }}
        LIMIT {limit}
        OFFSET {offset}
        """
        
        results = protect_results(ag_client.execute_query(query), g.current_user)
        
        # Only counts and types are logged, never data values (D-S9).
        print(f"[Data] Query returned {len(results)} results")
        if len(results) == 0:
            # Debug: Check what's actually in the repository
            try:
                debug_query = "SELECT DISTINCT ?type WHERE { ?s a ?type } LIMIT 20"
                types = ag_client.execute_query(debug_query)
                print(f"[Data] Types found in repository: {types}")
            except Exception as debug_error:
                print(f"[Data] Debug query failed: {debug_error}")
        
        return jsonify({
            'success': True,
            'data': results,
            'count': len(results),
            'limit': limit,
            'offset': offset
        }), 200
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/statistics', methods=['GET'])
def get_statistics():
    """Get statistics from active connection"""
    try:
        connection_id = request.args.get('connection_id')
        
        # Get connection
        if connection_id:
            connection = connection_manager.get_connection(connection_id)
        else:
            connection = connection_manager.get_active_connection()
        
        if not connection:
            return jsonify({
                'success': False,
                'error': 'No connection specified or active'
            }), 400
        
        # Create AllegroGraph client
        ag_client = AllegroGraphClient(
            connection['host'],
            connection['port'],
            connection['repository'],
            connection['username'],
            connection['password']
        )
        
        # Get statistics
        stats = ag_client.get_statistics()
        
        return jsonify({
            'success': True,
            'statistics': stats
        }), 200
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/ontology', methods=['GET'])
def get_ontology():
    """Get CDM (Common Data Model) structure"""
    try:
        # Define CDM structure
        cdm = {
            'entities': [
                {
                    'name': 'Victim',
                    'description': 'Individual affected by human trafficking',
                    'fields': [
                        {'name': 'victim_id', 'type': 'string', 'required': True, 'sensitive': False},
                        {'name': 'age', 'type': 'integer', 'required': False, 'sensitive': True},
                        {'name': 'gender', 'type': 'string', 'required': False, 'sensitive': True},
                        {'name': 'nationality', 'type': 'string', 'required': False, 'sensitive': True}
                    ]
                },
                {
                    'name': 'Crime',
                    'description': 'Criminal acts and abuses experienced',
                    'fields': [
                        {'name': 'sexual_violence_experienced_binary', 'type': 'boolean', 'required': False, 'sensitive': True},
                        {'name': 'deaths_witnessed_binary', 'type': 'boolean', 'required': False, 'sensitive': True}
                    ]
                },
                {
                    'name': 'Trafficker',
                    'description': 'Individual or organization involved in trafficking',
                    'fields': [
                        {'name': 'trafficker_id', 'type': 'string', 'required': True, 'sensitive': False},
                        {'name': 'nationality', 'type': 'string', 'required': False, 'sensitive': False}
                    ]
                },
                {
                    'name': 'Border',
                    'description': 'Geographic crossing point or transit location',
                    'fields': [
                        {'name': 'border_name', 'type': 'string', 'required': True, 'sensitive': False},
                        {'name': 'country', 'type': 'string', 'required': False, 'sensitive': False}
                    ]
                },
                {
                    'name': 'Extortion',
                    'description': 'Financial exploitation and ransom demands',
                    'fields': [
                        {'name': 'amount', 'type': 'number', 'required': False, 'sensitive': False},
                        {'name': 'currency', 'type': 'string', 'required': False, 'sensitive': False}
                    ]
                }
            ]
        }
        
        return jsonify({
            'success': True,
            'ontology': cdm
        }), 200
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/schema', methods=['GET'])
def get_schema():
    """Get the CDM schema"""
    try:
        from models import get_cdm_schema
        schema = get_cdm_schema()
        
        return jsonify({
            'success': True,
            'schema': schema
        }), 200
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/upload', methods=['POST'])
def upload_file():
    """
    Upload CSV, Excel, or JSON data file for processing.
    
    Accepts file uploads via multipart/form-data and performs validation:
    - File extension must be .csv, .xlsx, .xls, or .json
    - File must not be empty
    - File size must be under 100MB
    
    Request:
        - file: File object (multipart/form-data)
        
    Returns:
        JSON response:
        {
            "success": true,
            "message": "File uploaded successfully",
            "file_type": "excel|json",
            "filename": "data.xlsx",
            "record_count": 1234  (for JSON only)
        }
        
    Note:
        All uploaded data remains on-premises. No data leaves the system.
        Files are stored in /workspace for GDPR-compliant local processing.
    """
    from werkzeug.utils import secure_filename
    
    if 'file' not in request.files:
        return jsonify({'success': False, 'error': 'No file selected'}), 400
    
    file = request.files['file']
    
    # Validate file using our validation helper
    valid, error = validate_file_upload(file)
    if not valid:
        return jsonify({'success': False, 'error': error}), 400
    
    try:
        # Use /workspace which is mounted from root directory in docker-compose
        base_dir = Path('/workspace')
        
        if file.filename.endswith(('.xlsx', '.xls', '.csv')):
            # Save Excel/CSV file
            filename = 'data.xlsx'
            filepath = base_dir / filename
            file.save(filepath)
            
            return jsonify({
                'success': True,
                'message': f'File uploaded successfully: {filename}',
                'file_type': 'excel',
                'filename': filename
            })
        
        elif file.filename.endswith('.json'):
            # Save JSON file
            filename = secure_filename(file.filename)
            filepath = base_dir / 'uploads' / filename
            filepath.parent.mkdir(exist_ok=True)
            file.save(filepath)
            
            # Validate JSON structure
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            if not isinstance(data, list):
                return jsonify({'success': False, 'error': 'JSON must be an array of records'}), 400
            
            return jsonify({
                'success': True,
                'message': f'File uploaded successfully: {filename}',
                'file_type': 'json',
                'filename': filename,
                'record_count': len(data)
            })
    
    except json.JSONDecodeError:
        return jsonify({'success': False, 'error': 'Invalid JSON file format'}), 400
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/validate', methods=['POST'])
def validate_data():
    """
    Validate uploaded data file structure and content.
    
    Checks:
    - File exists and is readable
    - File contains data rows
    - Basic structure validation
    
    Returns:
        JSON response:
        {
            "success": true,
            "validation": {
                "passed": bool,
                "total_rows": int,
                "valid_rows": int,
                "errors": [array of error messages],
                "warnings": [array of warnings]
            }
        }
        
    Note:
        All validation happens locally. No data transmission.
    """
    try:
        import pandas as pd
        
        # Use /workspace which is mounted from root directory in docker-compose
        base_dir = Path('/workspace')
        data_file = base_dir / 'data.xlsx'
        
        if not data_file.exists():
            return jsonify({
                'success': False,
                'error': 'No data file found. Please upload a file first.'
            }), 400
        
        # Read the Excel file to get row count
        try:
            df = pd.read_excel(data_file)
            total_rows = len(df)
            
            # Basic validation - check if file has data
            if total_rows == 0:
                return jsonify({
                    'success': True,
                    'validation': {
                        'passed': False,
                        'total_rows': 0,
                        'valid_rows': 0,
                        'errors': ['File contains no data rows'],
                        'warnings': []
                    }
                }), 200
            
            # Ali begin: JSON-safety check: finds cells that would break or go missing on the way to the browser
            errors, warnings, bad_rows = [], [], set()
            for col in df.columns:
                ### Excel row numbers, the header is row 1
                empty = [i + 2 for i in df.index[df[col].isna()]]
                if empty:
                    shown = ', '.join(map(str, empty[:5])) + (', ...' if len(empty) > 5 else '')
                    warnings.append(f'Column "{col}": {len(empty)} empty cell(s), rows {shown}')
                if pd.api.types.is_float_dtype(df[col]):
                    inf = [i + 2 for i in df.index[df[col].isin([float('inf'), float('-inf')])]]
                    if inf:
                        bad_rows.update(inf)
                        shown = ', '.join(map(str, inf[:5])) + (', ...' if len(inf) > 5 else '')
                        errors.append(f'Column "{col}": {len(inf)} infinite value(s), rows {shown}. '
                                      'JSON cannot carry them.')
            if warnings:
                warnings.append('Empty also covers texts that pandas reads as missing, such as None, N/A or NULL.')
            ### the conversion the preview uses must give strict JSON
            try:
                json.dumps(df.astype(object).where(pd.notna(df), None).to_dict('records'),
                           allow_nan=False, default=str)
            except ValueError:
                errors.append('The data cannot be turned into valid JSON, so the browser could not show it.')
            # Ali end: JSON-safety check

            return jsonify({
                'success': True,
                'validation': {
                    # Ali begin: Validation result: taken from the JSON-safety check
                    'passed': not errors,
                    'total_rows': total_rows,
                    'valid_rows': total_rows - len(bad_rows),
                    'errors': errors,
                    'warnings': warnings,
                    'message': (f'File validated successfully. Found {total_rows} data rows.' if not errors
                                else f'Found {total_rows} data rows and {len(errors)} problem(s).')
                    # Ali end: Validation result
                }
            }), 200
        except Exception as read_error:
            return jsonify({
                'success': False,
                'error': f'Failed to read Excel file: {str(read_error)}'
            }), 400
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/run-notebook', methods=['POST'])
def run_notebook():
    """Execute one of the two pipeline notebooks.

    Finding H3: this endpoint used to accept any path that ended in '.ipynb' and
    join it onto the mounted project directory, so a relative path could walk out
    of it and any notebook on the volume could be executed. The notebook is now
    picked from a fixed allowlist and the resolved path is checked to be inside
    the pipeline directory.
    """
    import subprocess
    import sys

    try:
        data = request.get_json()
        notebook = data.get('notebook')

        if notebook not in PIPELINE_NOTEBOOKS:
            return jsonify({
                'success': False,
                'error': f"Unknown notebook. Allowed: {', '.join(sorted(PIPELINE_NOTEBOOKS))}"
            }), 400

        # Use /workspace which is mounted from root directory in docker-compose
        base_dir = Path('/workspace').resolve()
        notebook_path = (base_dir / notebook).resolve()

        if not notebook_path.is_relative_to(base_dir):
            app.logger.warning("rejected notebook path outside the workspace: %s", notebook)
            return jsonify({'success': False, 'error': 'Invalid notebook name'}), 400

        if not notebook_path.exists():
            app.logger.error("notebook missing on disk: %s", notebook_path)
            return jsonify({
                'success': False,
                'error': f'Notebook not found: {notebook}'
            }), 404

        # Run the notebook using nbconvert
        result = subprocess.run(
            [sys.executable, '-m', 'jupyter', 'nbconvert', '--to', 'notebook', 
             '--execute', '--inplace', str(notebook_path)],
            capture_output=True,
            text=True,
            cwd=base_dir,
            timeout=300  # 5 minutes timeout
        )
        
        if result.returncode == 0:
            # Create meaningful output based on which notebook ran
            output_info = []
            if 'processing.ipynb' in notebook:
                output_info.append('✓ Data cleaning and standardization completed')
                if (base_dir / 'victims.json').exists():
                    output_info.append('✓ Created victims.json')
            elif 'json_creator.ipynb' in notebook:
                output_info.append('✓ Duplicate detection and merging completed')
                if (base_dir / 'cleaned_data.json').exists():
                    output_info.append('✓ Created cleaned_data.json')
            
            output_text = '\n'.join(output_info) if output_info else result.stdout
            
            return jsonify({
                'success': True,
                'message': f'Successfully executed {notebook}',
                'output': output_text
            })
        else:
            return jsonify({
                'success': False,
                'error': result.stderr or result.stdout or 'Unknown error occurred'
            }), 500
    
    except subprocess.TimeoutExpired:
        return jsonify({'success': False, 'error': 'Notebook execution timed out (5 min limit)'}), 500
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/push-to-allegrograph', methods=['POST'])
def push_to_allegrograph():
    """Push generated RDF to AllegroGraph using selected connection"""
    import subprocess
    import sys
    from pathlib import Path
    
    try:
        data = request.get_json()
        connection_id = data.get('connection_id')
        
        if not connection_id:
            return jsonify({
                'success': False,
                'error': 'No connection specified'
            }), 400
        
        # Get the connection details
        connection = connection_manager.get_connection(connection_id)
        if not connection:
            return jsonify({
                'success': False,
                'error': 'Connection not found'
            }), 404
        
        # Use /workspace which is mounted from root directory in docker-compose
        base_dir = Path('/workspace')
        
        # Check if cleaned_data.json exists (required for RDF generation)
        cleaned_data = base_dir / 'cleaned_data.json'
        if not cleaned_data.exists():
            return jsonify({
                'success': False,
                'error': 'cleaned_data.json not found. Please run data processing first (Step 4).'
            }), 400
        
        # Run the push_to_allegrograph.py script (which generates RDF from cleaned_data.json and pushes it)
        python_executable = sys.executable
        push_script = base_dir / 'push_to_allegrograph.py'
        
        if not push_script.exists():
            return jsonify({
                'success': False,
                'error': 'push_to_allegrograph.py script not found'
            }), 500
        
        print(f"[Push] Running push_to_allegrograph.py from {base_dir}")
        print(f"[Push] Using connection: {connection['name']} at {connection['host']}:{connection['port']}")
        
        # Set environment variables for the script to use
        env = {
            **dict(os.environ),
            'AGRAPH_HOST': connection['host'],
            'AGRAPH_PORT': str(connection['port']),
            'AGRAPH_REPOSITORY': connection['repository'],
            'AGRAPH_USER': connection['username'],
            'AGRAPH_PASSWORD': connection['password']
        }
        
        result = subprocess.run(
            [python_executable, str(push_script)],
            capture_output=True,
            text=True,
            cwd=base_dir,
            timeout=120,
            env=env
        )
        
        print(f"[Push] Script return code: {result.returncode}")
        print(f"[Push] Script stdout: {result.stdout}")
        print(f"[Push] Script stderr: {result.stderr}")
        
        if result.returncode == 0:
            # Check if the output indicates actual success
            output = result.stdout + result.stderr
            
            # Check for actual success indicators first
            has_success = 'SUCCESS' in output or 'successfully' in output.lower() or 'Triples added:' in output
            
            # D-T1: Do not hide ontology errors.
            if 'Error loading ontology' in output or 'Ontology loading failed' in output:
                return jsonify({
                    'success': False,
                    'error': 'Ontology loading failed. RDF upload blocked.',
                    'output': output
                }), 500

            # Check for critical errors (not ontology warnings)
            critical_errors = ['MALFORMED DATA', 'Upload failed', 'Failed to create repository']
            if any(err in output for err in critical_errors):
                return jsonify({
                    'success': False,
                    'error': 'RDF generation or upload failed. Check logs.',
                    'output': output
                }), 500
            
            removed = remove_intermediate_files(base_dir)
            if removed:
                output += '\n[Cleanup] Removed intermediate files: ' + ', '.join(removed)
            return jsonify({
                'success': True,
                'message': f'Data successfully pushed to AllegroGraph ({connection["name"]})!',
                'output': output,
                'removed_intermediate_files': removed
            })
        else:
            error_msg = result.stderr if result.stderr else result.stdout
            return jsonify({
                'success': False,
                'error': f'Error: {error_msg}'
            }), 500
    
    except subprocess.TimeoutExpired:
        return jsonify({'success': False, 'error': 'Operation timed out'}), 500
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/ai-status', methods=['GET'])
def check_ai_status():
    """
    Check if local Ollama AI service is available and operational.
    
    Returns:
        JSON response:
        {
            "success": true,
            "available": bool,
            "model": "llama3" or null
        }
        
    Note:
        AI service runs locally in Docker container. No external API calls.
    """
    try:
        mapper = SmartMapper()
        available = mapper.is_available()
        return jsonify({
            'success': True,
            'available': available,
            'model': 'llama3' if available else None
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/file-columns', methods=['GET'])
def get_file_columns():
    """Get columns from the uploaded file"""
    import pandas as pd
    try:
        base_dir = Path('/workspace')
        excel_path = base_dir / 'data.xlsx'
        
        if excel_path.exists():
            df = pd.read_excel(excel_path, nrows=0)  # Read header only
            return jsonify({
                'success': True,
                'columns': df.columns.tolist()
            })
            
        # Check for JSON in uploads
        uploads_dir = base_dir / 'uploads'
        if uploads_dir.exists():
            json_files = list(uploads_dir.glob('*.json'))
            if json_files:
                with open(json_files[0], 'r') as f:
                    data = json.load(f)
                    if isinstance(data, list) and len(data) > 0:
                        return jsonify({
                            'success': True,
                            'columns': list(data[0].keys())
                        })
        
        return jsonify({'success': False, 'error': 'No data file found'}), 404
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/ai-models', methods=['GET'])
def get_ai_models():
    """
    List all locally available LLM models from Ollama.
    
    Returns:
        JSON response:
        {
            "success": true,
            "models": [{"name": str, "size": int}, ...]
        }
        
    Note:
        Returns only models downloaded to local system.
        No external API calls - all models run on-premises.
    """
    try:
        mapper = SmartMapper()
        if not mapper.is_available():
            return jsonify({'success': False, 'error': 'AI service unavailable'}), 503
            
        models = mapper.list_models()
        return jsonify({
            'success': True,
            'models': models
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/pull-model', methods=['POST'])
def pull_model():
    """
    Pull (download) an AI model from Ollama.
    This endpoint triggers the model download in a background thread.
    The download may take several minutes depending on model size.
    Users should refresh the model list to check when the download is complete.
    """
    try:
        data = request.get_json()
        model_name = data.get('model', '').strip()
        
        if not model_name:
            return jsonify({
                'success': False, 
                'error': 'Model name is required. Visit https://ollama.com/library to find available models.'
            }), 400
        
        # Validate model name format (basic check)
        if not model_name or '/' in model_name[0] or model_name.startswith('.'):
            return jsonify({
                'success': False,
                'error': 'Invalid model name format. Use format like "llama3.2", "mistral", or "phi3".'
            }), 400
            
        mapper = SmartMapper()
        
        # Check if Ollama service is available
        if not mapper.is_available():
            return jsonify({
                'success': False,
                'error': 'Ollama service is not available. Please ensure Ollama is running.'
            }), 503
        
        # Check if model already exists
        existing_models = mapper.list_models()
        if any(m.get('name', '').startswith(model_name) for m in existing_models):
            return jsonify({
                'success': True,
                'message': f'Model "{model_name}" is already available.',
                'already_exists': True
            })
        
        # Start model download in background thread
        import threading
        def run_pull():
            try:
                print(f"Starting model pull: {model_name}")
                response = mapper.pull_model(model_name)
                if response:
                    # Consume the streaming response
                    for line in response.iter_lines():
                        if line:
                            print(f"Pull progress: {line.decode('utf-8')}")
                print(f"Model pull completed: {model_name}")
            except Exception as e:
                print(f"Model pull failed for {model_name}: {str(e)}")
                
        threading.Thread(target=run_pull, daemon=True).start()
        
        return jsonify({
            'success': True,
            'message': f'Started downloading model "{model_name}". This may take several minutes depending on model size. Refresh the model list to check when it\'s available.',
            'model_name': model_name
        })
    except Exception as e:
        return jsonify({
            'success': False, 
            'error': f'Failed to start model download: {str(e)}'
        }), 500


@app.route('/api/apply-mapping', methods=['POST'])
def apply_mapping():
    """Apply column mapping to the uploaded file"""
    import pandas as pd
    try:
        data = request.get_json(silent=True) or {}
        mapping = data.get('mapping')
        
        # D-T2: Require explicit researcher approval
        if data.get('researcher_approved') is not True:
            return jsonify({
                'success': False,
                'error': 'Researcher approval required before applying mappings.'
            }), 403
        if not isinstance(mapping, dict) or not mapping:
            return jsonify({
                'success': False,
                'error': 'A valid mapping object is required.'
            }), 400

        # D-T2: Validate date type and require separate stand-in approval
        date_kind = data.get('date_kind', 'unknown')

        if date_kind not in ('event', 'interview', 'unknown'):
            return jsonify({
                'success': False,
                'error': 'Invalid date_kind value.'
            }), 400

        if date_kind == 'interview':
            if 'TraffickingEvent.date' not in mapping.values():
                return jsonify({
                    'success': False,
                    'error': 'Interview date requires a TraffickingEvent.date mapping.'
                }), 400

            if data.get('interview_date_approved') is not True:
                return jsonify({
                    'success': False,
                    'error': 'Explicit researcher approval required for interview-date stand-in.'
                }), 403


        # D-T2: Validate mapping targets against the current CDM
        from models import get_cdm_schema

        cdm_schema = get_cdm_schema()
        allowed_targets = {
            f"{entity_name}.{field['name']}"
            for entity_name, entity in cdm_schema.items()
            for field in entity['fields']
        }

        selected_targets = [
            target for target in mapping.values() if target
        ]

        if any(
            not isinstance(target, str) or target not in allowed_targets
            for target in selected_targets
        ):
            return jsonify({
                'success': False,
                'error': 'Mapping contains an invalid CDM target.'
            }), 400

        if len(selected_targets) != len(set(selected_targets)):
            return jsonify({
                'success': False,
                'error': 'Multiple source columns cannot map to the same CDM target.'
            }), 400
            
        # Filter out nulls/empty mappings
        rename_dict = {k: v for k, v in mapping.items() if v}
        
        if not rename_dict:
            return jsonify({'success': True, 'message': 'No changes needed'})
            
        base_dir = Path('/workspace')
        excel_path = base_dir / 'data.xlsx'
        
        if excel_path.exists():
            df = pd.read_excel(excel_path)
            # D-T2: Reject mappings with missing source columns
            missing_sources = [
                source for source in rename_dict
                if source not in df.columns
            ]
            if missing_sources:
                return jsonify({
                    'success': False,
                    'error': 'Mapping contains source columns not found in the dataset.',
                    'missing_sources': missing_sources
                }), 400

            df.rename(columns=rename_dict, inplace=True)

            # D-T2: Stage the Excel update and save the approved decision.
            def write_staged_excel(staged_path):
                df.to_excel(staged_path, index=False)

            record_id = apply_with_decision_record(
                source_path=excel_path,
                write_staged_file=write_staged_excel,
                mapping=rename_dict,
                date_kind=date_kind,
                researcher_approved=data.get('researcher_approved'),
                interview_date_approved=data.get('interview_date_approved')
            )

            return jsonify({
                'success': True,
                'message': 'Excel file updated',
                'decision_record_id': record_id
            })

            
        # Check JSON
        uploads_dir = base_dir / 'uploads'
        if uploads_dir.exists():
            json_files = list(uploads_dir.glob('*.json'))
            if json_files:
                file_path = json_files[0]
                with open(file_path, 'r') as f:
                    json_data = json.load(f)
                # D-T2: Validate JSON records before applying mappings
                if (
                    not isinstance(json_data, list)
                    or not json_data
                    or not all(isinstance(record, dict) for record in json_data)
                ):
                    return jsonify({
                        'success': False,
                        'error': 'JSON data must be a non-empty list of records.'
                    }), 400

                # D-T2: Reject mappings with missing source columns
                missing_sources = [
                    source for source in rename_dict
                    if any(source not in record for record in json_data)
                ]

                if missing_sources:
                    return jsonify({
                        'success': False,
                        'error': 'Mapping contains source columns not found in the dataset.',
                        'missing_sources': missing_sources
                    }), 400
                
                # Update keys in all records
                new_data = []
                for record in json_data:
                    new_record = {}
                    for k, v in record.items():
                        new_key = rename_dict.get(k, k)
                        new_record[new_key] = v
                    new_data.append(new_record)
                    

                # D-T2: Stage the JSON update and record the approved decision.
                def write_staged_json(staged_path):
                    with open(staged_path, 'w', encoding='utf-8') as f:
                        json.dump(new_data, f, indent=2)

                record_id = apply_with_decision_record(
                    source_path=file_path,
                    write_staged_file=write_staged_json,
                    mapping=rename_dict,
                    date_kind=date_kind,
                    researcher_approved=data.get('researcher_approved'),
                    interview_date_approved=data.get('interview_date_approved')
                )

                return jsonify({
                    'success': True,
                    'message': 'JSON file updated',
                    'decision_record_id': record_id
                })

                
        return jsonify({'success': False, 'error': 'No file found to update'}), 404
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/data-preview', methods=['GET'])
def get_data_preview():
    """Get preview of uploaded data (first 10 rows with column info)"""
    import pandas as pd
    try:
        base_dir = Path('/workspace')
        excel_path = base_dir / 'data.xlsx'
        
        if excel_path.exists():
            df = pd.read_excel(excel_path, nrows=10)
            # Replace NaN with None (which becomes null in JSON)
            # Ali begin: Null-safe preview: object dtype keeps None, a number column would turn it back into NaN
            df = df.astype(object).where(pd.notna(df), None)
            # Ali end: Null-safe preview
            return jsonify({
                'success': True,
                'preview': df.to_dict('records'),
                'columns': df.columns.tolist(),
                'dtypes': {col: str(dtype) for col, dtype in df.dtypes.items()},
                'row_count': len(pd.read_excel(excel_path))
            })
            
        uploads_dir = base_dir / 'uploads'
        if uploads_dir.exists():
            json_files = list(uploads_dir.glob('*.json'))
            if json_files:
                with open(json_files[0], 'r') as f:
                    data = json.load(f)
                    preview = data[:10] if isinstance(data, list) else [data]
                    return jsonify({
                        'success': True,
                        'preview': preview,
                        'columns': list(preview[0].keys()) if preview else [],
                        'row_count': len(data) if isinstance(data, list) else 1
                    })
        
        return jsonify({'success': False, 'error': 'No data file found'}), 404
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/transform-column', methods=['POST'])
def transform_column():
    """Apply transformations to a specific column"""
    import pandas as pd
    import re
    from datetime import datetime as dt
    
    try:
        data = request.get_json()
        column_name = data.get('column')
        transform_type = data.get('transform_type')
        options = data.get('options', {})
        
        if not column_name or not transform_type:
            return jsonify({'success': False, 'error': 'Column name and transform type required'}), 400
        
        base_dir = Path('/workspace')
        excel_path = base_dir / 'data.xlsx'
        
        if excel_path.exists():
            df = pd.read_excel(excel_path)
        else:
            uploads_dir = base_dir / 'uploads'
            json_files = list(uploads_dir.glob('*.json'))
            if json_files:
                df = pd.read_json(json_files[0])
            else:
                return jsonify({'success': False, 'error': 'No data file found'}), 404
        
        if column_name not in df.columns:
            return jsonify({'success': False, 'error': f'Column "{column_name}" not found'}), 404
        
        # Apply transformation
        if transform_type == 'to_categorical':
            # Convert numerical ranges to categories
            # First check if column is actually numerical
            if pd.api.types.is_numeric_dtype(df[column_name]):
                bins = options.get('bins', [0, 18, 35, 60, 100])
                labels = options.get('labels', ['Child', 'Young Adult', 'Adult', 'Senior'])
                df[column_name] = pd.cut(df[column_name], bins=bins, labels=labels, include_lowest=True)
            else:
                return jsonify({
                    'success': False, 
                    'error': f'Column "{column_name}" is not numerical. It contains: {df[column_name].dtype}. Use this transformation only on numerical columns like age.'
                }), 400
            
        elif transform_type == 'to_numerical':
            # Convert categorical to numerical
            mapping = options.get('mapping', {})
            if mapping:
                df[column_name] = df[column_name].map(mapping)
            else:
                # Auto-detect common binary patterns
                unique_vals = df[column_name].dropna().unique()
                if len(unique_vals) <= 2:
                    # Binary column - use 1/0
                    # Check for Yes/No pattern
                    unique_lower = [str(v).lower() for v in unique_vals]
                    if 'yes' in unique_lower or 'no' in unique_lower:
                        df[column_name] = df[column_name].apply(
                            lambda x: 1 if str(x).lower() in ['yes', 'y', 'true', '1'] else 0 if str(x).lower() in ['no', 'n', 'false', '0'] else None
                        )
                    else:
                        # Generic binary: first unique = 0, second = 1
                        df[column_name] = df[column_name].map({unique_vals[0]: 0, unique_vals[1]: 1})
                else:
                    # Multi-category: auto-generate numeric codes
                    df[column_name] = pd.Categorical(df[column_name]).codes
                
        elif transform_type == 'normalize_case':
            # Convert text case
            case_type = options.get('case', 'title')  # title, upper, lower
            # Preserve NaN values
            mask = df[column_name].notna()
            if case_type == 'title':
                df.loc[mask, column_name] = df.loc[mask, column_name].astype(str).str.title()
            elif case_type == 'upper':
                df.loc[mask, column_name] = df.loc[mask, column_name].astype(str).str.upper()
            elif case_type == 'lower':
                df.loc[mask, column_name] = df.loc[mask, column_name].astype(str).str.lower()
                
        elif transform_type == 'format_date':
            # Standardize date format
            target_format = options.get('format', '%Y-%m-%d')
            df[column_name] = pd.to_datetime(df[column_name], errors='coerce').dt.strftime(target_format)
            
        elif transform_type == 'clean_text':
            # Remove special characters, extra spaces
            df[column_name] = df[column_name].fillna('').astype(str).apply(
                lambda x: re.sub(r'[^\w\s-]', '', x).strip() if x not in ['nan', 'None', ''] else ''
            )
            
        elif transform_type == 'fill_missing':
            # Fill missing values (NaN, None, empty strings)
            fill_value = options.get('value', 'Unknown')
            # Replace NaN with fill_value
            df[column_name] = df[column_name].fillna(fill_value)
            # Also replace empty strings if they exist
            df[column_name] = df[column_name].replace('', fill_value)
            df[column_name] = df[column_name].replace('nan', fill_value)
            df[column_name] = df[column_name].replace('None', fill_value)
            
        else:
            return jsonify({'success': False, 'error': f'Unknown transform type: {transform_type}'}), 400
        
        # Save back
        if excel_path.exists():
            df.to_excel(excel_path, index=False)
        else:
            df.to_json(json_files[0], orient='records', indent=2)
        
        # Get preview with proper null handling
        preview_data = df[column_name].head(5)
        # Ali begin: Null-safe column preview: the same NaN fix as the data preview
        preview_data = preview_data.astype(object).where(pd.notna(preview_data), None)
        # Ali end: Null-safe column preview
        
        return jsonify({
            'success': True,
            'message': f'Transformation "{transform_type}" applied to column "{column_name}"',
            'preview': preview_data.tolist()
        })
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/suggest-mapping', methods=['POST'])
def suggest_mapping():
    """
    Use local AI to intelligently map source columns to CDM schema.
    
    This endpoint uses a local LLM to analyze source data column names
    and suggest appropriate mappings to the Common Data Model schema.
    The AI is strictly constrained to only suggest fields that actually
    exist in models.CDM_SCHEMA, preventing hallucination.
    
    Request JSON:
        {
            "columns": [array of source column names],
            "model": str (optional, default 'llama3'),
            "auto_transform": bool (optional, default true)
        }
        
    Returns:
        JSON response:
        {
            "success": true,
            "mapping": {source_col: "Entity.field" or null},
            "transformations_applied": [{"column": str, "transformation": str}]
        }
        
    Note:
        - All AI inference happens locally - GDPR compliant
        - Requires Ollama service running (docker-compose --profile ai up)
        - AI cannot suggest fields not defined in CDM schema
        - Auto-transformation applies recommended data cleaning
        - Processing time: 30s-5min depending on model size
    """
    import pandas as pd
    import re
    from datetime import datetime as dt
    
    try:
        data = request.get_json()
        source_columns = data.get('columns', [])
        model = data.get('model', 'llama3')
        # D-T2: Suggestions must not modify source data before researcher approval.
        auto_transform = False
        
        # Get CDM schema from models
        from models import get_cdm_schema
        
        mapper = SmartMapper()
        if not mapper.is_available():
            return jsonify({
                'success': False,
                'error': 'Ollama AI service is not available. Please start it with: docker-compose --profile ai up'
            }), 503
            
        result = mapper.suggest_mapping(source_columns, get_cdm_schema(), model=model)
        
        # Extract mapping and transformations from AI response
        if isinstance(result, dict) and 'mapping' in result:
            mapping = result.get('mapping', {})
            transformations = result.get('transformations', {})
        else:
            # Fallback for old format (just mapping)
            mapping = result
            transformations = {}
        
        # Apply transformations automatically if requested
        applied_transformations = []
        if auto_transform and transformations:
            base_dir = Path('/workspace')
            excel_path = base_dir / 'data.xlsx'
            
            if excel_path.exists():
                df = pd.read_excel(excel_path)
                
                for column_name, transform_type in transformations.items():
                    if column_name not in df.columns:
                        continue
                        
                    try:
                        # Apply the transformation (all 6 types)
                        if transform_type == 'fill_missing':
                            df[column_name] = df[column_name].fillna('Unknown')
                            df[column_name] = df[column_name].replace('', 'Unknown')
                            df[column_name] = df[column_name].replace('nan', 'Unknown')
                            df[column_name] = df[column_name].replace('None', 'Unknown')
                            
                        elif transform_type == 'normalize_case':
                            mask = df[column_name].notna()
                            df.loc[mask, column_name] = df.loc[mask, column_name].astype(str).str.title()
                            
                        elif transform_type == 'format_date':
                            df[column_name] = pd.to_datetime(df[column_name], errors='coerce').dt.strftime('%Y-%m-%d')
                            
                        elif transform_type == 'clean_text':
                            df[column_name] = df[column_name].fillna('').astype(str).apply(
                                lambda x: re.sub(r'[^\w\s-]', '', x).strip() if x not in ['nan', 'None', ''] else ''
                            )
                            
                        elif transform_type == 'to_numerical':
                            # Convert Yes/No and other categorical to numbers
                            unique_vals = df[column_name].dropna().unique()
                            if len(unique_vals) <= 2:
                                unique_lower = [str(v).lower() for v in unique_vals]
                                if 'yes' in unique_lower or 'no' in unique_lower:
                                    df[column_name] = df[column_name].apply(
                                        lambda x: 1 if str(x).lower() in ['yes', 'y', 'true', '1'] else 0 if str(x).lower() in ['no', 'n', 'false', '0'] else None
                                    )
                                else:
                                    df[column_name] = df[column_name].map({unique_vals[0]: 0, unique_vals[1]: 1})
                            else:
                                df[column_name] = pd.Categorical(df[column_name]).codes
                                
                        elif transform_type == 'to_categorical':
                            # Only apply to numerical columns
                            if pd.api.types.is_numeric_dtype(df[column_name]):
                                df[column_name] = pd.cut(df[column_name], bins=[0, 18, 35, 60, 100], 
                                                        labels=['Child', 'Young Adult', 'Adult', 'Senior'], 
                                                        include_lowest=True)
                        
                        applied_transformations.append({
                            'column': column_name,
                            'transformation': transform_type
                        })
                    except Exception as e:
                        # Log but don't fail the whole process
                        print(f"Warning: Failed to apply {transform_type} to {column_name}: {e}")
                
                # Save if any transformations were applied
                if applied_transformations:
                    df.to_excel(excel_path, index=False)
        
        return jsonify({
            'success': True,
            'mapping': mapping,
            'transformations_applied': applied_transformations
        })
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


# ============================================================================
# FAIR DATA POINT ENDPOINTS
# ============================================================================

@app.route('/api/fair/info', methods=['GET'])
def get_fair_data_point_info():
    """
    Get EEPA FAIR Data Point metadata and general information.
    
    Returns:
        JSON response:
        {
            "success": true,
            "info": {
                "title": str,
                "description": str,
                "contact": str (email),
                "publisher": str,
                "version": str,
                "catalogs": [array of catalog URLs]
            }
        }
        
    Note:
        This provides overview of the FAIR Data Point including contact
        information for requesting access to datasets.
    """
    try:
        # Certificates are verified (D-S6); FDP_VERIFY_SSL=false only for a known self-signed test server
        fdp_client = FairDataPointClient(verify_ssl=config.FDP_VERIFY_SSL)
        fdp_info = fdp_client.get_fdp_metadata()
        
        if not fdp_info:
            return jsonify({
                'success': False,
                'error': 'Unable to fetch FAIR Data Point metadata'
            }), 500
        
        return jsonify({
            'success': True,
            'info': fdp_info
        }), 200
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/fair/catalogs', methods=['GET'])
def get_fair_catalogs():
    """
    Get all available data catalogs from EEPA FAIR Data Point.
    
    Returns:
        JSON response:
        {
            "success": true,
            "catalogs": [
                {
                    "id": str (URL),
                    "title": str,
                    "description": str,
                    "publisher": str,
                    "contact": str (from FDP info),
                    "license": str (URL),
                    "dataset_count": int,
                    "themes": [array of theme URLs],
                    "issued": str (ISO datetime),
                    "modified": str (ISO datetime)
                },
                ...
            ],
            "count": int
        }
        
    Note:
        Users can browse catalogs to understand available datasets before
        requesting access credentials from the data owner.
    """
    try:
        # Certificates are verified (D-S6); FDP_VERIFY_SSL=false only for a known self-signed test server
        fdp_client = FairDataPointClient(verify_ssl=config.FDP_VERIFY_SSL)
        
        # Get FDP info for contact information
        fdp_info = fdp_client.get_fdp_metadata()
        contact_email = fdp_info.get('contact') if fdp_info else None
        
        # Get all catalogs
        catalogs = fdp_client.get_catalogs()
        
        # Enhance catalogs with contact info
        # (dataset_count is already calculated in get_catalogs)
        enhanced_catalogs = []
        for catalog in catalogs:
            catalog['contact'] = contact_email
            enhanced_catalogs.append(catalog)
        
        return jsonify({
            'success': True,
            'catalogs': enhanced_catalogs,
            'count': len(enhanced_catalogs)
        }), 200
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/fair/catalogs/<path:catalog_id>', methods=['GET'])
def get_fair_catalog_details(catalog_id: str):
    """
    Get detailed information about a specific catalog including datasets.
    
    Args:
        catalog_id: URL-encoded catalog ID (URL)
        
    Returns:
        JSON response with catalog details and list of datasets.
        
    Note:
        This allows users to explore what data is available in a catalog
        before requesting access.
    """
    try:
        # Decode the catalog URL
        import urllib.parse
        catalog_url = urllib.parse.unquote(catalog_id)
        
        # Certificates are verified (D-S6); FDP_VERIFY_SSL=false only for a known self-signed test server
        fdp_client = FairDataPointClient(verify_ssl=config.FDP_VERIFY_SSL)
        catalog = fdp_client.get_catalog_details(catalog_url)
        
        if not catalog:
            return jsonify({
                'success': False,
                'error': 'Catalog not found'
            }), 404
        
        # Get datasets in this catalog
        datasets = fdp_client.get_datasets(catalog_url)
        catalog['datasets_details'] = datasets
        
        return jsonify({
            'success': True,
            'catalog': catalog
        }), 200
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500





if __name__ == '__main__':
    # Finding H2: debug mode is off unless it is asked for explicitly. With
    # FLASK_ENV=production (the default) the Werkzeug debugger is never exposed.
    debug = config.FLASK_DEBUG and not IS_PRODUCTION
    if debug:
        app.logger.warning("Starting with the Werkzeug debugger enabled. "
                           "Never do this on a shared or reachable host.")
    app.run(host=config.FLASK_HOST, port=config.FLASK_PORT, debug=debug)
