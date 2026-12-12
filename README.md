# SingCover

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

## Website studio

**https://rdxsiam717-bot.github.io/SingCover/** — a multipage control
studio (Studio, Convert, Voices, Runs, Settings), fully responsive from
phone to desktop, with live run tracking. Connect a fine-grained GitHub
token in its Settings page (stored only in your browser) to run everything
from the site. Settings is a credential centre: add, replace or remove the
token and the `VOICE_PASSPHRASE` secret at any time — previous values are
never revealed (the token is shown masked, and GitHub never returns secret
values; the studio sends only sealed-box ciphertext when setting a secret).
The site is a control layer only; everything also works
directly in GitHub Actions.

## Open or encrypted — chosen per upload

Every voice save and every conversion asks which mode to use:

- **Open (default):** voices stored plainly, results delivered as ready
  MP3/WAV. Zero setup. On this public repo, open material is visible to
  anyone.
- **Encrypted:** voices and results sealed with AES-256 behind your
  passphrase. Available only once the `VOICE_PASSPHRASE` secret exists —
  the website disables the option until it detects the secret, and the
  workflows refuse encrypted runs without it, with setup instructions.

## Mic studio — clone your voice with no files

Open the website's **Voices** page and choose **Record with mic**. SingCover
guides you through twelve lines — speech in several emotions, then sung
lines at different pitches. Each session is cleaned, added to your voice's
training dataset, and turned into an instant clone. Sessions accumulate
toward ten minutes of training data; the **Train RVC** button then trains a
premium model in the repo (CPU training is slow and resumes across runs;
the Kaggle/Colab notebook remains the fast GPU route). In encrypted mode
the browser seals your recording with your passphrase before upload, using
the same AES-256 format the repo decrypts.

## Quick start (GitHub Actions)

1. **Add a voice** — Actions → *Add voice* → name + sample URL (preferred) or
   a path under `inputs/voices/`, storage mode open or encrypted. The voice
   is saved permanently under `voices/<name>/` until you remove it.
2. **Convert a song** — Actions → *Convert song* → song URL (preferred) or
   path, voice name, output mode, optional ambience. Download the result
   from the run's artifacts. Encrypted results open with:
   `VOICE_PASSPHRASE=... python src/voice_vault.py decrypt <file>.mp3.enc`
3. **Remove or rename a voice** — Actions → *Manage voices*.

## Voices

Each voice lives in `voices/<slug>/`:

```
voices/my-voice/
  profile.json          name, engine, consent note, created date, mode
  reference.wav         best clean 20 s reference (open mode)
  reference.wav.enc     same, AES-256 encrypted (encrypted mode)
  rvc/model.pth(.enc)   trained RVC model (optional)
  rvc/added.index(.enc) RVC retrieval index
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


## Run your own SingCover

Anyone can use SingCover entirely under their own GitHub account — their own voices, their own `VOICE_PASSPHRASE` secret, their own repository. No access to the original author's account or repository is needed or granted.

1. Fork this repository into your account.
2. In your fork, enable Actions workflows, and set Settings → Pages → Source to **GitHub Actions**.
3. Open the studio site, go to **Settings → Your own studio**, enter your username and repository name, and connect your workspace. The site verifies your fork carries all workflows.
4. Create a fine-grained token scoped to **only your repository** (Actions, Contents, Secrets: Read and write) and connect it. Set your own passphrase secret in the credential centre.

Your token is stored only in your browser and is sent only to GitHub's API. Your passphrase is encrypted in your browser and stored only as your repository's secret; GitHub never returns secret values. The public site without a connected workspace is a read-only demo.
