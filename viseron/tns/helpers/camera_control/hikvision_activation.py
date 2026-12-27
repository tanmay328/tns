"""Key exchange that protects the first password of a new Hikvision camera.

The camera encrypts a random hex string with our RSA key; the password goes back
AES-encrypted with that string. Every value travels as base64 of lowercase hex.
Needs the optional ``cryptography`` package.
"""

from __future__ import annotations

import base64
import logging
import re
from typing import Any

try:
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
except ImportError:
    padding = None  # type: ignore[assignment]

LOGGER = logging.getLogger(__name__)

CIPHER_MODES: tuple[str, ...] = ("ecb", "cbc")
_RSA_BITS = 1024  # Fixed by the camera's protocol.
_BLOCK = 16
_CHALLENGE_RE = re.compile(r"^(?:[0-9a-fA-F]{32}|[0-9a-fA-F]{64})$")


def is_available() -> bool:
    """Return True when the encryption library is installed."""
    return padding is not None


def _encode(raw: bytes) -> str:
    return base64.b64encode(raw.hex().encode()).decode()


class ActivationKey:
    """A throwaway RSA key for one activation."""

    def __init__(self, private_key: Any) -> None:
        self._private_key = private_key
        modulus = private_key.public_key().public_numbers().n
        self.public_key = _encode(modulus.to_bytes(_RSA_BITS // 8, "big"))

    @classmethod
    def create(cls) -> ActivationKey | None:
        """Generate a key, or return None without the encryption library."""
        if not is_available():
            return None
        return cls(
            rsa.generate_private_key(
                public_exponent=65537,
                key_size=_RSA_BITS,  # noqa: S505
            )
        )

    def decrypt_challenge(self, encrypted: str) -> str | None:
        """Return the camera's random hex string, or None when it is not valid."""
        try:
            raw = bytes.fromhex(base64.b64decode(encrypted).decode())
            challenge = self._private_key.decrypt(raw, padding.PKCS1v15()).decode()
        except (ValueError, UnicodeDecodeError) as err:
            LOGGER.debug("Unreadable activation challenge: %s", err)
            return None
        return challenge if _CHALLENGE_RE.match(challenge) else None

    @staticmethod
    def encrypt_password(challenge: str, password: str, cipher_mode: str) -> str:
        """Encrypt the password, prefixed with the start of the challenge."""
        text = challenge[:_BLOCK].encode() + password.encode()
        text = text.ljust(-(-len(text) // _BLOCK) * _BLOCK, b"\0")
        mode = modes.ECB() if cipher_mode == "ecb" else modes.CBC(bytes(_BLOCK))  # noqa: S305
        encryptor = Cipher(algorithms.AES(bytes.fromhex(challenge)), mode).encryptor()
        return _encode(encryptor.update(text) + encryptor.finalize())
