#!/usr/bin/env python3
"""Measure how precisely a voice matches its reference.

Computes OpenVoice speaker embeddings for the voice's reference and for a
candidate audio file (demo or converted sample) and prints their cosine
similarity. 1.0 is identical timbre; the studio treats >= 0.80 as a
precise match.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def voices_root() -> Path:
    """Owner voices live in voices/; hosted tenants in tenants/<id>/voices/."""
    import os
    tid = os.environ.get("TENANT_ID", "").strip()
    if os.environ.get("TENANT_MODE") == "hosted" and tid:
        return ROOT / "tenants" / tid / "voices"
    return ROOT / "voices"
sys.path.insert(0, str(ROOT / "src"))


def embed(converter, path: Path, work: Path):
    import soundfile as sf
    audio, sr = sf.read(str(path), always_2d=False)
    if getattr(audio, "ndim", 1) > 1:
        audio = audio.mean(axis=1)
    seg_len = sr * 5
    paths = []
    for i in range(0, max(len(audio), 1), seg_len):
        seg = audio[i:i + seg_len]
        if len(seg) < sr:
            continue
        p = work / f"simseg_{path.stem}_{len(paths):02d}.wav"
        sf.write(str(p), seg, sr)
        paths.append(str(p))
    return converter.extract_se(paths or [str(path)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice", required=True, help="voice slug (reference owner)")
    ap.add_argument("--candidate", required=True, help="audio file to compare")
    ap.add_argument("--threshold", type=float, default=0.80)
    args = ap.parse_args()

    import torch
    from openvoice.api import ToneColorConverter
    ckpt_dir = Path("checkpoints_v2")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    converter = ToneColorConverter(str(ckpt_dir / "converter" / "config.json"), device=device)
    converter.load_ckpt(str(ckpt_dir / "converter" / "checkpoint.pth"))

    work = ROOT / "work_sim"
    work.mkdir(exist_ok=True)
    ref = voices_root() / args.voice / "reference.wav"
    ref_se = embed(converter, ref, work)
    cand_se = embed(converter, Path(args.candidate), work)
    from convert import median_f0
    ref_f0 = median_f0(ref)
    cand_f0 = median_f0(Path(args.candidate))
    ratio = (cand_f0 / ref_f0) if ref_f0 and cand_f0 else 0.0
    print(f"F0 reference {ref_f0:.0f} Hz, candidate {cand_f0:.0f} Hz, ratio {ratio:.2f}", flush=True)
    cos = float(torch.nn.functional.cosine_similarity(
        ref_se.flatten().float(), cand_se.flatten().float(), dim=0))
    verdict = "PRECISE MATCH" if cos >= args.threshold else "BELOW THRESHOLD"
    print(f"SIMILARITY {args.voice} vs {args.candidate}: {cos:.4f} (threshold {args.threshold}) -> {verdict}", flush=True)
    out = {"voice": args.voice, "candidate": args.candidate,
           "reference_f0_hz": round(ref_f0, 1), "candidate_f0_hz": round(cand_f0, 1),
           "f0_ratio": round(ratio, 3),
           "cosine_similarity": round(cos, 4), "threshold": args.threshold,
           "precise": cos >= args.threshold}
    (work / "similarity.json").write_text(json.dumps(out, indent=2))
    sys.exit(0 if cos >= args.threshold else 2)


if __name__ == "__main__":
    main()
