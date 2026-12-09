# Voices: recording, training, and quality

## Recording your voice sample

- Quiet room, phone 20–30 cm from your mouth, no music, no echo.
- **Seed-VC (instant):** 30–60 seconds of natural speech or singing.
  Singing samples clone singing best; include some high and low notes.
- **RVC (premium identity):** 10–30 minutes total, varied emotion and pitch.
  Ten clean minutes beats thirty noisy ones.

## Training an RVC model (free GPU route)

GitHub's free runners are CPU-only; RVC training there takes 8–12 hours.
Use the free GPU instead:

1. Open `notebooks/train_rvc_kaggle.ipynb` on Kaggle (free T4/P100 GPU,
   ~30 GPU-hours/week) or Google Colab.
2. Upload your voice dataset (10–30 min of clean WAV) to the notebook.
3. Run all cells: it installs Applio, trains (~30–60 min on GPU),
   and downloads `model.pth` + `added.index`.
4. Put both files in `voices/<your-voice>/rvc/` and commit (Git LFS).
   The Convert workflow picks RVC automatically from then on.

## Getting the most human result

- Convert, never re-sing from lyrics: the pipeline preserves the original
  singer's timing, breaths, vibrato and dynamics, then re-applies the exact
  loudness envelope. That is where the emotion lives.
- Keep pitch shift at 0 unless the target voice is far from the source
  singer's range; large shifts are the main source of robotic artefacts.
- Premium quality runs two separators as an ensemble and 40 diffusion
  steps; preview is for quick auditions only.
- If a result sounds strained on high notes, re-record the reference with
  some higher sung notes, or shift the song down 1–2 semitones.
