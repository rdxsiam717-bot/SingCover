# Song Voice Swap

Upload a song, remove its instrumental, and re-sing the vocal in a saved voice of your choice — keeping the original performance: timing, melody, pitch contour, phrasing, dynamics and emotion. The output is vocals only, with optional natural ambience underneath.

## How it works

```
song.mp3
  -> decode to 44.1 kHz WAV
  -> vocal separation      BS-RoFormer (audio-separator) + HT-Demucs FT ensemble
  -> vocal cleanup         denoise + de-reverb models, bleed removal
  -> voice conversion      Seed-VC singing model (zero-shot) OR a trained RVC model
  -> performance restore   original loudness envelope re-applied, so every swell,
                           whisper and held note lands exactly where it did
  -> mastering             de-ess, gentle EQ, loudness normalisation, true-peak limit
  -> optional ambience     rain / ocean / forest / night / fireplace, ducked under the voice
  -> quality gate          clipping, loudness, duration and pitch-contour checks + report
```

Voice **conversion** (not text-to-speech) is the key choice: the source singer's
performance drives the result, so emotion and timing are inherited rather than
re-invented. The target voice contributes timbre only.

## Quick start (GitHub Actions)

This repository is **public** (unlimited free Actions minutes), so it is built
public-safe: voices are stored **AES-256 encrypted**, songs are never
committed, and converted results are delivered as encrypted artifacts.

0. **One-time setup:** Settings → Secrets and variables → Actions → New
   repository secret → name `VOICE_PASSPHRASE`, value a strong passphrase
   only you know. Keep your own copy: without it, saved voices cannot be
   decrypted.
1. **Add a voice** — Actions → *Add voice* → name + sample URL (preferred) or
   a path under `inputs/voices/`. The voice is saved permanently, encrypted,
   under `voices/<name>/` until you remove it.
2. **Convert a song** — Actions → *Convert song* → song URL (preferred) or
   path, voice name, optional ambience. Download the `.enc` result from the
   run's artifacts and decrypt it:
   `VOICE_PASSPHRASE=... python src/voice_vault.py decrypt <file>.mp3.enc`
3. **Remove or rename a voice** — Actions → *Manage voices*.

## Voices

Each voice lives in `voices/<slug>/`:

```
voices/my-voice/
  profile.json          name, engine, consent note, created date
  reference.wav.enc     best clean 20 s reference, AES-256 encrypted
  rvc/model.pth.enc     trained RVC model, encrypted (optional)
  rvc/added.index.enc   RVC retrieval index, encrypted
```

- **Seed-VC (default):** no training. Works from 10–30 s of clean voice.
  Best for getting started and for auditioning voices.
- **RVC (premium):** train on 10–30 min of clean voice for the most stable
  identity across a whole song. Train free on a Kaggle/Colab GPU with
  `notebooks/train_rvc_kaggle.ipynb`, then drop the `.pth` + `.index` into
  `voices/<slug>/rvc/`. Training on GitHub's CPU runners takes 8–12 hours,
  so the notebook route is the practical one.

## Honest limits

- Separation is excellent, not magic: heavy backing vocals, stacked harmonies
  and dense mixes can leave faint bleed. The cleanup stage removes most of it.
- A poor-quality input (128 kbps MP3, phone recording) is restored as far as
  the signal allows; the vocoder regenerates a clean waveform, but detail
  that was never recorded cannot be invented truthfully.
- Emotion, timing and melody are preserved by design; exact identity match
  still depends on the reference quality and pitch distance between singers.
  A pitch shift is available when the target voice sits in a different range.
- GitHub's free runners are CPU-only. A 4-minute song typically takes
  20–60 minutes at premium settings. Public repos get unlimited standard
  runner minutes; the same pipeline also runs locally or on Kaggle.

## Rights and consent

Only clone voices you own or have explicit permission to use. Only process
songs you have the right to process. This repo is public by the owner's
choice, so treat it accordingly: never commit a song or a plain voice file
(the `.gitignore` blocks this), use URL inputs, and keep the
`VOICE_PASSPHRASE` secret strong and private.

## Local run

```bash
pip install -r requirements.txt
python src/pipeline.py --song inputs/songs/song.mp3 --voice my-voice \
  --engine auto --ambience rain --ambience-db -30 --out outputs/
```
