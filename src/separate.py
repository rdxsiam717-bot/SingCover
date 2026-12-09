"""Vocal separation: BS-RoFormer via audio-separator, HT-Demucs FT ensemble at premium."""
import subprocess
from pathlib import Path


def _run(cmd):
    print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run([str(c) for c in cmd], check=True)


def separate_vocals(song_wav: Path, work: Path, quality: str = "premium") -> Path:
    sep_dir = work / "separated"; sep_dir.mkdir(exist_ok=True)
    # Primary: BS-RoFormer (best public vocal SDR), via python-audio-separator
    _run(["audio-separator", str(song_wav),
          "--model_filename", "model_bs_roformer_ep_317_sdr_12.9755.ckpt",
          "--output_dir", str(sep_dir), "--output_format", "WAV",
          "--single_stem", "Vocals"])
    vocals = sorted(sep_dir.glob("*Vocals*.wav"))
    if not vocals:
        raise RuntimeError("Separation produced no vocal stem")
    primary = vocals[0]

    if quality != "premium":
        return primary

    # Premium: second opinion from HT-Demucs FT, averaged with the primary.
    # Ensembling two separators cancels each model's characteristic bleed.
    demucs_dir = work / "demucs"; demucs_dir.mkdir(exist_ok=True)
    _run(["python", "-m", "demucs", "-n", "htdemucs_ft", "--two-stems=vocals",
          "-o", str(demucs_dir), str(song_wav)])
    dv = sorted(demucs_dir.rglob("vocals.wav"))
    if not dv:
        return primary
    ensembled = work / "vocals_ensemble.wav"
    _run(["ffmpeg", "-y", "-i", str(primary), "-i", str(dv[0]),
          "-filter_complex", "[0:a][1:a]amix=inputs=2:weights=0.65 0.35:normalize=0",
          "-ar", "44100", str(ensembled)])
    return ensembled
