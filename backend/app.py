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
from data_protection import checked_key, entered_keys, protect_results, use_keys
import config
import hashlib
import hmac
from models import Connection, ConnectionManager, UserManager
from utils.allegrograph import AllegroGraphClient
from utils.ai_mapper import SmartMapper
from utils.fair_data_point import FairDataPointClient
from dt2_mapping_record import save_mapping_decision, apply_with_decision_record
# Ali begin: Manifest import: the app writes the ingestion manifests of the connections
import ingestion_manifests
from secret_store import encrypt_secret
import shutil
from uuid import UUID
from thinx_ingestion_metadata import allowlist_problem, connection_target, manifest_for_connection
# Ali end: Manifest import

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
    'suggest_value_review', 'approve_value_review',
    'get_ingestion_details', 'confirm_ingestion_details', 'show_data_key',
}
# Ali begin: Repository administrators: ingestion through their own connections and upload folder
REPOSITORY_ADMIN_ENDPOINTS = {
    'upload_file', 'validate_data', 'push_to_allegrograph', 'get_file_columns',
    'apply_mapping', 'get_data_preview', 'transform_column', 'suggest_mapping',
    'suggest_value_review', 'approve_value_review',
    'get_ingestion_details', 'confirm_ingestion_details', 'show_data_key',
}

def may_ingest(user):
    return bool(user.get('is_admin') or user.get('is_repository_admin'))

def own_workspace(user_id):
    return connection_manager.storage_path.parent / 'workspaces' / str(UUID(user_id))

def workspace_dir():
    """Upload folder of the current user; administrators share the project folder."""
    if g.current_user.get('is_admin'):
        return Path(app.config.get('DT2_WORKSPACE', '/workspace'))
    folder = own_workspace(g.current_user['id'])
    folder.mkdir(parents=True, exist_ok=True)
    return folder
# Ali end: Repository administrators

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
    # Ali begin: Active flag: shown as chosen by the current user
    active = connection_manager.get_active_connection(g.current_user)
    return {**{k: v for k, v in connection.items() if k not in {'password', 'data_keys', 'active_for'}},
            'is_active': active is not None and active['id'] == connection['id']}
    # Ali end: Active flag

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
    return connection_manager.get_active_connection(g.current_user)

# Ali begin: Manifest upkeep: the manifest files follow the connections without manual editing
def ingestion_manifest_path():
    """Default manifest; the manifests of the connections are kept beside it."""
    configured = app.config.get("THINX_INGESTION_MANIFEST") or os.getenv("THINX_INGESTION_MANIFEST")
    return Path(configured or connection_manager.storage_path.parent / 'ingestion' / 'manifest.json')

def entered_details(data):
    """Dataset details sent with a connection form, checked; None when there are none."""
    details = data.get('ingestion_details')
    if details is None:
        return None
    if not may_ingest(g.current_user):
        raise PermissionError('Only an administrator can enter dataset details.')
    return ingestion_manifests.clean_details(details)

def entered_key(data):
    """Data key pasted into a connection form, checked; None when the field is empty."""
    if not data.get('data_key'):
        return None
    if not may_ingest(g.current_user):
        raise PermissionError('Only an administrator can enter a data key.')
    return checked_key(data['data_key'])

def holds_key(connection):
    """The data key belongs to the owner of the connection, also towards other administrators."""
    owner = user_manager.get_user(connection.get('user_id') or '')
    return not owner or not may_ingest(owner) or owner['id'] == g.current_user['id']

def keep_manifest(action, *args):
    """Run a manifest change; a storage problem must not undo the connection change itself."""
    try:
        return action(ingestion_manifest_path(), *args)
    except (OSError, ValueError) as e:
        print(f"[Manifest] {action.__name__} failed: {type(e).__name__}")
        return None
# Ali end: Manifest upkeep

# Files written by the processing and RDF steps; they hold victim data in plaintext (S2).
# Ali begin: Uploaded source in cleanup: the uploaded spreadsheet is removed together with the processing files
INTERMEDIATE_FILES = ('data.xlsx', 'victims.json', 'cleaned_data.json', 'final.json', 'Human_trafficking_output.ttl')
# Ali end: Uploaded source in cleanup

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
    if request.endpoint in ADMIN_ONLY_ENDPOINTS and not user.get('is_admin') and not (
            user.get('is_repository_admin') and request.endpoint in REPOSITORY_ADMIN_ENDPOINTS):
        return jsonify({'success': False, 'error': 'Admin privileges required'}), 403
    
    # Connection objects must only be addressed by their owner.
    connection_id = (request.view_args or {}).get('connection_id')
    if connection_id and not owned_connection(connection_id):
        return jsonify({'success': False, 'error': 'Connection not found'}), 404
    
    # Connection-based data operations require an authorized connection.
    if request.endpoint in {'execute_query', 'get_data', 'get_statistics', 'get_encrypted_values'}:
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
            # Ali begin: Upload folder of a deleted user: it may still hold unencrypted data
            shutil.rmtree(own_workspace(user_id), ignore_errors=True)
            # Ali end: Upload folder of a deleted user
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
        
        # Ali begin: Details on create: checked before anything is saved
        details = entered_details(data)
        data_key = entered_key(data)
        # Ali end: Details on create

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

        # Ali begin: Manifest on create: a draft that blocks uploads until it is confirmed at Step 5
        if connection_type == 'allegrograph':
            connection_manager.set_data_key(saved_connection['id'], data_key)
            keep_manifest(ingestion_manifests.save_draft, saved_connection, details)
        # Ali end: Manifest on create

        # Ali begin: First connection of a user: active at once
        if connection_manager.get_active_connection(g.current_user) is None:
            connection_manager.set_active_connection(saved_connection['id'], user_id)
        # Ali end: First connection of a user
        
        return jsonify({
            'success': True,
            'message': 'Connection created successfully',
            'connection': public_connection(saved_connection)
        }), 201

    # Ali begin: Details errors on create: wrong or forbidden dataset details
    except PermissionError as e:
        return jsonify({'success': False, 'error': str(e)}), 403
    except ValueError as e:
        return jsonify({'success': False, 'error': str(e)}), 400
    # Ali end: Details errors on create
        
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
        # Ali begin: State before the edit: used to see whether the target or the details changed
        details = entered_details(data)
        data_key = entered_key(data)
        previous = connection_manager.get_connection(connection_id)
        if data_key and previous and not holds_key(previous):
            raise PermissionError('Only the owner of this connection can enter its data key.')
        # Ali end: State before the edit
        updated_connection = connection_manager.update_connection(connection_id, data)
        
        if not updated_connection:
            return jsonify({
                'success': False,
                'error': 'Connection not found'
            }), 404

        # Ali begin: Data key on edit: a pasted key goes first, the earlier ones still decrypt
        if data_key:
            connection_manager.set_data_key(connection_id, data_key)
        # Ali end: Data key on edit

        # Ali begin: Manifest on edit: another target or other details need a new confirmation
        if updated_connection.get('type') == 'allegrograph':
            stored = (keep_manifest(ingestion_manifests.read_manifest, connection_id) or {}).get('details')
            if (connection_target(previous) != connection_target(updated_connection)
                    or (details is not None and details != stored)):
                keep_manifest(ingestion_manifests.save_draft, updated_connection, details)
        # Ali end: Manifest on edit
        
        return jsonify({
            'success': True,
            'message': 'Connection updated successfully',
            'connection': public_connection(updated_connection)
        }), 200

    # Ali begin: Details errors on edit: wrong or forbidden dataset details
    except PermissionError as e:
        return jsonify({'success': False, 'error': str(e)}), 403
    except ValueError as e:
        return jsonify({'success': False, 'error': str(e)}), 400
    # Ali end: Details errors on edit
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/connections/<connection_id>', methods=['DELETE'])
def delete_connection(connection_id):
    """Delete a connection"""
    try:
        # Ali begin: Keys before the delete: without them the encrypted values could never be read again
        deleted = connection_manager.get_connection(connection_id) or {}
        # Ali end: Keys before the delete
        success = connection_manager.delete_connection(connection_id)
        
        if not success:
            return jsonify({
                'success': False,
                'error': 'Connection not found'
            }), 404

        # Ali begin: Manifest on delete: archived with the encrypted data keys, not deleted
        keep_manifest(ingestion_manifests.save_keys, connection_id,
                      encrypt_secret(' '.join(deleted.get('data_keys') or [])))
        keep_manifest(ingestion_manifests.archive, connection_id)
        # Ali end: Manifest on delete
        
        return jsonify({
            'success': True,
            'message': 'Connection deleted successfully'
        }), 200
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


# Ali begin: Data key endpoint: shown once to the owner, since reading encrypted values needs the key itself
@app.route('/api/connections/<connection_id>/data-key', methods=['POST'])
def show_data_key(connection_id):
    """Return the data key of a connection one time, made now if there is none yet"""
    if not holds_key(owned_connection(connection_id)):
        return jsonify({'success': False, 'error': 'Only the owner of this connection can see its data key.'}), 403
    key = connection_manager.show_data_key_once(connection_id)
    if key is None:
        return jsonify({'success': False, 'error': 'The data key was shown before and is not shown again.'}), 409
    response = jsonify({'success': True, 'data_key': key})
    response.headers['Cache-Control'] = 'no-store'
    return response, 200
# Ali end: Data key endpoint


# Ali begin: Dataset details endpoints: the Step 5 form reads and confirms the details
def target_approved(manifest, connection):
    """True when the server settings or an administrator allow this server and repository."""
    return (allowlist_problem(connection) is None
            or ingestion_manifests.target_approval(manifest, connection) is not None)


@app.route('/api/connections/<connection_id>/ingestion-details', methods=['GET'])
def get_ingestion_details(connection_id):
    """Return the stored dataset details of a connection (admin only)"""
    try:
        manifest = ingestion_manifests.read_manifest(ingestion_manifest_path(), connection_id)
    except (OSError, ValueError):
        return jsonify({'success': False, 'error': 'Dataset details could not be read.'}), 500
    return jsonify({
        'success': True,
        'details': manifest.get('details') or ingestion_manifests.clean_details({}),
        'confirmed': manifest.get('status') == 'confirmed',
        'target_approved': target_approved(manifest, owned_connection(connection_id)),
    }), 200


@app.route('/api/connections/<connection_id>/ingestion-details', methods=['PUT'])
def confirm_ingestion_details(connection_id):
    """Bind confirmed dataset details to the approved dataset in the workspace (admin only)"""
    from dt2_pipeline_input import load_approved_pipeline_input
    from thinx_ingestion_metadata import load_ingestion_manifest

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'success': False, 'error': 'Invalid dataset details.'}), 400

    connection = owned_connection(connection_id)
    path = ingestion_manifest_path()
    try:
        approve_target = data.get('approve_target') is True
        stored = ingestion_manifests.read_manifest(path, connection_id)
        if not approve_target and not target_approved(stored, connection):
            raise ValueError('Approve this server and repository for the data first.')
        approved = load_approved_pipeline_input(
            workspace_dir(),
            data.get('decision_record_id'),
            g.current_user['id'],
        )
        manifest = ingestion_manifests.confirm(
            path, connection, data.get('details'),
            approved['source_sha256'], g.current_user['id'],
            approve_target=approve_target,
        )
        ### The push runs the same checks; running them now shows a refused target early
        load_ingestion_manifest(path, connection_id, connection)
        ### Older connections get their own data key before their first upload
        connection_manager.set_data_key(connection_id)
    except FileNotFoundError:
        return jsonify({'success': False, 'error': 'The approved dataset is no longer available. Upload it again.'}), 400
    except (ValueError, KeyError) as e:
        message = str(e) if isinstance(e, ValueError) else 'Dataset details are incomplete.'
        return jsonify({'success': False, 'error': message}), 400
    except OSError:
        return jsonify({'success': False, 'error': 'Dataset details could not be stored.'}), 500

    return jsonify({
        'success': True,
        'details': manifest['details'],
        'version_uri': manifest['version_uri'],
        'version_number': manifest['versions'][manifest['dataset_scope']]['number'],
    }), 200
# Ali end: Dataset details endpoints


@app.route('/api/connections/<connection_id>/activate', methods=['POST'])
def activate_connection(connection_id):
    """Set a connection as active"""
    try:
        success = connection_manager.set_active_connection(connection_id, g.current_user['id'])
        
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
        active_connection = chosen_connection(None)
        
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
            "connection_id": str (optional, uses active connection if not provided),
            "data_key": str (optional, needed to read encrypted values)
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
        
        # Ali begin: Key for the query: checked before the database is asked
        try:
            keys = entered_keys(data.get('data_key'))
        except ValueError as e:
            return jsonify({'success': False, 'error': str(e)}), 400
        # Ali end: Key for the query

        # Get connection (use specified or active)
        connection = chosen_connection(connection_id)
        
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
        
        results = protect_results(ag_client.execute_query(query), g.current_user, keys)
        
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
    """Return one row per incident in the current dataset-version graphs."""
    try:
        connection_id = request.args.get('connection_id')
        limit = request.args.get('limit', 100, type=int)
        offset = request.args.get('offset', 0, type=int)

        if not 1 <= limit <= 1000 or offset < 0:
            return jsonify({
                'success': False,
                'error': 'Limit must be between 1 and 1000; offset must be non-negative.'
            }), 400

        connection = chosen_connection(connection_id)
        if not connection:
            return jsonify({
                'success': False,
                'error': 'No connection specified or active'
            }), 400

        ag_client = AllegroGraphClient(
            connection['host'],
            connection['port'],
            connection['repository'],
            connection['username'],
            connection['password']
        )

        # Match the incident and location scope used by get_statistics().
        # Do not query the separate restricted named graphs.
        query = f"""
        PREFIX hds: <https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/hds-cdm.ttl#>
        PREFIX schema: <http://schema.org/>
        PREFIX dcterms: <http://purl.org/dc/terms/>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT ?incident
               (GROUP_CONCAT(DISTINCT ?eventDateText; SEPARATOR=", ") AS ?date)
               (GROUP_CONCAT(DISTINCT ?interviewDateText; SEPARATOR=", ") AS ?interview_date)
               (GROUP_CONCAT(DISTINCT ?locationText; SEPARATOR=", ") AS ?location)
        WHERE {{
            GRAPH ?version {{
                ?version a hds:DatasetVersion .
                ?incident a hds:Incident ;
                    dcterms:isPartOf ?version .
                OPTIONAL {{
                    ?incident schema:location ?place ;
                        hds:hasLocation ?assertion .
                    ?place a dcterms:Location .
                    ?assertion a hds:LocationAssertion ;
                        hds:locationType hds:incidentLocation ;
                        hds:standardisedLocation ?standardised .
                    FILTER (STR(?place) = STR(?standardised))
                    OPTIONAL {{ ?place rdfs:label ?placeLabel . }}
                }}
                OPTIONAL {{ ?incident schema:startDate ?eventDate . }}
                OPTIONAL {{ ?incident hds:interviewDate ?interviewDate . }}
                BIND(COALESCE(STR(?eventDate), "") AS ?eventDateText)
                BIND(COALESCE(STR(?interviewDate), "") AS ?interviewDateText)
                BIND(COALESCE(STR(?placeLabel), STR(?place), "") AS ?locationText)
            }}
        }}
        GROUP BY ?incident
        ORDER BY STR(?incident)
        LIMIT {limit}
        OFFSET {offset}
        """

        rows = ag_client.execute_query(query)
        results = protect_results(rows, g.current_user)

        # Log counts only, never incident details.
        app.logger.info('[Data] Query returned %s incidents', len(results))
        return jsonify({
            'success': True,
            'data': results,
            'count': len(results),
            'limit': limit,
            'offset': offset
        }), 200

    except Exception as e:
        return jsonify(safe_error(e, 'Failed to load incident data')), 500


# Ali begin: Encrypted values endpoint: lists them per incident, readable with the entered data key
@app.route('/api/encrypted-values', methods=['POST'])
def get_encrypted_values():
    """Return the encrypted values of the repository with their field and incident"""
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    limit, offset = data.get('limit', 50), data.get('offset', 0)
    if type(limit) is not int or type(offset) is not int or not 1 <= limit <= 1000 or offset < 0:
        return jsonify({'success': False, 'error': 'Invalid page.'}), 400
    try:
        keys = entered_keys(data.get('data_key'))
    except ValueError as e:
        return jsonify({'success': False, 'error': str(e)}), 400

    connection = chosen_connection(data.get('connection_id'))
    if not connection:
        return jsonify({'success': False, 'error': 'No connection specified or active'}), 400

    query = f"""
    PREFIX hds: <https://vodan-development.github.io/HDS-Centralized-Common-Data-Model/hds-cdm.ttl#>
    SELECT DISTINCT ?incident ?record ?field ?heading ?value WHERE {{
        GRAPH ?values {{
            ?record ?field ?value .
            FILTER (isLiteral(?value) && STRSTARTS(STR(?value), "enc:v1:"))
        }}
        OPTIONAL {{ GRAPH ?headings {{ ?record hds:sourceColumn ?heading . }} }}
        OPTIONAL {{
            GRAPH ?links {{ ?incident ?link ?record . }}
            GRAPH ?types {{ ?incident a hds:Incident . }}
        }}
    }}
    ORDER BY STR(COALESCE(?incident, ?record)) STR(?field) STR(?heading) STR(?value)
    LIMIT {limit} OFFSET {offset}
    """
    try:
        client = AllegroGraphClient(connection['host'], connection['port'], connection['repository'],
                                    connection['username'], connection['password'])
        rows = protect_results(client.execute_query(query), g.current_user, keys)
    except Exception as e:
        return jsonify(safe_error(e, 'Failed to load the encrypted values')), 500
    response = jsonify({'success': True, 'values': rows})
    response.headers['Cache-Control'] = 'no-store'
    return response, 200
# Ali end: Encrypted values endpoint


@app.route('/api/statistics', methods=['GET'])
def get_statistics():
    """Get statistics from active connection"""
    try:
        connection_id = request.args.get('connection_id')
        
        # Get connection
        connection = chosen_connection(connection_id)
        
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
        from dt2_schema_draft import DRAFT_CDM_SCHEMA
        # Ali begin: Reserved targets import: the mandatory-concept targets the review screen must not offer
        from dt2_mandatory_mapping import RESERVED_TARGETS
        # Ali end: Reserved targets import
        schema = DRAFT_CDM_SCHEMA

        return jsonify({
            'success': True,
            'schema': schema,
            # Ali begin: Reserved targets: one source of truth for the frontend's optional target filter
            'reserved_targets': sorted(RESERVED_TARGETS)
            # Ali end: Reserved targets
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
        base_dir = workspace_dir()
        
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
        
        base_dir = workspace_dir()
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


def value_review_directory():
    return Path(app.config.get(
        "DT2_VALUE_REVIEW_DIR",
        DATA_DIR / "value_reviews",
    ))


def value_review_context(data):
    from dt2_pipeline_input import load_approved_pipeline_input
    from thinx_ingestion_metadata import load_ingestion_manifest

    if not isinstance(data, dict):
        raise ValueError("Invalid value review request.")

    connection_id = data.get("connection_id")
    record_id = data.get("decision_record_id")

    if (
        not isinstance(connection_id, str)
        or not connection_id
        or not isinstance(record_id, str)
        or not record_id
    ):
        raise ValueError("Connection and mapping approval required.")

    connection = owned_connection(connection_id)

    if not connection:
        raise ValueError("Connection not found.")

    # Ali begin: Manifest lookup for the review: the connection's own manifest or the default one
    manifest_path = ingestion_manifest_path()

    if not manifest_for_connection(manifest_path, connection_id).is_file():
        raise ValueError("Trusted ingestion metadata required.")
    # Ali end: Manifest lookup for the review

    manifest, _ = load_ingestion_manifest(
        manifest_path, connection_id, connection
    )

    if manifest.get("value_review_required") is not True:
        raise ValueError("Value review is not enabled for this version.")

    approved = load_approved_pipeline_input(
        workspace_dir(),
        record_id,
        g.current_user["id"],
    )

    if approved["source_sha256"] != manifest["source_sha256"]:
        raise ValueError("Dataset does not match ingestion manifest.")

    return approved, {
        "dataset_scope": manifest["dataset_scope"],
        "version_uri": manifest["version_uri"],
        "connection_id": connection_id,
    }


@app.route('/api/value-review/suggest', methods=['POST'])
def suggest_value_review():
    from dt2_value_review import (
        collect_issues, suggest_values, VOCABULARY,
        source_supported_dates,
    )
    from dt2_value_decisions import create_review
    from thinx_semantic_profile import load_semantic_profile

    try:
        approved, context = value_review_context(
            request.get_json(silent=True)
        )

        bundle, _ = load_semantic_profile()

        # Ali begin: Review model: the deployment can name another local model
        model = os.getenv("VALUE_REVIEW_MODEL", "").strip() or "llama3.2:3b"
        # Ali end: Review model

        issues = suggest_values(
            collect_issues(approved),
            bundle.ontology,
            model=model,
        )

        review_id = create_review(
            value_review_directory(),
            approved,
            context,
            issues,
            model,
        )

        public_issues = []

        for issue in issues:
            options = []

            if issue["kind"] == "unknown_vocabulary":
                options = list(VOCABULARY)
            elif issue["kind"] == "unreadable_date":
                options = source_supported_dates(
                    issue["original"]
                )

            public_issues.append({
                **issue,
                "options": options,
            })

        response = jsonify({
            "success": True,
            "review_id": review_id,
            "version_uri": context["version_uri"],
            "issues": public_issues,
        })

        response.headers["Cache-Control"] = "no-store"

        return response, 200

    except ValueError:
        return jsonify({
            "success": False,
            "error": "Value review request is invalid or unavailable.",
        }), 400

    except Exception:
        return jsonify({
            "success": False,
            "error": "Local value review service unavailable.",
        }), 503


@app.route('/api/value-review/approve', methods=['POST'])
def approve_value_review():
    from dt2_value_decisions import approve_review

    try:
        data = request.get_json(silent=True)

        approved, context = value_review_context(data)

        record_id = approve_review(
            value_review_directory(),
            approved,
            context,
            data.get("review_id"),
            data.get("decisions"),
        )

        return jsonify({
            "success": True,
            "value_decision_record_id": record_id,
        }), 200

    except (ValueError, KeyError, TypeError):
        return jsonify({
            "success": False,
            "error": "Value review decisions could not be verified.",
        }), 400

    except Exception:
        return jsonify({
            "success": False,
            "error": "Value review storage unavailable.",
        }), 503


@app.route('/api/push-to-allegrograph', methods=['POST'])
def push_to_allegrograph():
    """Ingest only approved and semantically validated datasets."""

    from thinx_ingestion_service import ingest_approved_dataset
    from thinx_ingestion_metadata import load_ingestion_manifest

    from thinx_allegrograph_transport import (
        AllegroGraphUploadError,
        VersionAlreadyExists,
    )

    from dt3_preupload_flow import DT3UploadBlocked
    from dt3_public_feedback import public_validation_report

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "success": False,
            "error": "Invalid ingestion request.",
        }), 400

    connection_id = data.get("connection_id")
    record_id = data.get("decision_record_id")

    if (
        not isinstance(connection_id, str)
        or not connection_id
        or not isinstance(record_id, str)
        or not record_id
    ):
        return jsonify({
            "success": False,
            "error": (
                "Connection and approved mapping "
                "decision record are required."
            ),
        }), 400

    connection = owned_connection(connection_id)

    if not connection:
        return jsonify({
            "success": False,
            "error": "Connection not found.",
        }), 404

    # Ali begin: Manifest lookup for the push: the connection's own manifest or the default one
    manifest_path = ingestion_manifest_path()

    if not manifest_for_connection(manifest_path, connection_id).is_file():
        return jsonify({
            "success": False,
            "error": "The dataset details of this connection are missing. Confirm them at Step 5.",
        }), 503
    # Ali end: Manifest lookup for the push

    # Emre begin: report why the trusted manifest or target was rejected
    # (these messages are fixed texts from thinx_ingestion_metadata, no data values)
    try:
        manifest, metadata = load_ingestion_manifest(
            manifest_path,
            connection_id,
            connection,
        )
    except (ValueError, KeyError, OSError) as exc:
        message = str(exc) if isinstance(exc, ValueError) else (
            "Ingestion manifest or metadata.ttl could not be read."
        )
        return jsonify({
            "success": False,
            "error": "Ingestion target or manifest rejected: " + message,
        }), 400
    # Emre end

    try:
        workspace = workspace_dir()

        # Ali begin: Key of the target: sensitive values are encrypted with the key of this connection
        with use_keys(connection.get("data_keys")):
            result = ingest_approved_dataset(
                workspace,
                record_id,
                g.current_user["id"],
                metadata,
                connection,
                base_uri=manifest["base_uri"],
                dataset_scope=manifest["dataset_scope"],
                version_uri=manifest["version_uri"],
                expected_source_sha256=manifest["source_sha256"],
                value_review_required=(
                    manifest.get("value_review_required") is True
                ),
                value_decision_record_id=data.get(
                    "value_decision_record_id"
                ),
                value_review_directory=value_review_directory(),
                review_connection_id=connection_id,
            )
        # Ali end: Key of the target

        if result["upload_result"].get("verified") is not True:
            raise AllegroGraphUploadError(
                "Upload verification failed."
            )

        result["validation_report"] = public_validation_report(
            result["validation_report"]
        )

        # Ali begin: Version bookkeeping: the next confirmation gets a new version number
        keep_manifest(ingestion_manifests.mark_uploaded, connection_id, manifest["version_uri"])
        # Ali end: Version bookkeeping

        # Ali begin: Cleanup after push: plaintext workspace files are removed once the upload is verified
        result["removed_files"] = remove_intermediate_files(workspace)
        # Ali end: Cleanup after push

        return jsonify({
            "success": True,
            "message": "Validated RDF upload verified.",
            "output": "Semantic validation and upload completed.",
            "result": result,
        }), 200

    except DT3UploadBlocked as exc:
        return jsonify({
            "success": False,
            "error": "SHACL validation failed. Upload blocked.",
            "validation_report": public_validation_report(
                exc.report
            ),
        }), 422

    except VersionAlreadyExists:
        # Ali begin: Existing version: marked as used, so a new confirmation moves on to the next number
        keep_manifest(ingestion_manifests.mark_uploaded, connection_id, manifest["version_uri"])
        return jsonify({
            "success": False,
            "error": (
                "Dataset version already exists. Check whether this data was uploaded before. "
                "If it must be stored again, confirm the dataset details once more for a new version."
            ),
        }), 409
        # Ali end: Existing version

    except AllegroGraphUploadError as exc:
        return jsonify({
            "success": False,
            "error": str(exc),
        }), 502

    except ValueError:
        return jsonify({
            "success": False,
            "error": (
                "Dataset approval, metadata or RDF "
                "generation checks failed."
            ),
        }), 400

    except Exception:
        return jsonify({
            "success": False,
            "error": "Semantic ingestion could not be completed.",
        }), 500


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
        base_dir = workspace_dir()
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
    """Apply an approved researcher-first mapping."""
    from dt2_mapping_contract import (
        validate_reviewed_mapping,
        validate_source_columns,
        validate_rename,
    )
    from dt2_approval import (
        read_source_snapshot,
        verify_approval_token,
    )

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "success": False,
            "error": "Invalid mapping request.",
        }), 400

    if data.get("researcher_approved") is not True:
        return jsonify({
            "success": False,
            "error": "Researcher approval required.",
        }), 403

    try:
        plan = validate_reviewed_mapping(data)

        snapshot = read_source_snapshot(
            workspace_dir()
        )

        validate_source_columns(plan, snapshot["columns"])

        context = verify_approval_token(
            data.get("approval_token"),
            plan,
            snapshot,
            g.current_user["id"],
            config.SECRET_KEY,
        )

        mapping = {
            source: target
            for source, target in data["mapping"].items()
            if target
        }

        validate_rename(mapping, snapshot["columns"])

        context.update({
            "fixed_mapping": plan["fixed_mapping"],
            "missing_concepts": plan["missing_concepts"],
            "warnings": plan["warnings"],
            "mandatory_mode": plan["mandatory_mode"],
            "require_interviewee": plan["require_interviewee"],
        })

        source_path = snapshot["path"]
        document = snapshot["document"]

        def write_staged_file(staged_path):
            if source_path.suffix.lower() == ".xlsx":
                sheet = document.worksheets[0]

                for index, column in enumerate(
                    snapshot["columns"], start=1
                ):
                    if column in mapping:
                        sheet.cell(row=1, column=index).value = mapping[column]

                document.save(staged_path)

            else:
                mapped_records = [
                    {
                        mapping.get(key, key): value
                        for key, value in record.items()
                    }
                    for record in document
                ]

                with open(staged_path, "w", encoding="utf-8") as file:
                    json.dump(mapped_records, file, indent=2)

        record_id = apply_with_decision_record(
            source_path=source_path,
            write_staged_file=write_staged_file,
            mapping=mapping,
            date_kind=plan["date_kind"],
            researcher_approved=True,
            interview_date_approved=plan["interview_date_approved"],
            approval_context=context,
            expected_source_sha256=snapshot["sha256"],
        )

        return jsonify({
            "success": True,
            "message": "Approved mapping applied.",
            "decision_record_id": record_id,
            "warnings": plan["warnings"],
        })

    except FileNotFoundError as exc:
        return jsonify({
            "success": False,
            "error": str(exc),
        }), 404

    except ValueError as exc:
        return jsonify({
            "success": False,
            "error": str(exc),
        }), 400

    except Exception:
        return jsonify({
            "success": False,
            "error": "Mapping application failed.",
        }), 500


@app.route('/api/data-preview', methods=['GET'])
def get_data_preview():
    """Get preview of uploaded data (first 10 rows with column info)"""
    import pandas as pd
    try:
        base_dir = workspace_dir()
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
        
        base_dir = workspace_dir()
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
    """Suggest mappings only for columns not fixed by the researcher."""
    from dt2_mapping_contract import build_mapping_plan
    # Ali begin: One-to-one suggestion import: round-based AI pairing of unused columns and unused targets
    from dt2_mapping_contract import suggest_optional_mapping
    # Ali end: One-to-one suggestion import
    from dt2_mandatory_mapping import merge_ai_mapping
    from dt2_mapping_contract import validate_source_columns
    from dt2_approval import read_source_snapshot, issue_approval_token

    data = request.get_json(silent=True)

    try:
        plan = build_mapping_plan(data)
        snapshot = read_source_snapshot(
            workspace_dir()
        )
        validate_source_columns(plan, snapshot["columns"])

        approval_token = issue_approval_token(
            plan, snapshot, g.current_user["id"],
            config.SECRET_KEY
        )
    except FileNotFoundError as exc:
        return jsonify({"success": False, "error": str(exc)}), 404
    except ValueError as exc:
        return jsonify({
            "success": False,
            "error": str(exc),
        }), 400

    try:
        remaining = plan["remaining_columns"]
        # Ali begin: AI notes: duplicate and unresolved suggestions are reported to the researcher
        ai_notes = []
        # Ali end: AI notes

        if remaining:
            mapper = SmartMapper()

            if not mapper.is_available():
                return jsonify({
                    "success": False,
                    "error": "Ollama AI service is not available.",
                }), 503

            # Ali begin: One-to-one AI suggestion: invalid, reserved or duplicate answers are asked again instead of failing
            suggestions, ai_notes = suggest_optional_mapping(
                mapper, plan, data.get("model", "llama3")
            )
            # Ali end: One-to-one AI suggestion
        else:
            suggestions = {}

        mapping = merge_ai_mapping(plan, suggestions)

        return jsonify({
            "success": True,
            "mapping": mapping,
            "fixed_mapping": plan["fixed_mapping"],
            "approval_token": approval_token,
            "remaining_columns": remaining,
            "missing_concepts": plan["missing_concepts"],
            # Ali begin: Suggestion warnings: plan warnings followed by the AI notes
            "warnings": plan["warnings"] + ai_notes,
            # Ali end: Suggestion warnings
            "date_kind": plan["date_kind"],
            "transformations_applied": [],
        })

    except ValueError as exc:
        return jsonify({
            "success": False,
            "error": str(exc),
        }), 422

    except Exception:
        return jsonify({
            "success": False,
            "error": "Mapping suggestion failed.",
        }), 500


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
