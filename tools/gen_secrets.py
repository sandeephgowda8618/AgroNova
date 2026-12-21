"""Create development secrets (never committed): one Ed25519 service key per service plus all public keys.

Usage: python tools/gen_secrets.py   -> secrets/<service>/service.pem, secrets/public/<service>.pub
identity-service signing keys for user tokens are created by the service itself in secrets/identity/.
"""
import json
import pathlib

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = pathlib.Path(__file__).resolve().parents[1]
SECRETS = ROOT / "secrets"


def main() -> None:
    services = [v["name"] for v in json.loads((ROOT / "contracts" / "services.json").read_text()).values()
                if v["grpc_port"]]
    (SECRETS / "public").mkdir(parents=True, exist_ok=True)
    for name in services:
        priv_path = SECRETS / name / "service.pem"
        if not priv_path.exists():
            priv_path.parent.mkdir(parents=True, exist_ok=True)
            key = Ed25519PrivateKey.generate()
            priv_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                    serialization.NoEncryption()))
            priv_path.chmod(0o600)
        key = serialization.load_pem_private_key(priv_path.read_bytes(), password=None)
        (SECRETS / "public" / f"{name}.pub").write_bytes(key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    print(f"service keys ready for {len(services)} services in {SECRETS.relative_to(ROOT)}/")


if __name__ == "__main__":
    main()
