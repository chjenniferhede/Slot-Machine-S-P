from functools import lru_cache
from hashlib import scrypt, sha256
from hmac import compare_digest
import re
import secrets

from evote.errors import RejectedAction, ServiceUnavailable
from evote.models import SessionToken

MAX_USERNAME_LENGTH = 64
MAX_PASSWORD_BYTES = 1024
MIN_PASSWORD_LENGTH = 10
USERNAME = re.compile(r"[A-Za-z0-9_.-]{1,64}", re.ASCII)
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}", re.ASCII)
PASSWORD_HASH = re.compile(r"scrypt-v1\$([0-9a-f]{32})\$([0-9a-f]{64})")


def normalize_username(raw: str) -> str:
    if USERNAME.fullmatch(raw) is None:
        raise RejectedAction("Invalid username.", "invalid_username")
    return raw


def _valid_password_input(password: str) -> bool:
    if not password or len(password) > MAX_PASSWORD_BYTES:
        return False
    try:
        return len(password.encode("utf-8")) <= MAX_PASSWORD_BYTES
    except UnicodeEncodeError:
        return False


def _derive_key(password: str, salt: bytes) -> bytes:
    # Fixed costs keep stored hashes from controlling memory or CPU use.
    return scrypt(password.encode("utf-8"), salt=salt, n=2**17, r=8, p=1,
                  maxmem=192 * 1024 * 1024, dklen=32)


def hash_password(password: str) -> str:
    if not _valid_password_input(password) or len(password) < MIN_PASSWORD_LENGTH:
        raise RejectedAction(f"Use at least {MIN_PASSWORD_LENGTH} characters and at most {MAX_PASSWORD_BYTES} UTF-8 bytes.", "invalid_password")

    # Give each password hash its own random salt.
    salt = secrets.token_bytes(16)
    key = _derive_key(password, salt)
    return f"scrypt-v1${salt.hex()}${key.hex()}"


def verify_password(password: str, encoded_hash: str) -> bool:
    if not _valid_password_input(password):
        return False

    # Check the stored format before decoding it.
    match = PASSWORD_HASH.fullmatch(encoded_hash)
    if match is None:
        raise ServiceUnavailable("Stored credential could not be verified.")

    salt = bytes.fromhex(match[1])
    expected_key = bytes.fromhex(match[2])
    return compare_digest(_derive_key(password, salt), expected_key)


@lru_cache(maxsize=1)
def dummy_password_hash() -> str:
    # Unknown and disabled accounts still run password verification.
    return hash_password(secrets.token_urlsafe(32))


def new_session_token() -> SessionToken:
    return SessionToken(secrets.token_urlsafe(32))


def digest_session_token(token: SessionToken) -> bytes:
    if TOKEN.fullmatch(token) is None:
        raise RejectedAction("Access denied.", "access_denied")
    # Session tokens already have 256 bits of randomness.
    return sha256(token.encode("ascii")).digest()
