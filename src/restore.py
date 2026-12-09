"""Performance restore: re-apply the source vocal's loudness envelope and
exact timing onto the converted voice, so every swell, whisper, breath and
held note happens at the same moment with the same intensity."""
from pathlib import Path


def restore_performance(converted: Path, source_vocal: Path, work: Path) -> Path:
    import librosa, soundfile as sf, numpy as np
    src, sr = librosa.load(str(source_vocal), sr=44100, mono=True)
    conv, _ = librosa.load(str(converted), sr=44100, mono=True)
    n = min(len(src), len(conv))
    src, conv = src[:n], conv[:n]

    # Smooth RMS envelopes (50 ms window, 10 ms hop)
    win, hop = int(0.05 * sr), int(0.01 * sr)
    def envelope(y):
        frames = librosa.util.frame(y, frame_length=win, hop_length=hop)
        return np.sqrt((frames ** 2).mean(axis=0) + 1e-9)
    env_src, env_conv = envelope(src), envelope(conv)
    gain = np.clip(env_src / env_conv, 0.4, 2.5)          # gentle, never pumping
    gain = np.convolve(gain, np.ones(9) / 9, mode="same")  # smooth the ride
    gain_full = np.interp(np.arange(n), np.arange(len(gain)) * hop, gain)
    out = conv * gain_full

    # Silence where the original singer is silent (kills converter hiss in gaps)
    gate = np.interp(np.arange(n), np.arange(len(env_src)) * hop,
                     (env_src > 0.004).astype(float))
    gate = np.convolve(gate, np.ones(441) / 441, mode="same")
    out = out * np.clip(gate * 1.2, 0, 1)

    restored = work / "restored.wav"
    sf.write(str(restored), out, sr)
    return restored
