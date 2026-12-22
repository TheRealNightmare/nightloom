"""Encrypting users' AI keys at rest: AES-256-GCM with ``NIGHTLOOM_AI_SECRET``.

Each key gets a fresh 96-bit nonce. The associated data binds the ciphertext
to its user and provider, so a ciphertext copied onto another row (another
user's, say) fails to decrypt. The API only encrypts; decrypting happens in
the worker, right before a request to the provider.
"""

import os
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_BYTES = 12


class KeyDecryptionError(Exception):
    """The stored key cannot be decrypted (another secret, or a tampered row)."""


def _associated(user_id: uuid.UUID, provider_id: uuid.UUID) -> bytes:
    return f"nightloom-ai-key:v1:{user_id}:{provider_id}".encode()


def encrypt_key(
    secret: bytes, user_id: uuid.UUID, provider_id: uuid.UUID, key: str
) -> tuple[bytes, bytes]:
    """(nonce, ciphertext) of an API key."""
    nonce = os.urandom(NONCE_BYTES)
    return nonce, AESGCM(secret).encrypt(nonce, key.encode(), _associated(user_id, provider_id))


def decrypt_key(
    secret: bytes, user_id: uuid.UUID, provider_id: uuid.UUID, nonce: bytes, ciphertext: bytes
) -> str:
    try:
        plain = AESGCM(secret).decrypt(nonce, ciphertext, _associated(user_id, provider_id))
    except (InvalidTag, ValueError) as error:
        raise KeyDecryptionError("The stored API key cannot be decrypted.") from error
    return plain.decode()


def _misp_associated(server_id: uuid.UUID) -> bytes:
    return f"nightloom-misp-key:v1:{server_id}".encode()


def encrypt_misp_key(secret: bytes, server_id: uuid.UUID, key: str) -> tuple[bytes, bytes]:
    """(nonce, ciphertext) of a MISP server's API key, bound to that server."""
    nonce = os.urandom(NONCE_BYTES)
    return nonce, AESGCM(secret).encrypt(nonce, key.encode(), _misp_associated(server_id))


def decrypt_misp_key(secret: bytes, server_id: uuid.UUID, nonce: bytes, ciphertext: bytes) -> str:
    try:
        plain = AESGCM(secret).decrypt(nonce, ciphertext, _misp_associated(server_id))
    except (InvalidTag, ValueError) as error:
        raise KeyDecryptionError("The stored API key cannot be decrypted.") from error
    return plain.decode()


def key_hint(key: str) -> str:
    """What is shown instead of a key: its first 3 and last 4 characters (``sk-…a91f``)."""
    key = key.strip()
    if len(key) < 12:
        return "…" + key[-2:]
    return f"{key[:3]}…{key[-4:]}"


__all__ = [
    "NONCE_BYTES",
    "KeyDecryptionError",
    "decrypt_key",
    "decrypt_misp_key",
    "encrypt_key",
    "encrypt_misp_key",
    "key_hint",
]
