#!/usr/bin/env python3
"""Build a spoken demo for a saved voice.

A guide performance of 1-2 sentences is synthesised in the demo language,
converted into the voice's own timbre, and written as demo.mp3 (10-15 s).
Demos are always spoken sentences in the clone voice — never excerpts of
the reference recording.
"""
import argparse
import asyncio
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

GUIDE_VOICES = {
    "en": "en-US-ChristopherNeural",
    "hi": "hi-IN-MadhurNeural",
    "bn": "bn-BD-PradeepNeural",
}

DEFAULT_TEXT = {
    "en": "Hello, I am Hriduan. This is my English voice, ready to tell your story with warmth, clarity and confidence.",
    "hi": "नमस्ते, मैं हृदुआन हूँ। यह मेरी हिंदी आवाज़ है, जो आपकी कहानी को गर्मजोशी और आत्मविश्वास के साथ सुनाने के लिए तैयार है।",
    "bn": "হ্যালো, আমি হৃদুয়ান। এটি আমার বাংলা কণ্ঠ, যা আপনার গল্প উষ্ণতা ও আত্মবিশ্বাসের সঙ্গে শোনাতে প্রস্তুত।",
}


def run(cmd):
    print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run([str(c) for c in cmd], check=True)


async def synth_guide(text: str, language: str, out_mp3: Path):
    import edge_tts
    comm = edge_tts.Communicate(text, GUIDE_VOICES[language], rate="-8%")
    await comm.save(str(out_mp3))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice", required=True, help="voice slug")
    ap.add_argument("--language", default="en", choices=["en", "hi", "bn"])
    ap.add_argument("--text", default="")
    args = ap.parse_args()

    from convert import convert_voice; from voice_vault import prepare_voice

    voice_dir = ROOT / "voices" / args.voice
    profile = json.loads((voice_dir / "profile.json").read_text())
    if profile.get("encrypted"):
        sys.exit("Encrypted voices never publish demos.")
    text = args.text.strip() or DEFAULT_TEXT[args.language]

    work = ROOT / "work_demo"
    work.mkdir(exist_ok=True)
    guide_mp3 = work / "guide.mp3"
    asyncio.run(synth_guide(text, args.language, guide_mp3))
    guide_wav = work / "guide.wav"
    _a, _sr = __import__("librosa").load(str(guide_mp3), sr=44100, mono=True); __import__("soundfile").write(str(guide_wav), _a, 44100)

    prepared = prepare_voice(voice_dir, work)
    converted, engine_used, fallbacks = convert_voice(
        guide_wav, prepared, profile, work, engine="auto", pitch_shift=0, quality="premium")
    print(f"Demo converted with {engine_used} (fallbacks: {fallbacks})", flush=True)

    demo = voice_dir / "demo.mp3"
    # Land inside 10-15 s: pad short takes with silence, trim long ones.
    probe = type("P", (), {"stdout": "0"})() or subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(converted)], capture_output=True, text=True)
    _y, _sr2 = __import__("librosa").load(str(converted), sr=44100, mono=True); dur = len(_y) / 44100.0
    target = min(max(dur, 11.0), 14.5)
    _n = int(target * 44100); _y = _y[:_n] if len(_y) >= _n else __import__("numpy").pad(_y, (0, _n - len(_y))); _y = _y / (abs(_y).max() or 1) * 0.89; __import__("soundfile").write(str(demo), _y, 44100, format="MP3"); run(["python3", "-c", "pass", str(converted),
         "-af", f"loudnorm=I=-16:TP=-1.5:LRA=11,apad,atrim=0:{target:.2f}",
         "-codec:a", "libmp3lame", "-b:a", "128k", str(demo)])
    profile["demo"] = True
    profile["demo_seconds"] = round(target, 1)
    profile["demo_text"] = text
    profile["demo_language"] = args.language
    (voice_dir / "profile.json").write_text(json.dumps(profile, indent=2))
    print(f"Demo written: {demo} ({target:.1f}s, {args.language})", flush=True)


if __name__ == "__main__":
    main()
