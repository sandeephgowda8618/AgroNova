"""Ed25519 signing keys and JWKS (AGN-DOC-20 §4.2). kid = key file name; the newest key signs, all keys verify."""
import base64
import pathlib
from dataclasses import dataclass
from datetime import UTC, datetime

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


@dataclass(frozen=True)
class SigningKey:
    kid: str
    private: Ed25519PrivateKey

    def jwk(self) -> dict:
        raw = self.private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        return {"kty": "OKP", "crv": "Ed25519", "alg": "EdDSA", "use": "sig", "kid": self.kid,
                "x": base64.urlsafe_b64encode(raw).rstrip(b"=").decode()}


class KeyRing:
    def __init__(self, keys: list[SigningKey]) -> None:
        if not keys:
            raise RuntimeError("no signing keys")
        self.keys = sorted(keys, key=lambda k: k.kid)

    @property
    def active(self) -> SigningKey:
        return self.keys[-1]

    def jwks(self) -> dict:
        return {"keys": [k.jwk() for k in self.keys]}

    @classmethod
    def load(cls, directory: str, generate_if_empty: bool = False) -> "KeyRing":
        d = pathlib.Path(directory)
        files = sorted(d.glob("*.pem")) if d.exists() else []
        if not files and generate_if_empty:
            d.mkdir(parents=True, exist_ok=True)
            path = d / f"{datetime.now(UTC):%Y-%m}.pem"
            path.write_bytes(generate_pem())
            path.chmod(0o600)
            files = [path]
        keys = []
        for f in files:
            key = serialization.load_pem_private_key(f.read_bytes(), password=None)
            if not isinstance(key, Ed25519PrivateKey):
                raise RuntimeError(f"{f.name} is not an Ed25519 key")
            keys.append(SigningKey(f.stem, key))
        return cls(keys)


def generate_pem() -> bytes:
    return Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
