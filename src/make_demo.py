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
import os
import subprocess
import sys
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


def premium_polish(src):
            # Premium clarity: 70 Hz high-pass, +2 dB presence shelf at 4 kHz
            # (3-5 kHz), de-ess if available, compression ratio 2.5 threshold
            # -18 dB (0.126), loudnorm -14 LUFS TP -1.5, 48 kHz. Guarded:
            # without de-esser same chain runs; failure returns unpolished.
            src = Path(src)
            out = src.with_name(src.stem + "_polished.wav")
            base = ("highpass=f=70,treble=g=2:f=4000:width_type=o:width=1,"
                    "{deess}acompressor=threshold=0.126:ratio=2.5:attack=20:release=250,"
                    "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000")
            for chain in (base.format(deess="deesser=i=0.4,"), base.format(deess="")):
                try:
                    run(["ffmpeg", "-y", "-i", src, "-af", chain, "-ar", "48000", out])
                    if out.exists() and out.stat().st_size > 0:
                        print(f"premium polish applied: {chain}", flush=True)
                        return out
                except Exception as e:
                    print(f"premium polish chain failed ({e}); trying fallback", flush=True)
            print("premium polish unavailable; using unpolished demo", flush=True)
            return src


def demo_probe(demo, mf0):
        out = {}
        try:
            f0 = mf0(demo)
            if f0:
                out["demo_f0_hz"] = round(f0, 1)
            print(f"Demo F0 after premium polish: {f0:.1f}Hz", flush=True)
        except Exception as e:
            print(f"Demo F0 probe unavailable: {e}", flush=True)
        try:
            p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=sample_rate,bit_rate:format=duration,bit_rate", "-of", "json", str(demo)], capture_output=True, text=True)
            print(f"Demo encode probe: {p.stdout.strip()}", flush=True)
            st = (json.loads(p.stdout or "{}").get("streams") or [{}])[0]
            if st.get("bit_rate"):
                out["demo_bitrate_kbps"] = round(int(st["bit_rate"]) / 1000)
            if st.get("sample_rate"):
                out["demo_sample_rate"] = int(st["sample_rate"])
        except Exception as e:
            print(f"Demo encode probe unavailable: {e}", flush=True)
        try:
            loud = subprocess.run(["ffmpeg", "-i", str(demo), "-af", "loudnorm=print_format=json", "-f", "null", "-"], capture_output=True, text=True)
            lufs = float(json.loads(loud.stderr[loud.stderr.rfind("{"):])["input_i"])
            out["demo_lufs"] = round(lufs, 1)
            print(f"Demo loudness after premium polish: {lufs:.1f} LUFS", flush=True)
        except Exception as e:
            print(f"Demo loudness probe unavailable: {e}", flush=True)
        return out


async def synth_guide(text: str, language: str, out_mp3: Path):
    import edge_tts
    comm = edge_tts.Communicate(text, GUIDE_VOICES[language], rate=os.environ.get("GUIDE_RATE", "-22%"))
    await comm.save(str(out_mp3))


def _bakeoff(guide_wav, prepared, profile, work, args):
    """Try each engine, score similarity on equal footing, keep the best. Stores best_engine."""
    from convert import convert_voice, median_f0
    candidates = []
    # RVC must genuinely run, not fall back under its label: use this
    # voice's trained model, else Hriduan_BN's (same singer) for EN/HN
    # demos, staged in a temp voice dir so nothing is written into the
    # voice's own folder. Log plainly whenever RVC is skipped and why.
    import os as _os, shutil as _shutil
    rvc_prepared = None
    _own_model = Path(prepared) / "rvc" / "model.pth"
    _bn_model = ROOT / "voices" / "hriduan-bn" / "rvc" / "model.pth"
    if _own_model.exists():
        rvc_prepared = prepared
        print(f"bakeoff: rvc candidate using {_own_model}", flush=True)
    elif _bn_model.exists():
        rvc_prepared = work / "rvc_voice"
        (rvc_prepared / "rvc").mkdir(parents=True, exist_ok=True)
        _shutil.copy2(Path(prepared) / "reference.wav", rvc_prepared / "reference.wav")
        for _f in sorted(_bn_model.parent.iterdir()):
            if _f.is_file():
                _shutil.copy2(_f, rvc_prepared / "rvc" / _f.name)
        print("bakeoff: rvc candidate using Hriduan_BN model (voices/hriduan-bn/rvc) for this voice", flush=True)
    else:
        print("bakeoff: rvc candidate skipped - no trained model for this voice and none at voices/hriduan-bn/rvc/model.pth", flush=True)
    if rvc_prepared is not None and not (Path(_os.environ.get("APPLIO_DIR", "Applio")) / "core.py").exists():
        print("bakeoff: rvc candidate skipped - Applio not installed (Applio/core.py missing); manage-voices make-demo should install it when a model exists", flush=True)
        rvc_prepared = None
    for eng in ["rvc", "knnvc", "openvoice", "seedvc"]:
        try:
            if eng == "rvc" and rvc_prepared is None:
                print("bakeoff: rvc candidate skipped (see reason above)", flush=True)
                continue
            _prepared = rvc_prepared if eng == "rvc" else prepared
            out, used, fb = convert_voice(guide_wav, _prepared, profile, work,
                                          engine=eng, pitch_shift=0, quality="preview", speech_register=True)
            if used != eng:
                print(f"bakeoff: {eng} candidate skipped - engine fell back to {used} (fallbacks: {fb}); not scoring a fallback under the {eng} label", flush=True)
                continue
            cand = work / f"demo_cand_{eng}.wav"
            import shutil as _sh
            _sh.copy(out, cand)
            candidates.append((eng, cand))
            print(f"Bakeoff candidate {eng} ready", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"Bakeoff candidate {eng} failed: {e}", flush=True)
    if not candidates:
        raise RuntimeError("Bakeoff produced no candidates")
    # Score: similarity vs spoken reference (or own reference) with F0 reported for information only.
    import torch
    from openvoice.api import ToneColorConverter
    ckpt_dir = Path("checkpoints_v2")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    converter = ToneColorConverter(str(ckpt_dir / "converter" / "config.json"), device=device)
    converter.load_ckpt(str(ckpt_dir / "converter" / "checkpoint.pth"))
    score_ref = Path(args.score_against) if args.score_against else prepared / "reference.wav"
    ref_se = converter.extract_se([str(score_ref)])
    ref_f0 = median_f0(score_ref)
    best = None
    for eng, cand in candidates:
        se = converter.extract_se([str(cand)])
        cos = float(torch.nn.functional.cosine_similarity(
            ref_se.flatten().float(), se.flatten().float(), dim=0))
        f0 = median_f0(cand)
        ratio = (f0 / ref_f0) if ref_f0 and f0 else 1.0
        # F0 is reported for information only; it does not affect the score.
        score = cos  # equal footing: spoken-reference similarity only
        print(f"BAKEOFF {eng}: similarity {cos:.4f}, F0 {f0:.0f} Hz (ref {ref_f0:.0f}), score {score:.4f}", flush=True)
        if best is None or score > best[0]:
            best = (score, eng, cand, cos, f0)
    score, eng, cand, cos, f0 = best
    print(f"BAKEOFF WINNER {eng} score {score:.4f} similarity {cos:.4f}", flush=True)
    profile["best_engine"] = eng
    profile["demo_similarity"] = round(cos, 4)
    profile["demo_f0_hz"] = round(f0, 1)
    return cand, eng


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice", required=True, help="voice slug")
    ap.add_argument("--language", default="en", choices=["en", "hi", "bn"])
    ap.add_argument("--text", default="")
    ap.add_argument("--engine", default="auto")
    ap.add_argument("--score-against", default="",
                    help="spoken reference wav for bakeoff scoring")
    args = ap.parse_args()

    from convert import convert_voice; from voice_vault import prepare_voice

    voice_dir = voices_root() / args.voice
    profile = json.loads((voice_dir / "profile.json").read_text())
    if profile.get("encrypted"):
        sys.exit("Encrypted voices never publish demos.")
    text = args.text.strip() or DEFAULT_TEXT[args.language]

    work = ROOT / "work_demo"
    work.mkdir(exist_ok=True)
    guide_mp3 = work / "guide.mp3"
    asyncio.run(synth_guide(text, args.language, guide_mp3))
    guide_wav = work / "guide.wav"
    run(["ffmpeg", "-y", "-v", "error", "-i", str(guide_mp3), "-ar", "44100", "-ac", "1", str(guide_wav)])

    prepared = prepare_voice(voice_dir, work)
    if args.engine == "bakeoff":
        converted, engine_used = _bakeoff(guide_wav, prepared, profile, work, args)
    else:
        converted, engine_used, fallbacks = convert_voice(
            guide_wav, prepared, profile, work, engine=args.engine, pitch_shift=0, quality="premium", speech_register=True)
        print(f"Demo converted with {engine_used} (fallbacks: {fallbacks})", flush=True)

    from convert import median_f0 as _mf0; import math as _math; _target = float(os.environ.get("SPEECH_TARGET_F0_HZ", "142")); _first = _mf0(converted); _total = 0.0; _after = _first
    _i = 0; _applied = 1.0
    while _i < 3 and _applied and not (130 <= _after <= 155 and _i): _i += 1; _before = _mf0(converted); _semis = max(-8.0, min(2.0, 12 * _math.log2(_target / _before))) if _before else 0.0; _applied = _semis if abs(_semis) >= 0.25 else 0.0; _shifted = work / f"demo_pitch_corrected_{_i}.wav"; run(["ffmpeg", "-y", "-i", str(converted), "-af", f"rubberband=pitch={2 ** (_applied / 12):.5f}", str(_shifted)]) if _applied else None; converted = _shifted if _applied else converted; _total += _applied; _after = _mf0(converted); print(f"Demo pitch correction pass {_i}: before {_before:.1f}Hz shift {_applied:+.2f} semitones after {_after:.1f}Hz (target {_target:.0f}Hz, clamp -8..+2)", flush=True)
    profile["demo_f0_before_hz"] = round(_first, 1); profile["demo_pitch_shift_semitones"] = round(_total, 2); profile["demo_f0_hz"] = round(_after, 1); profile["demo_target_f0_hz"] = _target; print(f"Demo pitch correction: before {_first:.1f}Hz shift {_total:+.2f} semitones after {_after:.1f}Hz (target {_target:.0f}Hz)", flush=True); demo = voice_dir / "demo.mp3"
    converted = premium_polish(converted)
# Land inside 10-15 s: pad short takes with silence, trim long ones.
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(converted)], capture_output=True, text=True)
    dur = float(probe.stdout.strip() or 0)
    target = min(max(dur, 11.0), 14.5)
    run(["ffmpeg", "-y", "-v", "error", "-i", str(converted),
         "-af", f"loudnorm=I=-14:TP=-1.5:LRA=11,apad,atrim=0:{target:.2f}",
         "-codec:a", "libmp3lame", "-ar", "48000", "-b:a", "192k", str(demo)])
    profile.update(demo_probe(demo, _mf0))
    profile["demo"] = True
    profile["demo_seconds"] = round(target, 1)
    profile["demo_text"] = text
    profile["demo_language"] = args.language
    (voice_dir / "profile.json").write_text(json.dumps(profile, indent=2))
    print(f"Demo written: {demo} ({target:.1f}s, {args.language})", flush=True)


if __name__ == "__main__":
    main()
