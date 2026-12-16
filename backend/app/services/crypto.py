from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings
from app.core.errors import AppError


def _fernet() -> Fernet:
    key = get_settings().payout_encryption_key
    if not key:
        raise AppError(503, "encryption_not_configured", "Secure storage is not configured.")
    return Fernet(key.encode())


def encrypt(plaintext: str) -> str:
    """Authenticated encryption (AES-128-CBC + HMAC-SHA256 via Fernet)."""
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        # Wrong key or tampered data. Never fall back to treating it as plaintext.
        raise AppError(500, "decryption_failed", "Stored data could not be read securely.")
