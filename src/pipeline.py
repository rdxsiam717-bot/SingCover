#!/usr/bin/env python3
"""Song Voice Swap pipeline.

song -> separate vocals -> clean -> convert voice -> restore performance
     -> master -> optional ambience -> quality gate
"""
import argparse, json, os, shutil, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def voices_root() -> Path:
    """Owner voices live in voices/; hosted tenants in tenants/<id>/voices/."""
    import os
    tid = os.environ.get("TENANT_ID", "").strip()
    if os.environ.get("TENANT_MODE") == "hosted" and tid:
        return ROOT / "tenants" / tid / "voices"
    return ROOT / "voices"
sys.path.insert(0, str(ROOT / "src"))

from separate import separate_vocals          # noqa: E402
from clean import clean_vocal                 # noqa: E402
from convert import convert_voice, engine_available             # noqa: E402
from restore import restore_performance       # noqa: E402
from master import master                     # noqa: E402
from ambience import mix_ambience             # noqa: E402
from quality_gate import run_quality_gate     # noqa: E402
from voice_vault import prepare_voice, encrypt_file  # noqa: E402


def run(cmd):
    print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run([str(c) for c in cmd], check=True)


def slugify(name: str) -> str:
    # Canonical slug: same rule as the site and workflows (runs of
    # non-alphanumerics become one dash), so every surface agrees.
    import re
    return re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--song", required=True, help="input song (mp3/wav/flac/...)")
    ap.add_argument("--voice", required=True, help="saved voice name under voices/")
    ap.add_argument("--engine", default="auto", choices=["auto", "seedvc", "rvc", "openvoice"])
    ap.add_argument("--ambience", default="none",
                    choices=["none", "rain", "ocean", "forest", "night", "fireplace", "custom"])
    ap.add_argument("--ambience-file", default=None, help="for --ambience custom")
    ap.add_argument("--ambience-db", type=float, default=-30.0)
    ap.add_argument("--pitch-shift", type=int, default=0, help="semitones")
    ap.add_argument("--quality", default="premium", choices=["preview", "premium"])
    ap.add_argument("--separation", default="auto", choices=["auto", "on", "off"],
                    help="auto: skip separation for clean voice inputs under inputs/voices/")
    ap.add_argument("--encrypt-output", action="store_true",
                    help="encrypt delivered files (public-repo safe; needs VOICE_PASSPHRASE)")
    ap.add_argument("--out", default=str(ROOT / "outputs"))
    args = ap.parse_args()

    voice_dir = voices_root() / slugify(args.voice)
    if not (voice_dir / "profile.json").exists():
        sys.exit(f"Voice '{args.voice}' not found. Run the Add Voice workflow first.")
    profile = json.loads((voice_dir / "profile.json").read_text())

    work = ROOT / "work"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    out_dir = Path(args.out); out_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(args.song).stem

    # 1. Decode to 44.1 kHz WAV
    song_wav = work / "song.wav"
    run(["ffmpeg", "-y", "-i", args.song, "-ar", "44100", "-ac", "2", str(song_wav)])

    # 2. Separate vocals (instrumental discarded)
    skip_sep = args.separation == "off" or (
        args.separation == "auto" and "inputs/voices" in str(args.song or ""))
    if skip_sep:
        print("Separation skipped: input is a clean voice recording.", flush=True)
        vocal = song_wav
    else:
        vocal = separate_vocals(song_wav, work, quality=args.quality)

    # 3. Clean the vocal: denoise, de-reverb, bleed removal
    vocal_clean = clean_vocal(vocal, work, light=skip_sep)

    # 4. Convert to the target voice (performance comes from the source).
    #    Encrypted voice files are decrypted into the work dir only.
    prepared_voice = prepare_voice(voice_dir, work)
    converted, engine_used, engine_fallbacks = convert_voice(
        vocal_clean, prepared_voice, profile, work,
        engine=args.engine, pitch_shift=args.pitch_shift, quality=args.quality)

    # 5. Restore the original moment-by-moment dynamics + timing
    restored = restore_performance(converted, vocal_clean, work)

    # 6. Master: de-ess, EQ, loudness, true-peak limit
    mastered = master(restored, work, preset=os.environ.get("MASTER_PRESET", "natural"))

    # 7. Optional natural ambience, ducked under the voice
    final = mastered
    if args.ambience != "none":
        final = mix_ambience(mastered, work, kind=args.ambience,
                             custom_file=args.ambience_file, level_db=args.ambience_db)

    # 8. Quality gate (clipping / loudness / duration / pitch contour)
    report = run_quality_gate(final, vocal_clean)
    report["engine_requested"] = args.engine
    report["engine_used"] = engine_used
    report["engine_fallbacks"] = engine_fallbacks
    (out_dir / f"{stem}__quality.json").write_text(json.dumps(report, indent=2))
    if not report["pass"]:
        print("WARNING: quality gate issues:", report["issues"], flush=True)

    # 9. Deliver WAV + MP3
    wav_out = out_dir / f"{stem}__{slugify(args.voice)}.wav"
    mp3_out = out_dir / f"{stem}__{slugify(args.voice)}.mp3"
    run(["ffmpeg", "-y", "-i", str(final), "-ar", "44100", str(wav_out)])
    run(["ffmpeg", "-y", "-i", str(final), "-codec:a", "libmp3lame", "-q:a", "0", str(mp3_out)])
    if args.encrypt_output:
        for f in (wav_out, mp3_out):
            encrypt_file(f); f.unlink()
        print("Outputs encrypted (.enc). Decrypt with: "
              "VOICE_PASSPHRASE=... python src/voice_vault.py decrypt <file>.enc")
    print(f"Done: {wav_out}  {mp3_out}")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
