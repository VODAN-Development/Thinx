"""Protection of sensitive research data in the graph (D-S9, R12 of the on-top mapping).

Three tools for the ETL and the backend:

1. Field encryption. Sensitive literals (trafficker name and alias, location of the
   interview, and their raw twins) are stored as "enc:v1:<Fernet token>", the same
   format as the stored connection passwords (D-S3) but with a separate key
   (DATA_ENCRYPTION_KEY). SHACL can check that these properties hold ciphertext with
   sh:pattern "^enc:v1:".

2. Stable, non-revealing identifiers. IRIs such as :actor/{alias} would show the alias
   in plain text even when foaf:name and thinx:alias are encrypted. stable_id() builds
   the IRI part from a keyed hash (HMAC-SHA256 with ID_HMAC_KEY): the same alias always
   gives the same ID inside a deployment, so actors and places are still merged, but the
   name cannot be read from the IRI and cannot be guessed without the key.

3. Result protection. protect_results() runs over SPARQL results before they leave the
   backend. Encrypted values are decrypted only with a data key that the user enters, and
   only for users who may see sensitive data (admins, repository admins and users with
   can_view_sensitive). No role reads them without the key: they then get "<encrypted>".
   For everyone else they, and values from restricted value lists such as coercion types,
   become "<restricted>".

Limitation: /api/query accepts free SPARQL, so filtering results is a safeguard, not a
full access-control layer. A user could still test for a restricted concept inside a
FILTER. Full separation needs a separate AllegroGraph repository or account for the
restricted data. Encrypted values stay safe either way, because the key never leaves
the backend.
"""
import hashlib
import hmac
import os
import re
import unicodedata
from contextlib import contextmanager
from contextvars import ContextVar

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

PREFIX = 'enc:v1:'
RESTRICTED = '<restricted>'
UNREADABLE = '<unreadable>'
ENCRYPTED = '<encrypted>'

# Fernet tokens are URL-safe base64 and always start with "gAAAA".
_ENCRYPTED_RE = re.compile(r'enc:v1:[A-Za-z0-9_\-]+=*')

# IRI fragments of value lists that hold special-category data (R12: coercion types).
RESTRICTED_IRI_MARKERS = tuple(
    m.strip() for m in os.getenv('RESTRICTED_IRI_MARKERS', '/coercion/').split(',') if m.strip()
)

_fernet = None


def _secret(name: str, min_length: int = 0) -> str:
    value = os.getenv(name, '').strip()
    if not value or value.lower().startswith(('change-this', 'dev-key-change')):
        raise RuntimeError(f'{name} is not set. See .env.example for how to generate it.')
    if len(value) < min_length:
        raise RuntimeError(f'{name} must be at least {min_length} characters long.')
    return value


# Ali begin: Key per connection: each repository has its own data key, the key of .env stays a fallback
_connection_keys = ContextVar('connection_keys', default=())


def checked_key(key) -> str:
    """Return a data key without surrounding spaces, or raise ValueError."""
    key = key.strip() if isinstance(key, str) else ''
    try:
        Fernet(key.encode())
    except ValueError:
        raise ValueError('This is not a valid data key.') from None
    return key


def entered_keys(text) -> list:
    """Split and check the key or keys a user typed to read encrypted values."""
    if text is not None and not isinstance(text, str):
        raise ValueError('This is not a valid data key.')
    return [checked_key(part) for part in (text or '').split()]


@contextmanager
def use_keys(keys):
    """Encrypt with the first key and decrypt with any of them inside the with block."""
    token = _connection_keys.set(tuple(keys or ()))
    try:
        yield
    finally:
        _connection_keys.reset(token)


def _cipher():
    keys = _connection_keys.get()
    if not keys:
        return _default_cipher()
    ciphers = [Fernet(key.encode()) for key in keys]
    try:
        ciphers.append(_default_cipher())
    except RuntimeError:
        pass
    return MultiFernet(ciphers)
# Ali end: Key per connection


def _default_cipher() -> Fernet:
    global _fernet
    if _fernet is None:
        try:
            _fernet = Fernet(_secret('DATA_ENCRYPTION_KEY').encode())
        except ValueError as e:
            raise RuntimeError('DATA_ENCRYPTION_KEY is not a valid Fernet key.') from e
    return _fernet


# ---------------------------------------------------------------------------
# 1. Field encryption
# ---------------------------------------------------------------------------

def is_encrypted(value) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


def encrypt_value(value):
    """Encrypt one literal. None and empty strings are left alone (no triple is made)."""
    if value is None or value == '' or is_encrypted(value):
        return value
    return PREFIX + _cipher().encrypt(str(value).encode('utf-8')).decode('ascii')


def decrypt_value(value):
    """Decrypt one literal; values without the prefix are returned unchanged."""
    if not is_encrypted(value):
        return value
    try:
        return _cipher().decrypt(value[len(PREFIX):].encode('ascii')).decode('utf-8')
    except InvalidToken:
        return UNREADABLE


# ---------------------------------------------------------------------------
# 2. Stable, non-revealing identifiers
# ---------------------------------------------------------------------------

def normalise(value: str) -> str:
    """Same rule as merging inside a dataset: case, accents and spacing do not matter."""
    text = unicodedata.normalize('NFKC', str(value)).casefold()
    return ' '.join(text.split())


# Ali begin: Identifier key: installations that share a data key give an actor or place the same ID
def _id_key() -> bytes:
    keys = _connection_keys.get()
    if not keys:
        return _secret('ID_HMAC_KEY', min_length=32).encode()
    return hmac.new(keys[0].encode(), b'thinx stable id', hashlib.sha256).digest()
# Ali end: Identifier key


def stable_id(kind: str, value: str, length: int = 32) -> str:
    """Return e.g. 'actor-3f9c...' for use in an IRI such as :actor/{id}.

    kind keeps the ID spaces apart, so the same text as an actor and as a place gives
    different IDs. The result depends on the data key of the connection, or without one
    on ID_HMAC_KEY: with another key the same actor gets a new IRI after a re-upload.
    """
    if value is None or not str(value).strip():
        raise ValueError('stable_id needs a non-empty value')
    key = _id_key()
    message = f'{kind}\x1f{normalise(value)}'.encode('utf-8')
    digest = hmac.new(key, message, hashlib.sha256).hexdigest()
    return f'{kind}-{digest[:length]}'


# ---------------------------------------------------------------------------
# 3. Result protection
# ---------------------------------------------------------------------------

def can_view_sensitive(user) -> bool:
    # Ali begin: Repository administrators: they hold the data key of their own connections
    return bool(user) and bool(user.get('is_admin') or user.get('is_repository_admin')
                               or user.get('can_view_sensitive'))
    # Ali end: Repository administrators


def _protect_value(value, allowed: bool, reader=None):
    if not isinstance(value, str):
        return value
    if PREFIX in value:
        if not allowed:
            return RESTRICTED
        # Ali begin: Key needed: the entered key decrypts, the keys stored on the server never do
        if reader is None:
            return ENCRYPTED
        # Query results arrive as N-Triples text, e.g. '"enc:v1:..."' or with a datatype.
        match = _ENCRYPTED_RE.search(value)
        try:
            return reader.decrypt(match.group(0)[len(PREFIX):].encode('ascii')).decode('utf-8')
        except (AttributeError, InvalidToken):
            return UNREADABLE
        # Ali end: Key needed
    hds_coercion_marker = (
        "https://vodan-development.github.io/"
        "HDS-Centralized-Common-Data-Model/hds-cdm.ttl#coercion"
    )

    if not allowed and (
        hds_coercion_marker in value
        or any(marker in value for marker in RESTRICTED_IRI_MARKERS)
    ):
        return RESTRICTED
    return value


def protect_results(results, user, keys=()):
    """Apply the user's rights and the keys they entered to SPARQL result rows (dicts)."""
    allowed = can_view_sensitive(user)
    reader = MultiFernet([Fernet(key.encode()) for key in keys]) if keys else None
    return [{name: _protect_value(value, allowed, reader) for name, value in row.items()}
            for row in results or []]
