#!/usr/bin/env python3
"""Register a voice permanently under voices/<slug>/.

Cleans the sample, extracts the single best continuous reference window
(highest voiced energy, lowest noise) for Seed-VC, and writes profile.json.
The voice stays until Manage Voices removes or renames it.
"""
import argparse, json, os, subprocess, sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def slugify(name):
    return "".join(c if c.isalnum() else "-" for c in name.strip().lower()).strip("-")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--sample", required=True, help="voice sample audio file")
    ap.add_argument("--consent", required=True,
                    help="must be 'yes': you own this voice or have permission")
    ap.add_argument("--notes", default="")
    ap.add_argument("--encrypt", action="store_true",
                    help="store the voice AES-256 encrypted (needs VOICE_PASSPHRASE). "
                         "Default is open storage.")
    args = ap.parse_args()
    if args.consent.lower() != "yes":
        sys.exit("Consent confirmation required: only add voices you own or may use.")

    slug = slugify(args.name)
    vdir = ROOT / "voices" / slug
    vdir.mkdir(parents=True, exist_ok=True)

    # Clean + normalise the sample
    cleaned = vdir / "_cleaned.wav"
    subprocess.run(["ffmpeg", "-y", "-i", args.sample,
                    "-af", "highpass=f=70,loudnorm=I=-18:TP=-2:LRA=11",
                    "-ar", "44100", "-ac", "1", str(cleaned)], check=True)

    # Pick the best 20 s window: most voiced energy, steadiest level
    import librosa, numpy as np, soundfile as sf
    y, sr = librosa.load(str(cleaned), sr=44100, mono=True)
    win = 20 * sr
    if len(y) <= win:
        ref = y
    else:
        hop = sr
        scores = []
        for start in range(0, len(y) - win, hop):
            seg = y[start:start + win]
            voiced = float((np.abs(seg) > 0.02).mean())
            steadiness = 1.0 / (1.0 + float(np.std(np.abs(seg))))
            scores.append(voiced * steadiness)
        best = int(np.argmax(scores)) * hop
        ref = y[best:best + win]
    sf.write(str(vdir / "reference.wav"), ref, sr)
    cleaned.unlink(missing_ok=True)

    # Storage mode: open by default; encrypted only when requested.
    encrypted = False
    if args.encrypt:
        if not os.environ.get("VOICE_PASSPHRASE"):
            sys.exit("Encrypted storage needs the VOICE_PASSPHRASE secret. "
                     "Set it in Settings -> Secrets and variables -> Actions, "
                     "or choose open storage.")
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from voice_vault import encrypt_file
        encrypt_file(vdir / "reference.wav")
        (vdir / "reference.wav").unlink()
        encrypted = True

    profile = {
        "name": args.name, "slug": slug, "engine": "seedvc",
        "created": str(date.today()), "consent": "owner-confirmed",
        "notes": args.notes, "reference_seconds": round(len(ref) / sr, 1),
        "encrypted": encrypted,
        "rvc_trained": (vdir / "rvc" / "model.pth").exists() or (vdir / "rvc" / "model.pth.enc").exists(),
    }
    (vdir / "profile.json").write_text(json.dumps(profile, indent=2))

    # Refresh the voice index
    index = []
    for p in sorted((ROOT / "voices").glob("*/profile.json")):
        index.append(json.loads(p.read_text()))
    (ROOT / "voices" / "index.json").write_text(json.dumps(index, indent=2))
    print(f"Voice saved: voices/{slug}/  ({profile['reference_seconds']}s reference)")


if __name__ == "__main__":
    main()
