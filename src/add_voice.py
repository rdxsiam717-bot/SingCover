#!/usr/bin/env python3
"""Register or extend a voice permanently under voices/<slug>/.

Every sample (uploaded file or mic-studio session) is cleaned and appended
to the voice's training dataset at voices/<slug>/dataset/. The Seed-VC
reference is re-extracted from the full dataset each time, so the instant
clone improves with every session, and the accumulated dataset feeds the
Train RVC workflow for a premium trained model.

Storage mode: open by default; --encrypt seals reference and dataset
sessions with AES-256 (needs VOICE_PASSPHRASE). A sample that arrives
already encrypted (.enc, e.g. sealed in the browser by the mic studio)
is decrypted inside the runner only.
"""
import argparse, hashlib, json, os, subprocess, sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def voices_root() -> Path:
    """Owner voices live in voices/; hosted tenants in tenants/<id>/voices/."""
    import os
    tid = os.environ.get("TENANT_ID", "").strip()
    if os.environ.get("TENANT_MODE") == "hosted" and tid:
        return ROOT / "tenants" / tid / "voices"
    return ROOT / "voices"
sys.path.insert(0, str(Path(__file__).resolve().parent))


def slugify(name):
    # Canonical slug: same rule as the site and workflows (runs of
    # non-alphanumerics become one dash), so every surface agrees.
    import re
    return re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")


def clean(src, dst):
    subprocess.run(["ffmpeg", "-y", "-i", str(src),
                    "-af", "highpass=f=70,loudnorm=I=-18:TP=-2:LRA=11",
                    "-ar", "44100", "-ac", "1", str(dst)], check=True,
                   capture_output=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--sample", required=True, help="voice sample audio file (.enc accepted)")
    ap.add_argument("--consent", required=True,
                    help="must be 'yes': you own this voice or have permission")
    ap.add_argument("--notes", default="")
    ap.add_argument("--encrypt", action="store_true",
                    help="store AES-256 encrypted (needs VOICE_PASSPHRASE). Default: open.")
    args = ap.parse_args()
    if args.consent.lower() != "yes":
        sys.exit("Consent confirmation required: only add voices you own or may use.")

    slug = slugify(args.name)
    vdir = voices_root() / slug
    dataset = vdir / "dataset"
    dataset.mkdir(parents=True, exist_ok=True)

    existing = {}
    if (vdir / "profile.json").exists():
        existing = json.loads((vdir / "profile.json").read_text())
        if bool(existing.get("encrypted")) != bool(args.encrypt):
            sys.exit("This voice already exists with a different storage mode. "
                     "Remove it first (Manage voices) to change modes.")

    if args.encrypt and not os.environ.get("VOICE_PASSPHRASE"):
        sys.exit("Encrypted storage needs the VOICE_PASSPHRASE secret. "
                 "Set it in Settings -> Secrets and variables -> Actions, "
                 "or choose open storage.")

    from voice_vault import encrypt_file, decrypt_file

    # Accept a browser-sealed sample: decrypt inside the runner only.
    sample = Path(args.sample)
    tmp_dec = None
    if sample.suffix == ".enc":
        if not os.environ.get("VOICE_PASSPHRASE"):
            sys.exit("Sample is encrypted but VOICE_PASSPHRASE is not set.")
        tmp_dec = decrypt_file(sample)
        sample = tmp_dec

    # Clean the new session and append it to the dataset.
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    session = dataset / f"session-{stamp}.wav"
    clean(sample, session)
    if not args.encrypt:
        _digest = hashlib.sha256(session.read_bytes()).hexdigest()
        for _old in sorted(dataset.glob("session-*.wav"), key=lambda p: p.name):
            if _old != session and hashlib.sha256(_old.read_bytes()).hexdigest() == _digest:
                    print(f"sample already in dataset as {_old.name}; not appending a duplicate")
                    session.unlink()
                    break
    
    if tmp_dec:
        tmp_dec.unlink(missing_ok=True)

    # Build the reference from the whole dataset (all sessions).
    
    import librosa, numpy as np, soundfile as sf
    parts, total_sec, seen_hashes = [], 0.0, set()
    for f in sorted(dataset.glob("session-*.wav"), key=lambda p: p.name) + sorted(dataset.glob("session-*.wav.enc"), key=lambda p: p.name):
        if f.suffix == ".wav":
            _d = hashlib.sha256(f.read_bytes()).hexdigest()
            if _d in seen_hashes:
                print(f"skipping duplicate session {f.name} (identical content)")
                continue
            seen_hashes.add(_d)
        src = decrypt_file(f) if f.suffix == ".enc" else f
        y, sr = librosa.load(str(src), sr=44100, mono=True)
            if f.suffix == ".enc":
                src.unlink(missing_ok=True)
            parts.append(y); total_sec += len(y) / sr
    full = np.concatenate(parts) if parts else np.zeros(0)
    win = 20 * 44100
    if len(full) <= win:
        ref = full
    else:
        hop = 44100; scores = []; starts = sorted(set(range(0, len(full) - win + 1, hop)) | {len(full) - win})
        for start in starts:  # fixed 1s grid incl. final window; no randomness
            seg = full[start:start + win]
            voiced = float((np.abs(seg) > 0.02).mean())
            steadiness = 1.0 / (1.0 + float(np.std(np.abs(seg))))
            scores.append(round(voiced * steadiness, 12))  # fixed scoring; rounding stabilises ties
        best = starts[int(np.argmax(scores))]; print(f"reference window: start={best / 44100:.1f}s score={max(scores):.6f} (deterministic, earliest-start tie-break)")
        ref = full[best:best + win]
    sf.write(str(vdir / "reference.wav"), ref, 44100)

    # Voice demo: a clean 12-second preview for the website (open voices only;
    # an encrypted voice never publishes a plain demo).
    # A spoken-sentence demo (make-demo) is never overwritten by a reference
    # excerpt; the excerpt is only a first placeholder for new voices.
    demo_seconds = float(existing.get("demo_seconds", 0) or 0) if existing.get("demo_text") else 0
    if not args.encrypt and not existing.get("demo_text"):
        demo_wav = vdir / "demo.wav"
        sf.write(str(demo_wav), ref[: 12 * 44100], 44100)
        import subprocess as _sp
        _sp.run(["ffmpeg", "-y", "-v", "error", "-i", str(demo_wav),
                 "-af", "loudnorm=I=-16:TP=-1.5", "-codec:a", "libmp3lame",
                 "-b:a", "128k", str(vdir / "demo.mp3")], check=True)
        demo_wav.unlink()
        demo_seconds = round(min(len(ref), 12 * 44100) / 44100, 1)

    # Seal dataset session + reference when encrypted.
    if args.encrypt:
        encrypt_file(session); session.unlink()
        encrypt_file(vdir / "reference.wav"); (vdir / "reference.wav").unlink()

    sessions = len(list(dataset.glob("session-*")))
    profile = {
        "name": args.name, "slug": slug, "engine": "seedvc",
        "created": existing.get("created", str(date.today())),
        "updated": str(date.today()), "consent": "owner-confirmed",
        "notes": args.notes or existing.get("notes", ""),
        "reference_seconds": round(len(ref) / 44100, 1),
        "dataset_seconds": round(total_sec, 1), "sessions": sessions,
        "encrypted": bool(args.encrypt),
        "rvc_trained": (vdir / "rvc" / "model.pth").exists() or (vdir / "rvc" / "model.pth.enc").exists(),
        "default": bool(existing.get("default", False)),
        "demo": demo_seconds > 0, "demo_seconds": demo_seconds,
        "demo_text": existing.get("demo_text", ""),
        "demo_language": existing.get("demo_language", ""),
    }
    (vdir / "profile.json").write_text(json.dumps(profile, indent=2))

    index = [json.loads(p.read_text()) for p in sorted((voices_root()).glob("*/profile.json"))]
    (voices_root() / "index.json").write_text(json.dumps(index, indent=2))
    print(f"Voice saved: voices/{slug}/  dataset {profile['dataset_seconds']}s "
          f"across {sessions} session(s), reference {profile['reference_seconds']}s")


if __name__ == "__main__":
    main()
