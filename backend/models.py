"""
Data Models for Connection Manager
Common Data Model (CDM) definitions
"""

import hashlib
import hmac
import json
import os
import secrets
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional
from cryptography.fernet import Fernet
from secret_store import encrypt_secret, decrypt_secret
from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)

# Password hashes (findings H4 and D-S2). New hashes use Werkzeug's PBKDF2-SHA256 with a
# per-user salt ("pbkdf2:sha256:600000$..."). Two older formats are still accepted at login
# and rewritten on the next successful login: bare SHA-256, and the "pbkdf2_sha256$..." format
# written by the September hardening on main.
LEGACY_PBKDF2_PREFIX = 'pbkdf2_sha256$'

class User:
    """Represents a user account"""
    
    def __init__(self, username: str, password_hash: str = None, user_id: str = None, 
                 is_admin: bool = False, email: str = None, full_name: str = None):
        self.id = user_id or str(uuid.uuid4())
        self.username = username
        self.password_hash = password_hash
        self.is_admin = is_admin
        self.email = email
        self.full_name = full_name
        self.created_at = datetime.utcnow().isoformat()
        self.last_login = None
    
    def to_dict(self) -> Dict:
        """Convert user to dictionary"""
        return {
            'id': self.id,
            'username': self.username,
            'password_hash': self.password_hash,
            'is_admin': self.is_admin,
            'email': self.email,
            'full_name': self.full_name,
            'created_at': self.created_at,
            'last_login': self.last_login
        }
    
    @staticmethod
    def from_dict(data: Dict) -> 'User':
        """Create user from dictionary"""
        user = User(
            user_id=data['id'],
            username=data['username'],
            password_hash=data['password_hash'],
            is_admin=data.get('is_admin', False),
            email=data.get('email'),
            full_name=data.get('full_name')
        )
        user.last_login = data.get('last_login')
        return user
    
    @staticmethod
    def hash_password(password: str) -> str:
        """Hash a password with PBKDF2-SHA256 and a random salt (Werkzeug)."""
        return generate_password_hash(password, method='pbkdf2:sha256:600000')

    @staticmethod
    def is_legacy_hash(password_hash: str) -> bool:
        """True for hashes in an older format that should be rewritten at the next login."""
        return bool(password_hash) and not password_hash.startswith(('pbkdf2:', 'scrypt:'))

    def verify_password(self, password: str) -> bool:
        """Verify a password against any of the three hash formats, in constant time."""
        stored = self.password_hash or ''
        if stored.startswith(('pbkdf2:', 'scrypt:')):
            return check_password_hash(stored, password)
        if stored.startswith(LEGACY_PBKDF2_PREFIX):
            try:
                _, iterations, salt_hex, key_hex = stored.split('$')
                derived = hashlib.pbkdf2_hmac('sha256', password.encode(),
                                              bytes.fromhex(salt_hex), int(iterations))
            except (ValueError, TypeError):
                return False
            return hmac.compare_digest(derived.hex(), key_hex)
        return hmac.compare_digest(stored, hashlib.sha256(password.encode()).hexdigest())


class Connection:
    """Represents an AllegroGraph connection with optional FAIR Data Point metadata"""
    
    def __init__(self, name: str, connection_type: str = 'allegrograph',
                 host: str = '', port: int = 10035, repository: str = '',
                 username: str = '', password: str = '',
                 description: str = '', connection_id: str = None, is_active: bool = False,
                 user_id: str = None,
                 # FAIR Data Point metadata fields
                 catalog_id: str = None, catalog_title: str = None,
                 catalog_publisher: str = None, catalog_contact: str = None,
                 catalog_license: str = None, catalog_themes: List[str] = None,
                 dataset_count: int = 0):
        self.id = connection_id or str(uuid.uuid4())
        self.name = name
        self.type = connection_type  # 'allegrograph'
        self.host = host
        self.port = port
        self.repository = repository
        self.username = username
        self.password = password
        self.description = description
        self.is_active = is_active
        self.user_id = user_id  # Owner of this connection
        # FAIR Data Point metadata
        self.catalog_id = catalog_id  # URL of the catalog in FDP
        self.catalog_title = catalog_title  # Human-readable catalog name
        self.catalog_publisher = catalog_publisher  # Data owner/publisher
        self.catalog_contact = catalog_contact  # Contact email for access
        self.catalog_license = catalog_license  # License URL
        self.catalog_themes = catalog_themes or []  # Theme URLs
        self.dataset_count = dataset_count  # Number of datasets in catalog
        self.created_at = datetime.utcnow().isoformat()
        self.updated_at = datetime.utcnow().isoformat()
    
    def to_dict(self) -> Dict:
        """Convert connection to dictionary"""
        return {
            'id': self.id,
            'name': self.name,
            'type': self.type,
            'host': self.host,
            'port': self.port,
            'repository': self.repository,
            'username': self.username,
            'password': self.password,
            'description': self.description,
            'is_active': self.is_active,
            'user_id': self.user_id,
            'catalog_id': self.catalog_id,
            'catalog_title': self.catalog_title,
            'catalog_publisher': self.catalog_publisher,
            'catalog_contact': self.catalog_contact,
            'catalog_license': self.catalog_license,
            'catalog_themes': self.catalog_themes,
            'dataset_count': self.dataset_count,
            'created_at': self.created_at,
            'updated_at': self.updated_at
        }
    
    @staticmethod
    def from_dict(data: Dict) -> 'Connection':
        """Create connection from dictionary"""
        return Connection(
            connection_id=data.get('id'),
            name=data['name'],
            connection_type=data.get('type', 'allegrograph'),
            host=data.get('host', ''),
            port=data.get('port', 10035),
            repository=data.get('repository', ''),
            username=data.get('username', ''),
            password=data.get('password', ''),
            description=data.get('description', ''),
            is_active=data.get('is_active', False),
            user_id=data.get('user_id'),
            catalog_id=data.get('catalog_id'),
            catalog_title=data.get('catalog_title'),
            catalog_publisher=data.get('catalog_publisher'),
            catalog_contact=data.get('catalog_contact'),
            catalog_license=data.get('catalog_license'),
            catalog_themes=data.get('catalog_themes', []),
            dataset_count=data.get('dataset_count', 0)
        )


class UserManager:
    """Manages user accounts and authentication"""
    
    def __init__(self, storage_path: Path):
        self.storage_path = storage_path
        self._ensure_storage()
    
    def _ensure_storage(self):
        """Create the user store on first start.

        There is no default admin/admin account any more (finding C2). If
        INITIAL_ADMIN_USERNAME and INITIAL_ADMIN_PASSWORD (at least 12 characters) are
        set, that administrator is created; otherwise the store starts empty and the
        first account that registers becomes the administrator (see create_user).
        """
        if not self.storage_path.exists():
            username = os.getenv('INITIAL_ADMIN_USERNAME')
            password = os.getenv('INITIAL_ADMIN_PASSWORD')
            users = []
            if username and password and len(password) >= 12:
                users = [User(username, User.hash_password(password), is_admin=True).to_dict()]
            self.storage_path.write_text(json.dumps(users, indent=2))
            os.chmod(self.storage_path, 0o600)

    def has_users(self) -> bool:
        """True once at least one account exists."""
        return bool(self._load_users())
    
    def _load_users(self) -> List[Dict]:
        """Load users from storage"""
        try:
            return json.loads(self.storage_path.read_text())
        except Exception as e:
            print(f"Error loading users: {e}")
            return []
    
    def _save_users(self, users: List[Dict]):
        """Save users to storage"""
        self.storage_path.write_text(json.dumps(users, indent=2))
        os.chmod(self.storage_path, 0o600)

    def authenticate(self, username: str, password: str) -> Optional[Dict]:
        """Authenticate user and return user dict if valid"""
        users = self._load_users()
        for user_data in users:
            user = User.from_dict(user_data)
            if user.username == username and user.verify_password(password):
                # Rewrite older hash formats on login (finding H4).
                if User.is_legacy_hash(user.password_hash):
                    user_data['password_hash'] = User.hash_password(password)
                # Update last login
                user_data['last_login'] = datetime.utcnow().isoformat()
                self._save_users(users)
                # The hash stays in the returned dict: app.login() needs it for the token
                # fingerprint and removes it before anything is sent to the client.
                return dict(user_data)
        return None
    
    def get_user(self, user_id: str) -> Optional[Dict]:
        """Get user by ID"""
        users = self._load_users()
        for user in users:
            if user['id'] == user_id:
                return user
        return None
    
    def get_all_users(self) -> List[Dict]:
        """Get all users (admin only)"""
        users = self._load_users()
        # Return without password hashes
        return [{k: v for k, v in user.items() if k != 'password_hash'} for user in users]
    
    def create_user(self, username: str, password: str, is_admin: bool = False,
                   email: str = None, full_name: str = None) -> Dict:
        """Create new user.

        The very first account created on a fresh installation becomes the
        administrator; this replaces the old built-in admin/admin account (C2).
        """
        users = self._load_users()

        # Check if username exists
        for user in users:
            if user['username'] == username:
                raise ValueError(f"Username '{username}' already exists")

        new_user = User(username, User.hash_password(password),
                       is_admin=is_admin or not users, email=email, full_name=full_name)
        users.append(new_user.to_dict())
        self._save_users(users)
        created = new_user.to_dict()
        created['password_hash'] = None
        return created
    
    def update_user(self, user_id: str, updates: Dict) -> Optional[Dict]:
        """Update user details (admin only)"""
        users = self._load_users()
        for i, user in enumerate(users):
            if user['id'] == user_id:
                # Prevent removal of the final administrator.
                if user.get('is_admin') and updates.get('is_admin') is False:
                    if sum(bool(u.get('is_admin')) for u in users) <= 1:
                        raise ValueError('Cannot demote the last admin')
                # Update allowed fields
                if 'email' in updates:
                    user['email'] = updates['email']
                if 'full_name' in updates:
                    user['full_name'] = updates['full_name']
                if 'is_admin' in updates:
                    user['is_admin'] = updates['is_admin']
                # Ali begin: Repository administrator: uploads data, but only through the user's own connections
                if 'is_repository_admin' in updates:
                    user['is_repository_admin'] = updates['is_repository_admin'] is True
                # Ali end: Repository administrator
                if 'can_view_sensitive' in updates:
                    # May see decrypted names and restricted values (D-S9).
                    user['can_view_sensitive'] = bool(updates['can_view_sensitive'])
                if 'password' in updates:
                    user['password_hash'] = User.hash_password(updates['password'])
                
                users[i] = user
                self._save_users(users)
                return {k: v for k, v in user.items() if k != 'password_hash'}
        return None
    
    def delete_user(self, user_id: str) -> bool:
        """Delete user (admin only, cannot delete last admin)"""
        users = self._load_users()
        
        # Count admins
        admin_count = sum(1 for u in users if u.get('is_admin', False))
        user_to_delete = next((u for u in users if u['id'] == user_id), None)
        
        if user_to_delete and user_to_delete.get('is_admin', False) and admin_count <= 1:
            raise ValueError("Cannot delete the last admin user")
        
        initial_count = len(users)
        users = [u for u in users if u['id'] != user_id]
        
        if len(users) < initial_count:
            self._save_users(users)
            return True
        return False


class ConnectionManager:
    """Manages connection persistence and operations"""
    
    def __init__(self, storage_path: Path):
        self.storage_path = storage_path
        self._ensure_storage()
        self._encrypt_legacy_passwords()
    
    def _encrypt_legacy_passwords(self):
        """Re-save once so that plaintext passwords from older versions get encrypted (D-S3)"""
        try:
            raw = json.loads(self.storage_path.read_text())
        except Exception:
            return
        if any(conn.get('password') and not str(conn['password']).startswith('enc:v1:') for conn in raw):
            self._save_connections(self._load_connections())
    
    def _ensure_storage(self):
        """Create storage file if it doesn't exist"""
        if not self.storage_path.exists():
            self.storage_path.write_text('[]')
    
    def _load_connections(self) -> List[Dict]:
        """Load connections from storage; passwords are decrypted in memory only (D-S3)"""
        try:
            connections = json.loads(self.storage_path.read_text())
        except Exception as e:
            print(f"Error loading connections: {e}")
            return []
        for conn in connections:
            conn['password'] = decrypt_secret(conn.get('password', ''))
            # Ali begin: Data keys in memory: newest first, split from one encrypted text
            conn['data_keys'] = (decrypt_secret(conn.get('data_keys', '')) or '').split()
            # Ali end: Data keys in memory
        return connections
    
    def _save_connections(self, connections: List[Dict]):
        """Save connections to storage; passwords are written encrypted (D-S3)"""
        # Ali begin: Data keys on disk: encrypted like the passwords
        stored = [{**conn, 'password': encrypt_secret(conn.get('password', '')),
                   'data_keys': encrypt_secret(' '.join(conn.get('data_keys') or []))}
                  for conn in connections]
        # Ali end: Data keys on disk
        self.storage_path.write_text(json.dumps(stored, indent=2))
    
    def get_all_connections(self, user_id: str = None) -> List[Dict]:
        """Get all connections, optionally filtered by user_id"""
        connections = self._load_connections()
        if user_id:
            return [conn for conn in connections if conn.get('user_id') == user_id]
        return connections
    
    def get_connection(self, connection_id: str) -> Optional[Dict]:
        """Get connection by ID"""
        connections = self._load_connections()
        for conn in connections:
            if conn['id'] == connection_id:
                return conn
        return None
    
    def add_connection(self, connection: Connection) -> Dict:
        """Add new connection"""
        connections = self._load_connections()
        
        # If this is the first connection, make it active
        if len(connections) == 0:
            connection.is_active = True
        
        connections.append(connection.to_dict())
        self._save_connections(connections)
        return connection.to_dict()
    
    def update_connection(self, connection_id: str, data: Dict) -> Optional[Dict]:
        """Update existing connection"""
        connections = self._load_connections()
        
        for i, conn in enumerate(connections):
            if conn['id'] == connection_id:
                # Immutable ownership and identity; allow only explicitly editable fields.
                allowed = {'name', 'description', 'host', 'port', 'repository',
                           'username', 'password', 'fair_url', 'catalog_id',
                           'catalog_title', 'catalog_publisher', 'catalog_contact',
                           'catalog_license', 'catalog_themes', 'dataset_count'}
                # Passwords are never sent back to the client (D-S3), so an edit form
                # submits an empty password; keep the stored one in that case.
                conn.update({k: v for k, v in data.items()
                             if k in allowed and not (k == 'password' and not v)})
                conn['updated_at'] = datetime.utcnow().isoformat()
                connections[i] = conn
                self._save_connections(connections)
                return conn
        
        return None
    
    # Ali begin: Data keys: one key per connection, earlier keys are kept for reading
    def set_data_key(self, connection_id: str, key: str = None) -> Optional[str]:
        """Put an entered key first; without a key, return the current one or make the first one"""
        connections = self._load_connections()
        for conn in connections:
            if conn['id'] == connection_id:
                keys = conn['data_keys']
                if key is None and keys:
                    return keys[0]
                ### Whoever entered a key has it already, so only a new key is still to be shown
                conn['data_key_shown'] = key is not None
                key = key or Fernet.generate_key().decode()
                conn['data_keys'] = [key] + [k for k in keys if k != key]
                self._save_connections(connections)
                return key
        return None

    def show_data_key_once(self, connection_id: str) -> Optional[str]:
        """Return the data key the first time; None after that"""
        key = self.set_data_key(connection_id)
        connections = self._load_connections()
        for conn in connections:
            if conn['id'] == connection_id and not conn.get('data_key_shown'):
                conn['data_key_shown'] = True
                self._save_connections(connections)
                return key
        return None
    # Ali end: Data keys

    def delete_connection(self, connection_id: str) -> bool:
        """Delete connection"""
        connections = self._load_connections()
        initial_count = len(connections)
        
        connections = [conn for conn in connections if conn['id'] != connection_id]
        
        if len(connections) < initial_count:
            self._save_connections(connections)
            return True
        
        return False
    
    # Ali begin: Active connection per user: one user's choice leaves the choice of the others alone
    def set_active_connection(self, connection_id: str, user_id: str) -> bool:
        """Set a connection as active for one user"""
        connections = self._load_connections()
        if not any(conn['id'] == connection_id for conn in connections):
            return False
        for conn in connections:
            users = [u for u in conn.get('active_for') or [] if u != user_id]
            conn['active_for'] = users + [user_id] if conn['id'] == connection_id else users
        self._save_connections(connections)
        return True

    def get_active_connection(self, user: Dict) -> Optional[Dict]:
        """Get the active connection of a user; researchers only have their own"""
        connections = self.get_all_connections(None if user.get('is_admin') else user['id'])
        chosen = [conn for conn in connections if user['id'] in (conn.get('active_for') or [])]
        ### Connections from before this change carry one flag for everybody
        older = [conn for conn in connections if conn.get('is_active')]
        return next(iter(chosen + older), None)
    # Ali end: Active connection per user


# Common Data Model (CDM) Schema Definitions
# This defines the structure of human trafficking data based on hds_cdm.ttl

CDM_SCHEMA = {
    'Victim': {
        'description': 'Person harmed in an incident',
        'fields': [
            {
                'name': 'id',
                'type': 'string',
                'required': True,
                'sensitive': False,
                'gdpr_category': None,
                'description': 'Unique identifier for the victim'
            },
            {
                'name': 'age',
                'type': 'integer',
                'required': False,
                'sensitive': True,
                'gdpr_category': 'personal',
                'description': 'Age of the victim'
            },
            {
                'name': 'gender',
                'type': 'string',
                'required': False,
                'sensitive': True,
                'gdpr_category': 'personal',
                'description': 'Gender of the victim'
            },
            {
                'name': 'nationality',
                'type': 'string',
                'required': False,
                'sensitive': True,
                'gdpr_category': 'special_category',
                'description': 'Nationality of the victim'
            },
            {
                'name': 'maritalStatus',
                'type': 'string',
                'required': False,
                'sensitive': True,
                'gdpr_category': 'personal',
                'description': 'Marital status of the victim'
            },
            {
                'name': 'displacementStatus',
                'type': 'string',
                'required': False,
                'sensitive': True,
                'gdpr_category': 'personal',
                'description': 'Displacement status (Refugee/IDP)'
            }
        ]
    },
    'Incident': {
        'description': 'A security or humanitarian incident',
        'fields': [
            {
                'name': 'id',
                'type': 'string',
                'required': True,
                'sensitive': False,
                'gdpr_category': None,
                'description': 'Unique identifier for the incident'
            },
            {
                'name': 'date',
                'type': 'string',
                'required': False,
                'sensitive': False,
                'gdpr_category': None,
                'description': 'Date of the incident'
            },
            {
                'name': 'type',
                'type': 'string',
                'required': False,
                'sensitive': False,
                'gdpr_category': None,
                'description': 'Type of incident'
            },
            {
                'name': 'description',
                'type': 'string',
                'required': False,
                'sensitive': True,
                'gdpr_category': 'special_category',
                'description': 'Description of the incident'
            }
        ]
    },
    'Trafficker': {
        'description': 'A person engaged in illegal trade of people or goods',
        'fields': [
            {
                'name': 'id',
                'type': 'string',
                'required': True,
                'sensitive': False,
                'gdpr_category': None,
                'description': 'Unique identifier for the trafficker'
            },
            {
                'name': 'name',
                'type': 'string',
                'required': False,
                'sensitive': False,
                'gdpr_category': None,
                'description': 'Name of the trafficker'
            },
            {
                'name': 'nationality',
                'type': 'string',
                'required': False,
                'sensitive': False,
                'gdpr_category': None,
                'description': 'Nationality of the trafficker'
            }
        ]
    },
    'Location': {
        'description': 'A geospatial location',
        'fields': [
            {
                'name': 'id',
                'type': 'string',
                'required': True,
                'sensitive': False,
                'gdpr_category': None,
                'description': 'Unique identifier for the location'
            },
            {
                'name': 'description',
                'type': 'string',
                'required': False,
                'sensitive': False,
                'gdpr_category': None,
                'description': 'Description or name of the location'
            }
        ]
    }
}


def get_cdm_schema():
    """Return the active Common Data Model schema."""
    import os
    if os.getenv("DT2_USE_DRAFT_SCHEMA") == "1":
        from dt2_schema_draft import DRAFT_CDM_SCHEMA
        return DRAFT_CDM_SCHEMA
    return CDM_SCHEMA


def validate_data_against_cdm(entity_type: str, data: Dict) -> tuple[bool, List[str]]:
    """
    Validate data against CDM schema
    Returns (is_valid, list_of_errors)
    """
    if entity_type not in CDM_SCHEMA:
        return False, [f"Unknown entity type: {entity_type}"]
    
    errors = []
    schema = CDM_SCHEMA[entity_type]
    
    # Check required fields
    for field in schema['fields']:
        if field['required'] and field['name'] not in data:
            errors.append(f"Missing required field: {field['name']}")
    
    # Check data types
    for key, value in data.items():
        field_schema = next((f for f in schema['fields'] if f['name'] == key), None)
        if field_schema:
            expected_type = field_schema['type']
            if expected_type == 'integer' and not isinstance(value, int):
                errors.append(f"Field {key} should be integer, got {type(value).__name__}")
            elif expected_type == 'string' and not isinstance(value, str):
                errors.append(f"Field {key} should be string, got {type(value).__name__}")
            elif expected_type == 'boolean' and not isinstance(value, bool):
                errors.append(f"Field {key} should be boolean, got {type(value).__name__}")
    
    return len(errors) == 0, errors
