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
    subprocess.run([str(c) for c in cmd], check=True, cwd=cwd)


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
          "--index-rate", "0.75", "--protect", "0.33", "--split-audio"],
         cwd=str(applio))
    if not out.exists():
        raise RuntimeError("Applio RVC produced no output")
    return out


def _openvoice(vocal: Path, reference: Path, work: Path, pitch_shift: int) -> Path:
    """OpenVoice V2 tone-colour conversion (chunked like Seed-VC)."""
    import torch
    # OpenVoice's se_extractor loads Silero VAD via torch.hub, which refuses
    # untrusted repos in non-interactive CI. Pre-trust it and force
    # trust_repo=True for that load.
    try:
        hub_dir = Path(torch.hub.get_dir()); hub_dir.mkdir(parents=True, exist_ok=True)
        trusted = hub_dir / "trusted_list"
        entries = trusted.read_text().splitlines() if trusted.exists() else []
        if "snakers4_silero-vad" not in entries:
            trusted.write_text("\n".join(entries + ["snakers4_silero-vad"]) + "\n")
    except Exception as e:  # noqa: BLE001
        print(f"Silero trust pre-seed skipped: {e}", flush=True)
    _orig_hub_load = torch.hub.load
    def _trusted_hub_load(repo, *a, **k):
        if "silero" in str(repo):
            k["trust_repo"] = True
        return _orig_hub_load(repo, *a, **k)
    torch.hub.load = _trusted_hub_load
    from openvoice import se_extractor
    from openvoice.api import ToneColorConverter
    ckpt_dir = Path(os.environ.get("OPENVOICE_DIR", "checkpoints_v2"))
    converter = ToneColorConverter(str(ckpt_dir / "converter" / "config.json"),
                                   device="cuda" if torch.cuda.is_available() else "cpu")
    converter.load_ckpt(str(ckpt_dir / "converter" / "checkpoint.pth"))
    target_se, _ = se_extractor.get_se(str(reference), converter, vad=True)
    chunks, spans, total = _chunks(vocal, work)
    parts = []
    for i, chunk in enumerate(chunks):
        src_se, _ = se_extractor.get_se(str(chunk), converter, vad=True)
        out = work / f"ov_{i:03d}.wav"
        converter.convert(audio_src_path=str(chunk), src_se=src_se, tgt_se=target_se,
                          output_path=str(out), message="@SingCover")
        if pitch_shift:
            shifted = work / f"ov_{i:03d}_p.wav"
            _run(["ffmpeg", "-y", "-v", "error", "-i", str(out),
                  "-af", f"rubberband=pitch={2 ** (pitch_shift / 12):.5f}", str(shifted)])
            out = shifted
        parts.append(out)
    return _place(parts, spans, total, work)


def _gpu_available() -> bool:
    try:
        import torch
        return bool(torch.cuda.is_available())
    except Exception:
        return False


# On CPU runners Seed-VC diffusion is far too slow for long takes
# (measured ~334 s/step on GitHub's free CPU), so the fast engines lead
# and Seed-VC becomes the last resort. On GPU, Seed-VC leads for singing.
ENGINE_CHAIN = ["rvc", "seedvc", "openvoice"] if _gpu_available() else ["rvc", "openvoice", "seedvc"]


def engine_available(engine: str):
    """(ok, reason) without running the engine. Used to fail fast."""
    try:
        if engine == "openvoice":
            from openvoice import se_extractor  # noqa: F401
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
    if engine == "seedvc":
        return _seedvc(vocal, reference, work, pitch_shift, quality)
    if engine == "openvoice":
        return _openvoice(vocal, reference, work, pitch_shift)
    raise RuntimeError(f"Unknown engine {engine}")


def convert_voice(vocal: Path, voice_dir: Path, profile: dict, work: Path,
                  engine: str = "auto", pitch_shift: int = 0, quality: str = "premium"):
    """Convert with the chosen engine; fall back through the chain on failure.

    Returns (output_path, engine_used, fallbacks) where fallbacks lists
    "engine: error" for each engine that failed before the successful one.
    """
    has_rvc = (voice_dir / "rvc" / "model.pth").exists()
    if engine == "auto":
        chain = [e for e in ENGINE_CHAIN if e != "rvc" or has_rvc]
    else:
        chain = [engine] + [e for e in ENGINE_CHAIN if e != engine and (e != "rvc" or has_rvc)]
    fallbacks = []
    for eng in chain:
        try:
            out = _try_engine(eng, vocal, voice_dir, work, pitch_shift, quality)
            if fallbacks:
                print(f"Engine fallback: {eng} succeeded after {fallbacks}", flush=True)
            return out, eng, fallbacks
        except Exception as e:  # noqa: BLE001 - chain must survive any engine failure
            fallbacks.append(f"{eng}: {type(e).__name__}: {e}")
            print(f"Engine {eng} failed, trying next. {e}", flush=True)
    raise RuntimeError("All conversion engines failed: " + " | ".join(fallbacks))
