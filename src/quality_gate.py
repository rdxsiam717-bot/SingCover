"""Quality gate: objective checks before delivery.

- no clipping, sane loudness, near-identical duration to the source vocal
- pitch-contour correlation between source and converted voice
  (proves the melody/performance survived the conversion)
"""
from pathlib import Path


def run_quality_gate(final: Path, source_vocal: Path) -> dict:
    import librosa, numpy as np
    y, sr = librosa.load(str(final), sr=44100, mono=True)
    s, _ = librosa.load(str(source_vocal), sr=44100, mono=True)
    issues = []

    peak = float(np.abs(y).max()) if len(y) else 0.0
    if peak >= 0.999:
        issues.append(f"clipping detected (peak {peak:.3f})")
    rms = float(np.sqrt((y ** 2).mean())) if len(y) else 0.0
    if rms < 0.01:
        issues.append("output is near-silent")
    dur_diff = abs(len(y) - len(s)) / sr
    if dur_diff > 1.5:
        issues.append(f"duration drift {dur_diff:.2f}s vs source vocal")

    def contour(x):
        f0 = librosa.yin(x, fmin=60, fmax=900, sr=sr, frame_length=2048)
        return np.log2(np.maximum(f0, 1e-6))
    try:
        c_src, c_out = contour(s), contour(y)
        m = min(len(c_src), len(c_out))
        corr = float(np.corrcoef(c_src[:m], c_out[:m])[0, 1])
        if corr < 0.75:
            issues.append(f"pitch contour correlation low ({corr:.2f}); performance may have drifted")
    except Exception as e:  # pragma: no cover
        corr = None
        issues.append(f"pitch check failed: {e}")

    return {"pass": not issues, "issues": issues,
            "peak": round(peak, 4), "rms": round(rms, 4),
            "duration_seconds": round(len(y) / sr, 2),
            "pitch_contour_correlation": None if corr is None else round(corr, 3)}
