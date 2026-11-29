"""Credential encryption (Fernet). Key = CREDENTIAL_KEY env, else derived from SECRET_KEY."""
import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


def _fernet():
    key = settings.CREDENTIAL_KEY
    if not key:
        key = base64.urlsafe_b64encode(hashlib.sha256(("omnireply-cred|" + settings.SECRET_KEY).encode()).digest())
    return Fernet(key)


def encrypt(value: str) -> str:
    return _fernet().encrypt((value or "").encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt((token or "").encode()).decode()
    except InvalidToken:
        return ""


def mask(value: str) -> str:
    if not value:
        return ""
    return "•" * 6 + value[-3:] if len(value) > 6 else "•" * len(value)
