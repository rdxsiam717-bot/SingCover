"""Vocal cleanup: denoise + de-reverb (RoFormer restoration models), gentle gating."""
import subprocess
from pathlib import Path


def _run(cmd):
    print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run([str(c) for c in cmd], check=True)


def clean_vocal(vocal: Path, work: Path, light: bool = False) -> Path:
    """light=True skips the RoFormer denoise/de-reverb passes (clean inputs)."""
    cur = vocal
    # Denoise, then de-reverb: removes separation hiss and room smear so the
    # converter hears a dry, close vocal (its ideal input).
    models = [] if light else ["denoise_mel_band_roformer_aufr33_sdr_27.9959.ckpt",
                               "dereverb_mel_band_roformer_anvuew_sdr_19.1729.ckpt"]
    for model in models:
        out_dir = work / f"clean_{model[:8]}"; out_dir.mkdir(exist_ok=True)
        try:
            _run(["audio-separator", str(cur), "--model_filename", model,
                  "--output_dir", str(out_dir), "--output_format", "WAV"])
            got = sorted(out_dir.glob("*.wav"))
            if got:
                cur = got[0]
        except subprocess.CalledProcessError:
            print(f"cleanup model {model} unavailable, continuing", flush=True)

    # High-pass rumble, tame harshness, mono-safe, level-normalise for conversion
    cleaned = work / "vocal_clean.wav"
    _run(["ffmpeg", "-y", "-i", str(cur),
          "-af", "highpass=f=70,lowpass=f=16000,loudnorm=I=-18:TP=-2:LRA=11",
          "-ar", "44100", "-ac", "1", str(cleaned)])
    return cleaned
