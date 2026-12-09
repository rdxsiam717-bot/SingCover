"""Mastering: de-ess, presence EQ, loudness to -14 LUFS, true-peak ceiling."""
import subprocess
from pathlib import Path


def master(vocal: Path, work: Path) -> Path:
    out = work / "mastered.wav"
    chain = (
        "highpass=f=65,"
        "equalizer=f=250:t=q:w=1:g=-1.5,"      # reduce mud
        "equalizer=f=3500:t=q:w=1.2:g=1.2,"    # presence, human closeness
        "equalizer=f=9000:t=q:w=1.5:g=-2,"     # tame sibilance harshness
        "acompressor=threshold=-18dB:ratio=2.5:attack=8:release=120,"
        "loudnorm=I=-14:TP=-1:LRA=9"
    )
    print("+ ffmpeg mastering", flush=True)
    subprocess.run(["ffmpeg", "-y", "-i", str(vocal), "-af", chain,
                    "-ar", "44100", "-ac", "2", str(out)], check=True)
    return out
