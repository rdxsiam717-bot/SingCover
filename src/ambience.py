"""Natural ambience beds, generated procedurally (no copyrighted samples).

Each bed is synthesised from filtered noise with slow movement, looped to the
song length, faded in/out, and sidechain-ducked so it breathes under the
voice instead of competing with it.
"""
import subprocess
from pathlib import Path

_RECIPES = {
    # filtered noise character per scene
    "rain":      "anoisesrc=color=pink:amplitude=0.5,lowpass=f=4200,highpass=f=300",
    "ocean":     "anoisesrc=color=brown:amplitude=0.7,lowpass=f=900,tremolo=f=0.08:d=0.7",
    "forest":    "anoisesrc=color=pink:amplitude=0.35,bandpass=f=1800:w=900,tremolo=f=0.15:d=0.4",
    "night":     "anoisesrc=color=pink:amplitude=0.2,lowpass=f=1600,tremolo=f=0.05:d=0.3",
    "fireplace": "anoisesrc=color=brown:amplitude=0.5,lowpass=f=700,highpass=f=120",
}


def _duration(path: Path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)])
    return float(out.strip())


def mix_ambience(vocal: Path, work: Path, kind: str = "rain",
                 custom_file=None, level_db: float = -30.0) -> Path:
    dur = _duration(vocal)
    bed = work / "ambience_bed.wav"
    if kind == "custom":
        if not custom_file:
            raise ValueError("custom ambience needs --ambience-file")
        subprocess.run(["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(custom_file),
                        "-t", str(dur), "-af", f"volume={level_db}dB,afade=t=in:d=2,afade=t=out:st={max(dur-3,0)}:d=3",
                        "-ar", "44100", "-ac", "2", str(bed)], check=True)
    else:
        recipe = _RECIPES[kind]
        subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"{recipe},atrim=0:{dur}",
                        "-af", f"volume={level_db}dB,afade=t=in:d=2,afade=t=out:st={max(dur-3,0)}:d=3",
                        "-ar", "44100", "-ac", "2", str(bed)], check=True)

    out = work / "with_ambience.wav"
    # Sidechain duck: ambience dips ~4 dB whenever the voice is present
    fc = ("[1:a][0:a]sidechaincompress=threshold=0.02:ratio=3:attack=50:release=400[ducked];"
          "[0:a][ducked]amix=inputs=2:normalize=0,alimiter=limit=0.89")
    subprocess.run(["ffmpeg", "-y", "-i", str(vocal), "-i", str(bed),
                    "-filter_complex", fc, "-ar", "44100", str(out)], check=True)
    return out
