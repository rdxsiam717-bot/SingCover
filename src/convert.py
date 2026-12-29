"""Voice conversion with a multi-engine fallback chain.

Engines:
- seedvc: Seed-VC singing model (44.1 kHz, F0-conditioned) — best for
  singing and zero-shot clones from a short reference.
- rvc: trained RVC model (Applio) — most consistent timbre once a voice
  has enough dataset to train.
- openvoice: OpenVoice V2 tone-colour conversion — strong cross-lingual
  speech realism, preserves the source performance.

engine="auto" tries the best available engine first. Any engine failure
falls through to the next engine in the chain, so one tool breaking never
loses the take. The engine that actually produced the audio is reported.
Conversion is chunked at silence boundaries and crossfaded, so phrasing,
breaths and timing stay exactly where the original singer put them.
"""
import os, subprocess, sys, time
from pathlib import Path


def _run(cmd, cwd=None):
    print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, cwd=cwd, timeout=(int(os.environ.get("RUN_TIMEOUT_SEC", "0")) or None))


def _spans(intervals, max_len: int):
    """Group voiced intervals into (start, end) spans of at most max_len
    samples. Spans keep their original positions, so pauses between lines
    survive conversion; a single interval longer than max_len is hard-split
    (the only case where a boundary can land mid-phrase)."""
    pieces = []
    for s, e in intervals:
        s, e = int(s), int(e)
        while e - s > max_len:
            pieces.append((s, s + max_len)); s += max_len
        pieces.append((s, e))
    spans = []
    for s, e in pieces:
        # Span length counts internal pauses (the chunk file holds the full
        # original slice), so grouping is capped on end - span_start.
        if spans and e - spans[-1][0] <= max_len:
            spans[-1] = (spans[-1][0], e)
        else:
            spans.append((s, e))
    return spans


def _chunks(vocal: Path, work: Path, max_sec: int = 25):
    """Split on silences so no chunk boundary ever cuts a word.

    Returns (paths, spans, total_samples): each chunk file holds the exact
    original slice y[start:end] (internal pauses included), so converted
    chunks can be placed back at their original moments.
    """
    import librosa, soundfile as sf
    y, sr = librosa.load(str(vocal), sr=44100, mono=True)
    intervals = librosa.effects.split(y, top_db=35)
    spans = _spans(intervals, max_sec * sr)
    paths = []
    for i, (s, e) in enumerate(spans):
        p = work / f"chunk_{i:03d}.wav"; sf.write(str(p), y[s:e], sr); paths.append(p)
    return paths, spans, len(y)


def _place(parts, spans, total_samples: int, work: Path) -> Path:
    """Place converted chunks back at their original sample offsets.

    The output is exactly as long as the source vocal: every converted
    phrase lands at the moment the original singer sang it, and the pauses
    between lines stay silent instead of being squeezed out. Each chunk is
    trimmed or zero-padded to its span length (converter output can differ
    by a few vocoder frames) and edge-faded to avoid clicks.
    """
    import soundfile as sf, numpy as np
    sr = 44100; fade = int(0.01 * sr)
    out = np.zeros(total_samples)
    for p, (s, e) in zip(parts, spans):
        y, _ = sf.read(str(p))
        if y.ndim > 1:
            y = y.mean(axis=1)
        seg = np.zeros(e - s)
        n = min(len(y), e - s); seg[:n] = y[:n]
        if len(seg) > 2 * fade:
            seg[:fade] *= np.linspace(0, 1, fade)
            seg[-fade:] *= np.linspace(1, 0, fade)
        out[s:e] = seg
    joined = work / "converted.wav"; sf.write(str(joined), out, sr)
    return joined


def _seedvc(vocal: Path, reference: Path, work: Path, pitch_shift: int, quality: str) -> Path:
    repo = work / "seed-vc"
    if not repo.exists():
        _run(["git", "clone", "--depth", "1", "https://github.com/Plachtaa/seed-vc.git", str(repo)])
        _run([sys.executable, "-m", "pip", "install", "-q", "-r", str(repo / "requirements.txt")])
        # Seed-VC's pins can downgrade numpy and break librosa (numpy.rec);
        # restore a compatible numpy after its install.
        _run([sys.executable, "-m", "pip", "install", "-q", "numpy>=1.26,<2.3"])
    steps = "40" if quality == "premium" else "20"
    chunks, spans, total_samples = _chunks(vocal, work)
    deadline = time.time() + int(os.environ.get("SEEDVC_DEADLINE_SEC", "2700"))
    outs = []
    for chunk in chunks:
        if time.time() > deadline:
            raise RuntimeError("Seed-VC exceeded its time budget on this runner; "
                               "falling back to a faster engine")
        out_dir = work / f"sv_{chunk.stem}"; out_dir.mkdir(exist_ok=True)
        _run([sys.executable, str(repo / "inference.py"),
              "--source", str(chunk), "--target", str(reference),
              "--output", str(out_dir),
              "--diffusion-steps", steps, "--inference-cfg-rate", "0.7",
              "--f0-condition", "True", "--auto-f0-adjust", "False",
              "--semi-tone-shift", str(pitch_shift)])
        got = sorted(out_dir.glob("*.wav"))
        if not got:
            raise RuntimeError(f"Seed-VC produced nothing for {chunk}")
        outs.append(got[0])
    return _place(outs, spans, total_samples, work)


def _rvc(vocal: Path, voice_dir: Path, work: Path, pitch_shift: int) -> Path:
    # Real Applio CLI (docs.applio.org/reference/cli): python core.py infer
    model = voice_dir / "rvc" / "model.pth"
    index = voice_dir / "rvc" / "added.index"
    out = work / "converted_rvc.wav"
    applio = Path(os.environ.get("APPLIO_DIR", "Applio"))
    core = applio / "core.py"
    py = applio / ".venv" / "bin" / "python"
    if not core.exists():
        raise RuntimeError("Applio not installed; the Convert workflow installs it when an RVC model exists")
    _run([str(py if py.exists() else sys.executable), str(core), "infer",
          "--input-path", str(vocal.resolve()), "--output-path", str(out.resolve()),
          "--pth-path", str(model.resolve()),
          "--index-path", str(index.resolve()) if index.exists() else "",
          "--pitch", str(pitch_shift), "--f0-method", "rmvpe",
          "--index-rate", os.environ.get("RVC_INDEX_RATE", "0.75"), "--protect", os.environ.get("RVC_PROTECT", "0.33")],
         cwd=str(applio))
    if not out.exists():
        raise RuntimeError("Applio RVC produced no output")
    return out


def _openvoice(vocal: Path, reference: Path, work: Path, pitch_shift: int) -> Path:
    """OpenVoice V2 tone-colour conversion (chunked like Seed-VC).

    Speaker embeddings come from ToneColorConverter.extract_se, which needs
    only mel extraction — no Silero VAD, no whisper, no torch.hub — so it
    runs reliably on CPU runners.
    """
    import inspect
    import torch
    from openvoice.api import ToneColorConverter
    ckpt_dir = Path(os.environ.get("OPENVOICE_DIR", "checkpoints_v2"))
    device = "cuda" if torch.cuda.is_available() else "cpu"
    converter = ToneColorConverter(str(ckpt_dir / "converter" / "config.json"), device=device)
    converter.load_ckpt(str(ckpt_dir / "converter" / "checkpoint.pth"))
    # Average the target embedding over several short segments of the
    # reference: a singing reference carries vibrato and melody, and the
    # averaged embedding holds the singer's timbre far more precisely.
    import soundfile as sf
    audio, sr = sf.read(str(reference), always_2d=False)
    if getattr(audio, "ndim", 1) > 1:
        audio = audio.mean(axis=1)
    seg_len = sr * 5
    seg_paths = []
    for i in range(0, max(len(audio), 1), seg_len):
        seg = audio[i:i + seg_len]
        if len(seg) < sr:  # skip fragments under 1 s
            continue
        sp = work / f"refseg_{len(seg_paths):02d}.wav"
        sf.write(str(sp), seg, sr)
        seg_paths.append(str(sp))
    target_se = converter.extract_se(seg_paths or [str(reference)])
    print(f"OpenVoice target embedding ready ({len(seg_paths)} segments)", flush=True)
    chunks, spans, total = _chunks(vocal, work)
    parts = []
    sig = inspect.signature(converter.convert)
    for i, chunk in enumerate(chunks):
        src_se = converter.extract_se([str(chunk)])
        out = work / f"ov_{i:03d}.wav"
        kwargs = {}
        if "tau" in sig.parameters:
            kwargs["tau"] = float(os.environ.get("OPENVOICE_TAU", "0.35"))  # stronger target timbre
        if "message" in sig.parameters:
            kwargs["message"] = "@SingCover"
        converter.convert(str(chunk), src_se, target_se, str(out), **kwargs)
        if pitch_shift:
            shifted = work / f"ov_{i:03d}_p.wav"
            _run(["ffmpeg", "-y", "-v", "error", "-i", str(out),
                  "-af", f"rubberband=pitch={2 ** (pitch_shift / 12):.5f}", str(shifted)])
            out = shifted
        parts.append(out)
        print(f"OpenVoice chunk {i+1}/{len(chunks)} done", flush=True)
    return _place(parts, spans, total, work)


def _yin_median_f0(path: Path) -> float:
    """Median fundamental frequency (Hz) of voiced frames; 0 if none."""
    try:
        import librosa
        import numpy as np
        y, sr = librosa.load(str(path), sr=22050, mono=True)
        f0 = librosa.yin(y, fmin=60, fmax=400, sr=sr)
        voiced = f0[(f0 > 60) & (f0 < 400)]
        return float(np.median(voiced)) if len(voiced) else 0.0
    except Exception as e:  # noqa: BLE001
        print(f"F0 measurement skipped: {e}", flush=True)
        return 0.0


def _autocorr_median_f0(path): import librosa, numpy as np; y, sr = librosa.load(str(path), sr=22050, mono=True); fr = librosa.util.frame(y, frame_length=2048, hop_length=512).T; rms = np.sqrt(np.mean(fr ** 2, axis=1)); fr = fr[rms > max(0.01, float(np.median(rms)) * 0.5)]; fr = fr if len(fr) else np.zeros((1, 2048)); spec = np.fft.rfft(fr * np.hanning(2048), n=4096, axis=1); ac = np.fft.irfft(spec * np.conj(spec), axis=1)[:, :2048]; ac = ac / (ac[:, [0]] + 1e-9); lo, hi = int(sr / 400), int(sr / 60); lags = lo + np.argmax(ac[:, lo:hi], axis=1); clarity = np.max(ac[:, lo:hi], axis=1); f0 = sr / lags[clarity > 0.35]; return float(np.median(f0)) if len(f0) >= 5 else 0.0
def _pyin_median_f0(path): import librosa, numpy as np; y, sr = librosa.load(str(path), sr=22050, mono=True); f0, voiced, _prob = librosa.pyin(y, fmin=60, fmax=400, sr=sr); vals = f0[voiced] if f0 is not None else []; vals = vals[np.isfinite(vals)]; return float(np.median(vals)) if len(vals) >= 5 else 0.0
def median_f0(path: Path) -> float: return _pyin_median_f0(path) or _autocorr_median_f0(path) or _yin_median_f0(path)
def _pitch_match(converted: Path, source: Path, work: Path, target_f0_hz=None) -> Path:
    """Shift converted audio back to the source performance's pitch register.

    Tone transfer from a singing reference pulls speech pitch upward; this
    restores the natural speaking register while keeping the timbre.
    """
    import math
    src_f0 = float(target_f0_hz) if target_f0_hz else median_f0(source)
    conv_f0 = raw_conv_f0 = median_f0(converted)
    if not src_f0 or not conv_f0:
        return converted
    while not target_f0_hz and conv_f0 > src_f0 * 1.8:
        conv_f0 /= 2.0
    while not target_f0_hz and conv_f0 < src_f0 / 1.8:
        conv_f0 *= 2.0
    semis = 12 * math.log2(src_f0 / conv_f0)
    semis = max(-8.0, min(2.0, semis)) if target_f0_hz else max(-12.0, min(12.0, semis)); floor_semis = 12 * math.log2(150.0 / raw_conv_f0); semis = semis if target_f0_hz else (max(semis, floor_semis) if raw_conv_f0 * (2 ** (semis / 12)) < 150.0 else semis); final_f0 = raw_conv_f0 * (2 ** (semis / 12))  # 150 Hz speech floor: never pitch-collapse (round 3 Hindi hit ~106 Hz)
    print(f"Pitch {'register (speech target)' if target_f0_hz else 'match'}: {'target' if target_f0_hz else 'source'} F0 {src_f0:.1f} Hz, converted F0 {raw_conv_f0:.1f} Hz (register-normalised {conv_f0:.1f} Hz), shift applied {semis:+.2f} semitones, final F0 {final_f0:.1f} Hz (floor 150 Hz)", flush=True)
    if abs(semis) < (0.25 if target_f0_hz else 0.5) and (target_f0_hz or raw_conv_f0 >= 150.0): print(f"Pitch register: before {raw_conv_f0:.1f}Hz shift +0.00 semitones after {raw_conv_f0:.1f}Hz", flush=True) if target_f0_hz else None; return converted
    out = work / "converted_pitchmatched.wav"
    _run(["ffmpeg", "-y", "-v", "error", "-i", str(converted),
          "-af", f"rubberband=pitch={2 ** (semis / 12):.5f}", str(out)])
    return out


def _knnvc(vocal: Path, reference: Path, work: Path, pitch_shift: int) -> Path:
    """kNN-VC: WavLM k-nearest-neighbour voice conversion.

    Strong identity transfer with natural prosody; runs on CPU in
    reasonable time for short and medium takes.
    """
    import torch
    try:
        import soundfile as _sf
        import torchaudio as _ta
        def _sf_load(uri, *args, **kwargs):
            data, sr = _sf.read(str(uri), dtype="float32", always_2d=True)
            return torch.from_numpy(data.T.copy()), sr
        _ta.load = _sf_load
    except Exception as _e:
        print(f"kNN-VC soundfile loader patch skipped: {_e}", flush=True)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    knn_vc = torch.hub.load("bshall/knn-vc", "knn_vc", trust_repo=True,
                            pretrained=True, device=device)
    query_seq = knn_vc.get_features(str(vocal))
    matching_set = knn_vc.get_matching_set([str(reference)])
    out = work / "knnvc_out.wav"
    _res = knn_vc.match(query_seq, matching_set, topk=int(os.environ.get("KNN_TOPK", "4"))); _wav = _res[0] if isinstance(_res, (tuple, list)) else _res; import soundfile as _sf; _sf.write(str(out), _wav.cpu().numpy() if _wav.dim() == 1 else _wav.cpu().numpy().T, 16000)
    if pitch_shift:
        shifted = work / "knnvc_out_p.wav"
        _run(["ffmpeg", "-y", "-v", "error", "-i", str(out),
              "-af", f"rubberband=pitch={2 ** (pitch_shift / 12):.5f}", str(shifted)])
        out = shifted
    return out


def _gpu_available() -> bool:
    try:
        import torch
        return bool(torch.cuda.is_available())
    except Exception:
        return False


# On CPU runners Seed-VC diffusion is far too slow for long takes
# (measured ~334 s/step on GitHub's free CPU), so the fast engines lead
# and Seed-VC becomes the last resort. On GPU, Seed-VC leads for singing.
ENGINE_CHAIN = ["rvc", "knnvc", "seedvc", "openvoice"] if _gpu_available() else ["rvc", "knnvc", "openvoice", "seedvc"]


def engine_available(engine: str):
    """(ok, reason) without running the engine. Used to fail fast."""
    try:
        if engine == "knnvc":
            import torch  # noqa: F401
        if engine == "openvoice":
            from openvoice.api import ToneColorConverter  # noqa: F401
        elif engine == "seedvc":
            import torch  # noqa: F401
        elif engine == "rvc":
            pass
        return True, ""
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"


def _try_engine(engine, vocal, voice_dir, work, pitch_shift, quality):
    if engine == "rvc":
        if not (voice_dir / "rvc" / "model.pth").exists():
            raise RuntimeError("No trained RVC model for this voice yet")
        return _rvc(vocal, voice_dir, work, pitch_shift)
    reference = voice_dir / "reference.wav"
    if not reference.exists():
        raise RuntimeError("Voice has no reference.wav; re-run Add Voice")
    if engine == "knnvc":
        return _knnvc(vocal, reference, work, pitch_shift)
    if engine == "seedvc":
        return _seedvc(vocal, reference, work, pitch_shift, quality)
    if engine == "openvoice":
        return _openvoice(vocal, reference, work, pitch_shift)
    raise RuntimeError(f"Unknown engine {engine}")


def convert_voice(vocal: Path, voice_dir: Path, profile: dict, work: Path,
                  engine: str = "auto", pitch_shift: int = 0, quality: str = "premium", speech_register: bool = False):
    """Convert with the chosen engine; fall back through the chain on failure.

    Returns (output_path, engine_used, fallbacks) where fallbacks lists
    "engine: error" for each engine that failed before the successful one.
    """
    has_rvc = (voice_dir / "rvc" / "model.pth").exists()
    if engine == "auto":
        chain = [e for e in ENGINE_CHAIN if e != "rvc" or has_rvc]
        best = profile.get("best_engine")
        if best in chain:
            chain = [best] + [e for e in chain if e != best]
    else:
        fast = [e for e in ENGINE_CHAIN if e in ("rvc", "knnvc", "openvoice") and e != engine and (e != "rvc" or has_rvc)]
        chain = [engine] + fast
        if engine == "seedvc":
            chain = ["seedvc"] + fast
    fallbacks = []
    for eng in chain:
        try:
            out = _try_engine(eng, vocal, voice_dir, work, pitch_shift, quality)
            if fallbacks:
                print(f"Engine fallback: {eng} succeeded after {fallbacks}", flush=True)
            if os.environ.get("PITCH_MATCH", "1") == "1":
                try:
                    out = _pitch_match(out, vocal, work, target_f0_hz=float(os.environ.get("SPEECH_TARGET_F0_HZ", "142")) if speech_register else None)
                except Exception as e:  # noqa: BLE001
                    print(f"Pitch match skipped: {e}", flush=True)
            return out, eng, fallbacks
        except Exception as e:  # noqa: BLE001 - chain must survive any engine failure
            fallbacks.append(f"{eng}: {type(e).__name__}: {e}")
            print(f"Engine {eng} failed, trying next. {e}", flush=True)
    raise RuntimeError("All conversion engines failed: " + " | ".join(fallbacks))
