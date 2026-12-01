"""Symmetric Fernet encryption helpers for sensitive questionnaire payloads."""
import base64
import hashlib
import json

from cryptography.fernet import Fernet
from django.conf import settings


def _get_fernet_key() -> bytes:
    configured = (getattr(settings, "QUESTIONNAIRE_ENCRYPTION_KEY", "") or "").strip()
    if configured:
        return configured.encode("ascii")
    # Deterministic dev/test fallback derived from SECRET_KEY when env key is unset
    digest = hashlib.sha256(settings.SECRET_KEY.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def encrypt_questionnaire(answers: dict[str, int]) -> str:
    """Encrypt questionnaire dimension dictionary into a Fernet ciphertext token."""
    fernet = Fernet(_get_fernet_key())
    serialized = json.dumps(answers, sort_keys=True).encode("utf-8")
    return fernet.encrypt(serialized).decode("ascii")


def decrypt_questionnaire(token: str) -> dict[str, int]:
    """Decrypt a Fernet ciphertext token back into questionnaire dimension values."""
    fernet = Fernet(_get_fernet_key())
    raw = fernet.decrypt(token.encode("ascii"))
    data = json.loads(raw.decode("utf-8"))
    return {str(k): int(v) for k, v in data.items()}
