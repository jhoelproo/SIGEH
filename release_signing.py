"""Ed25519 signatures for SIGEH release manifests.

The release machine signs the exact bytes of ``SIGEH-<v>-manifest.json`` and
publishes the base64 signature as ``SIGEH-<v>-manifest.json.sig``. The
application checks it against the public keys in ``sigeh_product`` before it
trusts the manifest, so it also trusts the archive checksum the manifest holds.

Command line (run on the release machine):

    python release_signing.py keygen --out D:\\claves\\sigeh-release.pem
    python release_signing.py sign SIGEH-1.3.19-manifest.json --key D:\\claves\\sigeh-release.pem

Set SIGEH_RELEASE_SIGNING_PASSPHRASE to protect the private key with a passphrase.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import os
import sys
from pathlib import Path

SIGNATURE_SUFFIX = ".sig"
PASSPHRASE_ENV = "SIGEH_RELEASE_SIGNING_PASSPHRASE"
SIGNING_KEY_ENV = "SIGEH_RELEASE_SIGNING_KEY"
_REPOSITORY_ROOT = Path(__file__).resolve().parent


class SignatureError(ValueError):
    """The manifest signature is missing, malformed or not from a pinned key."""


def _passphrase() -> bytes | None:
    value = os.environ.get(PASSPHRASE_ENV, "")
    return value.encode("utf-8") if value else None


def _public_keys(encoded_keys):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    keys = []
    for encoded in encoded_keys:
        try:
            keys.append(Ed25519PublicKey.from_public_bytes(base64.b64decode(encoded, validate=True)))
        except (binascii.Error, ValueError) as exc:
            raise SignatureError("Una clave pública de firma SIGEH no es válida.") from exc
    return keys


def verify_manifest_signature(manifest: bytes, signature: bytes | str, public_keys=None) -> None:
    """Raise SignatureError unless a pinned key signed these exact manifest bytes."""
    from cryptography.exceptions import InvalidSignature

    if public_keys is None:
        from sigeh_product import UPDATE_SIGNING_PUBLIC_KEYS as public_keys
    keys = _public_keys(public_keys)
    if not keys:
        raise SignatureError("Esta instalación no tiene una clave pública de firma SIGEH.")
    text = signature.decode("ascii", "replace") if isinstance(signature, bytes) else signature
    try:
        raw = base64.b64decode(text.strip(), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise SignatureError("La firma del manifest SIGEH no es válida.") from exc
    for key in keys:
        try:
            key.verify(raw, bytes(manifest))
        except InvalidSignature:
            continue
        return
    raise SignatureError("La firma del manifest SIGEH no corresponde a una clave autorizada.")


def _load_private_key(path: Path):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    key = load_pem_private_key(Path(path).read_bytes(), password=_passphrase())
    if not isinstance(key, Ed25519PrivateKey):
        raise SignatureError("La clave privada de firma SIGEH no es Ed25519.")
    return key


def public_key_text(private_key) -> str:
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    raw = private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return base64.b64encode(raw).decode("ascii")


def sign_manifest_file(manifest_path: Path, private_key_path: Path) -> Path:
    """Write <manifest>.sig and check it against the key's own public half."""
    manifest_path = Path(manifest_path)
    key = _load_private_key(private_key_path)
    manifest = manifest_path.read_bytes()
    signature = base64.b64encode(key.sign(manifest)).decode("ascii")
    verify_manifest_signature(manifest, signature, (public_key_text(key),))
    signature_path = manifest_path.with_name(manifest_path.name + SIGNATURE_SUFFIX)
    signature_path.write_text(signature + "\n", encoding="ascii")
    return signature_path


def generate_keypair(private_key_path: Path) -> str:
    """Create a new private key file outside the repository; return the public key."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import (
        BestAvailableEncryption,
        Encoding,
        NoEncryption,
        PrivateFormat,
    )

    target = Path(private_key_path).resolve()
    if target == _REPOSITORY_ROOT or _REPOSITORY_ROOT in target.parents:
        raise SignatureError("Guarde la clave privada fuera del repositorio SIGEH.")
    if target.exists():
        raise SignatureError("Ya existe un archivo en esa ruta; no se sobrescribe.")
    key = Ed25519PrivateKey.generate()
    passphrase = _passphrase()
    encryption = BestAvailableEncryption(passphrase) if passphrase else NoEncryption()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as stream:
        stream.write(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, encryption))
    return public_key_text(key)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Firma de releases SIGEH (Ed25519).")
    commands = parser.add_subparsers(dest="command", required=True)
    keygen = commands.add_parser("keygen", help="Crea la clave privada e imprime la pública.")
    keygen.add_argument("--out", required=True, type=Path)
    sign = commands.add_parser("sign", help="Firma un manifest y escribe <manifest>.sig.")
    sign.add_argument("manifest", type=Path)
    sign.add_argument("--key", type=Path, default=os.environ.get(SIGNING_KEY_ENV))
    args = parser.parse_args(argv)
    if args.command == "keygen":
        public = generate_keypair(args.out)
        print("Clave privada creada. Guárdela fuera de GitHub y haga una copia de respaldo.")
        print("Pegue esta línea en sigeh_product.UPDATE_SIGNING_PUBLIC_KEYS:")
        print(f'    "{public}",')
        return 0
    if args.key is None:
        parser.error(f"indique --key o defina {SIGNING_KEY_ENV}")
    print(sign_manifest_file(args.manifest, args.key))
    return 0


if __name__ == "__main__":
    sys.exit(main())
