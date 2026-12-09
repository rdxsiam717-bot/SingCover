#!/usr/bin/env python3
"""Voice vault: AES-256 encryption for voice files and outputs.

This repository is public, so nothing personal is ever committed in plain
form. Voice references, RVC models and (optionally) converted songs are
encrypted with a passphrase held only in the VOICE_PASSPHRASE GitHub secret
(and in the owner's own records). The public sees ciphertext only.

Usage:
  VOICE_PASSPHRASE=... python src/voice_vault.py encrypt voices/me/reference.wav
  VOICE_PASSPHRASE=... python src/voice_vault.py decrypt voices/me/reference.wav.enc
"""
import os, subprocess, sys
from pathlib import Path


def _passphrase() -> str:
    pw = os.environ.get("VOICE_PASSPHRASE", "")
    if not pw:
        sys.exit("VOICE_PASSPHRASE is not set. Add it as a repository secret "
                 "(Settings -> Secrets and variables -> Actions) and keep a copy yourself.")
    return pw


def encrypt_file(path: Path) -> Path:
    _passphrase()
    out = path.with_suffix(path.suffix + ".enc")
    subprocess.run(["openssl", "enc", "-aes-256-cbc", "-salt", "-pbkdf2",
                    "-iter", "200000", "-in", str(path), "-out", str(out),
                    "-pass", "env:VOICE_PASSPHRASE"], check=True)
    return out


def decrypt_file(path: Path, out: Path = None) -> Path:
    _passphrase()
    out = out or Path(str(path)[:-4])  # strip .enc
    subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2",
                    "-iter", "200000", "-in", str(path), "-out", str(out),
                    "-pass", "env:VOICE_PASSPHRASE"], check=True)
    return out


def prepare_voice(voice_dir: Path, work: Path) -> Path:
    """Return a directory with plain voice files, decrypting .enc as needed."""
    prepared = work / "voice_prepared"
    (prepared / "rvc").mkdir(parents=True, exist_ok=True)
    for rel in ["reference.wav", "rvc/model.pth", "rvc/added.index"]:
        plain, enc = voice_dir / rel, voice_dir / (rel + ".enc")
        if plain.exists():
            (prepared / rel).write_bytes(plain.read_bytes())
        elif enc.exists():
            decrypt_file(enc, prepared / rel)
    (prepared / "profile.json").write_bytes((voice_dir / "profile.json").read_bytes())
    return prepared


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("encrypt", "decrypt"):
        sys.exit(__doc__)
    p = Path(sys.argv[2])
    print(encrypt_file(p) if sys.argv[1] == "encrypt" else decrypt_file(p))
