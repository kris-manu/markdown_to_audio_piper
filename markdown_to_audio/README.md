# Markdown to Audio — Piper TTS edition

A local Flask web app that converts `.md` / `.markdown` files into speech using Piper's neural TTS engine. Audio is generated as WAV, played in the browser, and downloadable. After installing Piper and downloading a voice model, conversion works offline.

## 1. Requirements

- Python 3.9+
- Internet only for the initial Python package and voice-model downloads
- Disk space for the Piper voice model

## 2. Create a virtual environment and install dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\\Scripts\\activate
pip install --upgrade pip
pip install -r requirements.txt
```

## 3. Download a voice model (one-time setup)

From the project directory, run:

```bash
mkdir -p voices
python -m piper.download_voices --data-dir voices en_US-lessac-medium
```

Piper needs both the `.onnx` model and its matching `.onnx.json` config. The downloader fetches both. You can listen to available voice samples before choosing a model: https://rhasspy.github.io/piper-samples/

## 4. Run the app

```bash
python app.py
```

Open http://127.0.0.1:5000, upload a Markdown file, and generate audio.

## 5. Change the voice

Download another compatible Piper voice into `voices/`, then set its model name before starting Flask. Example:

```bash
python -m piper.download_voices --data-dir voices en_GB-alan-medium
PIPER_VOICE=en_GB-alan-medium python app.py
```

The model name must match the `.onnx` filename without the extension. Available voices and quality levels vary by language; check the Piper samples/catalog before downloading.

## Offline use

The first installation and voice download require internet. Once the package and model files are present, the app synthesizes speech locally without sending document text to a cloud TTS provider.

## Notes

- Output format: WAV.
- The model is loaded for each conversion in this starter implementation. For frequent or large conversions, run Piper as a persistent local service or keep the model loaded in the app to reduce startup latency.
- Generated files are stored in `generated/`; remove old files periodically.
- This is intended for local use. Before exposing it publicly, add authentication, CSRF protection, rate limiting, file cleanup, and appropriate deployment settings.
- Piper's software is GPL-3.0; check the license of each voice model before redistribution or commercial deployment.

## Troubleshooting

- If the app says the model is missing, rerun the voice download command and confirm both model files exist in `voices/`.
- If `No module named piper` appears, activate the project's virtual environment and run `pip install -r requirements.txt` again.
- If a selected voice is not found, ensure `PIPER_VOICE` exactly matches the model filename without `.onnx`.
