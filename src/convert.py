"""Voice conversion.

Seed-VC singing model (44.1 kHz, F0-conditioned, BigVGAN vocoder) for
zero-shot voices; RVC (Applio) when a trained model exists for the voice.
Conversion is chunked at silence boundaries and crossfaded, so phrasing,
breaths and timing stay exactly where the original singer put them.
"""
import os, subprocess, sys
from pathlib import Path


def _run(cmd, cwd=None):
    print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, cwd=cwd)


def _chunks(vocal: Path, work: Path, max_sec: int = 25):
    """Split on silences so no chunk boundary ever cuts a word."""
    import librosa, soundfile as sf, numpy as np
    y, sr = librosa.load(str(vocal), sr=44100, mono=True)
    intervals = librosa.effects.split(y, top_db=35)
    chunks, cur, cur_len = [], [], 0
    for s, e in intervals:
        seg = y[s:e]
        if cur_len + len(seg) > max_sec * sr and cur:
            chunks.append(np.concatenate(cur)); cur, cur_len = [], 0
        cur.append(seg); cur_len += len(seg)
    if cur:
        chunks.append(np.concatenate(cur))
    paths = []
    for i, c in enumerate(chunks):
        p = work / f"chunk_{i:03d}.wav"; sf.write(str(p), c, sr); paths.append(p)
    return paths


def _join(parts, work: Path) -> Path:
    """Crossfade-join converted chunks (30 ms) to avoid clicks."""
    import soundfile as sf, numpy as np
    sr = 44100; xf = int(0.03 * sr); out = None
    for p in parts:
        y, _ = sf.read(str(p))
        if y.ndim > 1:
            y = y.mean(axis=1)
        if out is None:
            out = y; continue
        fade = np.linspace(0, 1, xf)
        out[-xf:] = out[-xf:] * (1 - fade) + y[:xf] * fade
        out = np.concatenate([out, y[xf:]])
    joined = work / "converted.wav"; sf.write(str(joined), out, sr)
    return joined


def _seedvc(vocal: Path, reference: Path, work: Path, pitch_shift: int, quality: str) -> Path:
    repo = work / "seed-vc"
    if not repo.exists():
        _run(["git", "clone", "--depth", "1", "https://github.com/Plachtaa/seed-vc.git", str(repo)])
        _run([sys.executable, "-m", "pip", "install", "-q", "-r", str(repo / "requirements.txt")])
    steps = "40" if quality == "premium" else "20"
    outs = []
    for chunk in _chunks(vocal, work):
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
    return _join(outs, work)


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


def convert_voice(vocal: Path, voice_dir: Path, profile: dict, work: Path,
                  engine: str = "auto", pitch_shift: int = 0, quality: str = "premium") -> Path:
    has_rvc = (voice_dir / "rvc" / "model.pth").exists()
    if engine == "auto":
        engine = "rvc" if has_rvc else "seedvc"
    if engine == "rvc":
        if not has_rvc:
            raise RuntimeError("No trained RVC model for this voice yet")
        return _rvc(vocal, voice_dir, work, pitch_shift)
    reference = voice_dir / "reference.wav"
    if not reference.exists():
        raise RuntimeError("Voice has no reference.wav; re-run Add Voice")
    return _seedvc(vocal, reference, work, pitch_shift, quality)
