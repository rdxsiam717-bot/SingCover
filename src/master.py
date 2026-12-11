"""Mastering: de-ess, presence EQ, loudness to -14 LUFS, true-peak ceiling."""
import subprocess
from pathlib import Path


PRESETS = {
    "natural":   "highpass=f=70,equalizer=f=250:width_type=o:width=1:g=-1.5,equalizer=f=3500:width_type=o:width=1:g=1.2",
    "broadcast": "highpass=f=85,equalizer=f=200:width_type=o:width=1:g=-2,equalizer=f=3000:width_type=o:width=1:g=2,equalizer=f=8000:width_type=o:width=1:g=1.5,acompressor=threshold=-18dB:ratio=3:attack=5:release=120",
    "warm":      "highpass=f=60,equalizer=f=180:width_type=o:width=1:g=1.5,equalizer=f=6000:width_type=o:width=1:g=-1.5,acompressor=threshold=-20dB:ratio=2:attack=10:release=200",
    "bright":    "highpass=f=75,equalizer=f=4000:width_type=o:width=1:g=2.5,equalizer=f=10000:width_type=o:width=1:g=2,acompressor=threshold=-18dB:ratio=2.5:attack=5:release=120",
}


def master(vocal: Path, work: Path, preset: str = "natural") -> Path:
    out = work / "mastered.wav"
    eq = PRESETS.get(preset, PRESETS["natural"])
    chain = eq + ",loudnorm=I=-14:TP=-1:LRA=9"
    print(f"Mastering preset: {preset}", flush=True)
    print("+ ffmpeg mastering", flush=True)
    subprocess.run(["ffmpeg", "-y", "-i", str(vocal), "-af", chain,
                    "-ar", "44100", "-ac", "2", str(out)], check=True)
    return out
