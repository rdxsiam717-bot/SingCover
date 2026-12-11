#!/usr/bin/env python3
"""SingCover narration: text -> expressive guide voice -> cloned voice.

Script lines may carry emotion tags like [joyful] or [calm]. With
--emotion-mode auto, each line's emotion is inferred from its wording,
punctuation and situation cues, so the delivery follows the script's tone
dynamically. The guide performance is generated with Edge neural voices,
then converted into the saved clone with the same Seed-VC / RVC engine,
performance restore and mastering as song conversion.
"""
import argparse, asyncio, json, os, re, shutil, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from convert import convert_voice          # noqa: E402
from restore import restore_performance    # noqa: E402
from master import master                  # noqa: E402
from quality_gate import run_quality_gate  # noqa: E402
from voice_vault import prepare_voice, encrypt_file  # noqa: E402
from pipeline import slugify, run          # noqa: E402

TTS_VOICES = {
    "en": "en-US-ChristopherNeural",
    "hi": "hi-IN-MadhurNeural",
    "bn": "bn-BD-PradeepNeural",
}

# Emotion -> Edge TTS prosody (rate %, pitch Hz, volume %) + pause after (s)
EMOTIONS = {
    "neutral":      ("+0%",  "+0Hz",  "+0%",  0.45),
    "warm":         ("-4%",  "+2Hz",  "+0%",  0.55),
    "calm":         ("-12%", "-2Hz",  "-5%",  0.70),
    "gentle":       ("-14%", "+1Hz",  "-8%",  0.75),
    "joyful":       ("+12%", "+6Hz",  "+5%",  0.40),
    "excited":      ("+18%", "+9Hz",  "+10%", 0.35),
    "serious":      ("-8%",  "-4Hz",  "+0%",  0.65),
    "confident":    ("+2%",  "-2Hz",  "+5%",  0.50),
    "storytelling": ("-6%",  "+2Hz",  "+0%",  0.80),
    "sad":          ("-16%", "-5Hz",  "-10%", 0.90),
    "hopeful":      ("-2%",  "+4Hz",  "+2%",  0.60),
    "grateful":     ("-6%",  "+3Hz",  "+0%",  0.65),
    "question":     ("+0%",  "+5Hz",  "+0%",  0.70),
    "farewell":     ("-10%", "-1Hz",  "-3%",  0.85),
    "announcement": ("+0%",  "-1Hz",  "+8%",  0.60),
    "curious":      ("+2%",  "+4Hz",  "+0%",  0.65),
    "surprised":    ("+10%", "+8Hz",  "+6%",  0.45),
    "determined":   ("+0%",  "-2Hz",  "+8%",  0.55),
    "reflective":   ("-10%", "+0Hz",  "-4%",  0.85),
    "urgent":       ("+16%", "+4Hz",  "+10%", 0.35),
    "proud":        ("-2%",  "+2Hz",  "+6%",  0.60),
    "tender":       ("-14%", "+2Hz",  "-8%",  0.80),
    "playful":      ("+10%", "+7Hz",  "+4%",  0.40),
    "dramatic":     ("-8%",  "+3Hz",  "+10%", 0.90),
    "reassuring":   ("-8%",  "+1Hz",  "+0%",  0.70),
}

AUTO_CUES = [
    ("excited",      ["amazing", "incredible", "finally", "wow", "অসাধারণ", "অবশেষে", "वाह", "शानदार", "आखिरकार"]),
    ("joyful",       ["happy", "joy", "celebrate", "wonderful", "delight", "আনন্দ", "খুশি", "উৎসব", "खुशी", "जश्न", "मज़ा"]),
    ("sad",          ["sorry", "loss", "goodbye forever", "tears", "grief", "দুঃখ", "কষ্ট", "হারিয়ে", "दुख", "आँसू", "खो गया"]),
    ("grateful",     ["thank", "grateful", "blessed", "ধন্যবাদ", "কৃতজ্ঞ", "धन्यवाद", "आभारी"]),
    ("hopeful",      ["hope", "tomorrow", "dream", "believe", "আশা", "স্বপ্ন", "विश्वास", "उम्मीद", "सपना"]),
    ("serious",      ["important", "warning", "must", "never forget", "গুরুত্বপূর্ণ", "সতর্ক", "महत्वपूर्ण", "चेतावनी"]),
    ("calm",         ["breathe", "peace", "quiet", "relax", "শান্ত", "ধীরে", "शांत", "धीरे", "साँस"]),
    ("storytelling", ["once upon", "long ago", "there was", "একদা", "একসময়", "एक समय", "बहुत पहले"]),
    ("farewell",     ["goodbye", "farewell", "see you", "বিদায়", "আবার দেখা", "अलविदा", "फिर मिलेंगे"]),
    ("announcement", ["announcing", "introducing", "welcome to", "ঘোষণা", "স্বাগতম", "घोषणा", "स्वागत"]),
    ("warm",         ["welcome", "dear", "love", "friend", "প্রিয়", "ভালোবাসা", "प्यार", "दोस्त"]),
    ("curious",      ["wonder", "what if", "how does", "why does", "কীভাবে", "কেন", "कैसे", "क्यों"]),
    ("surprised",    ["suddenly", "unexpected", "can't believe", "হঠাৎ", "অবাক", "अचानक", "हैरान"]),
    ("proud",        ["proud", "achievement", "we did it", "গর্ব", "অর্জন", "गर्व", "उपलब्धि"]),
    ("determined",   ["will not give up", "never give up", "keep going", "no matter what", "হার মানব না", "हार नहीं मान", "रुकेंगे नहीं"]),
    ("reflective",   ["remember when", "looking back", "years ago", "মনে পড়ে", "ফিরে দেখি", "याद है", "पीछे मुड़कर"]),
    ("urgent",       ["right now", "immediately", "hurry", "before it is too late", "এখনই", "তাড়াতাড়ি", "अभी", "जल्दी"]),
    ("tender",       ["gently", "softly", "hold my hand", "আলতো", "কোমল", "धीरे से", "नरमी"]),
    ("playful",      ["fun", "laugh", "silly", "মজা", "হাসি", "मस्ती", "हंसी"]),
    ("dramatic",     ["at that moment", "everything changed", "the silence", "সেই মুহূর্তে", "সব বদলে", "उस पल", "सब बदल"]),
    ("reassuring",   ["it will be okay", "don't worry", "you are not alone", "চিন্তা করো না", "সব ঠিক", "चिंता मत", "सब ठीक"]),
]


def detect_language(text: str) -> str:
    if re.search(r"[\u0980-\u09FF]", text):
        return "bn"
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"
    return "en"


def auto_emotion(line: str) -> str:
    low = line.lower()
    for emotion, cues in AUTO_CUES:
        if any(cue in low for cue in cues):
            return emotion
    if line.rstrip().endswith("?") or "?" in line:
        return "question"
    if line.count("!") >= 2:
        return "excited"
    if line.count("!") == 1:
        return "joyful"
    if "..." in line or "…" in line:
        return "storytelling"
    return "neutral"


def parse_script(script: str, emotion_mode: str):
    lines = []
    current = "neutral"
    for raw in script.splitlines():
        text = raw.strip()
        if not text:
            continue
        m = re.match(r"^\[([a-zA-Z ]+)\]\s*(.*)$", text)
        if m and m.group(1).strip().lower() in EMOTIONS:
            current = m.group(1).strip().lower()
            text = m.group(2).strip()
            if not text:
                continue
            lines.append({"text": text, "emotion": current, "source": "tag"})
        elif emotion_mode == "auto":
            lines.append({"text": text, "emotion": auto_emotion(text), "source": "auto"})
        else:
            lines.append({"text": text, "emotion": current, "source": "carried"})
    return lines


async def synth_line(text, voice, rate, pitch, volume, out_mp3):
    import edge_tts
    comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, volume=volume)
    await comm.save(str(out_mp3))


def build_guide(lines, language, work: Path) -> Path:
    parts = []
    for i, line in enumerate(lines):
        rate, pitch, volume, pause = EMOTIONS[line["emotion"]]
        mp3 = work / f"line-{i:03d}.mp3"
        wav = work / f"line-{i:03d}.wav"
        lang = language if language != "auto" else detect_language(line["text"])
        asyncio.run(synth_line(line["text"], TTS_VOICES[lang], rate, pitch, volume, mp3))
        run(["ffmpeg", "-y", "-v", "error", "-i", str(mp3), "-ar", "44100", "-ac", "1", str(wav)])
        parts.append((wav, pause))
        print(f"line {i+1}/{len(lines)} [{line['emotion']}] {line['text'][:60]}", flush=True)
    # Concatenate with emotion-shaped pauses
    concat_list = work / "concat.txt"
    entries = []
    for i, (wav, pause) in enumerate(parts):
        entries.append(f"file '{wav.name}'")
        if i < len(parts) - 1:
            sil = work / f"sil-{i:03d}.wav"
            run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                 "anullsrc=r=44100:cl=mono", "-t", str(pause), str(sil)])
            entries.append(f"file '{sil.name}'")
    concat_list.write_text("\n".join(entries))
    guide = work / "guide.wav"
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
         "-i", str(concat_list), "-ar", "44100", "-ac", "1", str(guide)])
    return guide


EXAGGERATION = {
    "neutral": 0.45, "warm": 0.55, "calm": 0.3, "gentle": 0.35, "joyful": 0.75,
    "excited": 0.9, "serious": 0.4, "confident": 0.55, "storytelling": 0.6,
    "sad": 0.35, "hopeful": 0.6, "grateful": 0.55, "question": 0.55,
    "farewell": 0.4, "announcement": 0.6, "curious": 0.55, "surprised": 0.8,
    "determined": 0.65, "reflective": 0.35, "urgent": 0.85, "proud": 0.65,
    "tender": 0.3, "playful": 0.75, "dramatic": 0.8, "reassuring": 0.4,
}


def _concat_parts(parts, work: Path, name: str) -> Path:
    entries = []
    for i, (wav, pause) in enumerate(parts):
        entries.append(f"file '{wav.name}'")
        if i < len(parts) - 1:
            sil = work / f"{name}-sil-{i:03d}.wav"
            run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                 "anullsrc=r=44100:cl=mono", "-t", str(pause), str(sil)])
            entries.append(f"file '{sil.name}'")
    lst = work / f"{name}-concat.txt"
    lst.write_text("\n".join(entries))
    out = work / f"{name}.wav"
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
         "-i", str(lst), "-ar", "44100", "-ac", "1", str(out)])
    return out


def narrate_chatterbox(lines, language, reference: Path, work: Path) -> Path:
    """Chatterbox expressive clone TTS: emotion drives exaggeration."""
    import torch, torchaudio
    try:
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS
        model = ChatterboxMultilingualTTS.from_pretrained(
            device="cuda" if torch.cuda.is_available() else "cpu")
        multilingual = True
    except Exception:
        from chatterbox.tts import ChatterboxTTS
        model = ChatterboxTTS.from_pretrained(
            device="cuda" if torch.cuda.is_available() else "cpu")
        multilingual = False
    parts = []
    for i, line in enumerate(lines):
        lang = language if language != "auto" else detect_language(line["text"])
        wav = work / f"cb-{i:03d}.wav"
        kwargs = dict(audio_prompt_path=str(reference),
                      exaggeration=EXAGGERATION[line["emotion"]], cfg_weight=0.5)
        if multilingual:
            audio = model.generate(line["text"], language_id=lang, **kwargs)
        else:
            if lang != "en":
                raise RuntimeError("Chatterbox English model cannot speak " + lang)
            audio = model.generate(line["text"], **kwargs)
        torchaudio.save(str(wav), audio, model.sr)
        run(["ffmpeg", "-y", "-v", "error", "-i", str(wav), "-ar", "44100", "-ac", "1", str(wav) + ".44.wav"])
        parts.append((Path(str(wav) + ".44.wav"), EMOTIONS[line["emotion"]][3]))
        print(f"chatterbox line {i+1}/{len(lines)} [{line['emotion']}]", flush=True)
    return _concat_parts(parts, work, "chatterbox")


def narrate_xtts(lines, language, reference: Path, work: Path) -> Path:
    """XTTS v2 clone TTS (English and Hindi; Bangla falls back)."""
    from TTS.api import TTS
    tts = TTS("tts_models/multilingual/multi-dataset/xtts_v2")
    parts = []
    for i, line in enumerate(lines):
        lang = language if language != "auto" else detect_language(line["text"])
        if lang == "bn":
            raise RuntimeError("XTTS v2 does not support Bangla")
        wav = work / f"xt-{i:03d}.wav"
        tts.tts_to_file(text=line["text"], speaker_wav=str(reference),
                        language=lang, file_path=str(wav))
        run(["ffmpeg", "-y", "-v", "error", "-i", str(wav), "-ar", "44100", "-ac", "1", str(wav) + ".44.wav"])
        parts.append((Path(str(wav) + ".44.wav"), EMOTIONS[line["emotion"]][3]))
        print(f"xtts line {i+1}/{len(lines)} [{line['emotion']}]", flush=True)
    return _concat_parts(parts, work, "xtts")


def _scale_prosody(value, factor):
    m = re.match(r"([+-]?\d+)(%|Hz)", value)
    if not m:
        return value
    return f"{int(round(int(m.group(1)) * factor)):+d}{m.group(2)}"


def _apply_delivery_controls():
    intensity = float(os.environ.get("NARRATE_INTENSITY", "1.0"))
    speed = float(os.environ.get("NARRATE_SPEED", "1.0"))
    for key, (rate, pitch, volume, pause) in list(EMOTIONS.items()):
        EMOTIONS[key] = (_scale_prosody(rate, intensity), _scale_prosody(pitch, intensity), _scale_prosody(volume, intensity), round(pause / speed, 3))
    print(f"Delivery controls: intensity={intensity}, speed={speed}")
    return speed


def _apply_speed(raw, work, speed):
    if abs(speed - 1.0) < 0.01:
        return raw
    out = work / "narration_speed.wav"
    run(["ffmpeg", "-y", "-i", str(raw), "-filter:a", f"atempo={speed}", str(out)])
    return out


def _f5tts(lines, prepared_voice, work, quality="standard"):
    langs = {detect_language(line["text"]) for line in lines}
    if langs - {"en"}:
        raise RuntimeError(f"f5tts: English only, got {sorted(langs)}")
    from f5_tts.api import F5TTS
    reference = prepared_voice / "reference.wav"
    model = F5TTS()
    parts = []
    for i, line in enumerate(lines):
        wav = work / f"f5_{i}.wav"
        model.infer(ref_file=str(reference), ref_text="", gen_text=line["text"], file_wave=str(wav))
        parts.append((wav, EMOTIONS[line["emotion"]][3]))
    return _concat_parts(parts, work, "narration_f5tts")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script-file", required=True, help="UTF-8 text file with the narration script")
    ap.add_argument("--voice", required=True, help="saved voice name under voices/")
    ap.add_argument("--language", default="auto", choices=["auto", "en", "bn", "hi"])
    ap.add_argument("--emotion-mode", default="auto", choices=["script", "auto"],
                    help="script: follow [emotion] tags; auto: infer emotion per line dynamically")
    ap.add_argument("--engine", default="auto",
                    choices=["auto", "studio", "chatterbox", "f5tts", "xtts", "seedvc", "rvc", "knnvc", "openvoice"],
                    help="auto: Chatterbox -> XTTS -> studio chain; studio: Edge guide + conversion chain")
    ap.add_argument("--quality", default="premium", choices=["preview", "premium"])
    ap.add_argument("--encrypt-output", action="store_true")
    ap.add_argument("--out", default=str(ROOT / "outputs"))
    args = ap.parse_args()
    delivery_speed = _apply_delivery_controls()

    script = Path(args.script_file).read_text(encoding="utf-8")
    lines = parse_script(script, args.emotion_mode)
    if not lines:
        sys.exit("Script is empty.")

    voice_dir = ROOT / "voices" / slugify(args.voice)
    if not (voice_dir / "profile.json").exists():
        sys.exit(f"Voice '{args.voice}' not found. Run the Add Voice workflow first.")
    profile = json.loads((voice_dir / "profile.json").read_text())

    work = ROOT / "work"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    out_dir = Path(args.out); out_dir.mkdir(parents=True, exist_ok=True)

    prepared_voice = prepare_voice(voice_dir, work)
    reference = prepared_voice / "reference.wav"
    if not reference.exists():
        sys.exit("Voice has no reference.wav; re-run Add Voice.")

    if args.engine in ("seedvc", "rvc", "openvoice", "knnvc"):
        chain = ["studio"]
        conv_engine = args.engine
    elif args.engine == "studio":
        chain = ["studio"]; conv_engine = "auto"
    elif args.engine == "auto":
        chain = ["chatterbox", "f5tts", "xtts", "studio"]; conv_engine = "auto"
    else:
        chain = [args.engine, "studio"]; conv_engine = "auto"

    guide = None
    engine_used = None
    engine_fallbacks = []
    converted = None
    for eng in chain:
        try:
            if eng == "f5tts":
                converted = _f5tts(lines, prepared_voice, work, args.quality)
            elif eng == "chatterbox":
                converted = narrate_chatterbox(lines, args.language, reference, work)
            elif eng == "xtts":
                converted = narrate_xtts(lines, args.language, reference, work)
            else:
                guide = build_guide(lines, args.language, work)
                converted, conv_used, conv_fb = convert_voice(
                    guide, prepared_voice, profile, work,
                    engine=conv_engine, quality=args.quality)
                engine_fallbacks += conv_fb
                eng = f"studio:{conv_used}"
            engine_used = eng
            break
        except Exception as e:  # noqa: BLE001 - narration must survive engine failure
            engine_fallbacks.append(f"{eng}: {type(e).__name__}: {e}")
            print(f"Narration engine {eng} failed, trying next. {e}", flush=True)
    if converted is None:
        sys.exit("All narration engines failed: " + " | ".join(engine_fallbacks))

    if guide is None:
        guide = converted  # direct-clone engines: dynamics already performed
    restored = restore_performance(converted, guide, work)
    restored = _apply_speed(restored, work, delivery_speed)
    final = master(restored, work, preset=os.environ.get("MASTER_PRESET", "natural"))

    report = run_quality_gate(final, guide)
    report["engine_requested"] = args.engine
    report["engine_used"] = engine_used
    report["engine_fallbacks"] = engine_fallbacks
    report["lines"] = lines
    report["language"] = args.language
    report["emotion_mode"] = args.emotion_mode
    (out_dir / "narration__quality.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    if not report["pass"]:
        print("WARNING: quality gate issues:", report["issues"], flush=True)

    wav_out = out_dir / f"narration__{slugify(args.voice)}.wav"
    mp3_out = out_dir / f"narration__{slugify(args.voice)}.mp3"
    run(["ffmpeg", "-y", "-v", "error", "-i", str(final), "-ar", "44100", str(wav_out)])
    run(["ffmpeg", "-y", "-v", "error", "-i", str(final), "-codec:a", "libmp3lame", "-q:a", "0", str(mp3_out)])
    if args.encrypt_output:
        for f in (wav_out, mp3_out):
            encrypt_file(f); f.unlink()
        print("Outputs encrypted (.enc).")
    print(f"Done: {wav_out}  {mp3_out}")
    print(json.dumps({k: report[k] for k in ("pass", "issues") if k in report}, indent=2))


if __name__ == "__main__":
    main()
