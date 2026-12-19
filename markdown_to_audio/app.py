from pathlib import Path
from uuid import uuid4
import os
import re
import subprocess
import sys

from flask import Flask, render_template, request, send_file, url_for, flash, redirect
from werkzeug.utils import secure_filename
from markdown import markdown
from bs4 import BeautifulSoup

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "generated"
VOICE_DIR = BASE_DIR / "voices"
OUTPUT_DIR.mkdir(exist_ok=True)
VOICE_DIR.mkdir(exist_ok=True)

# Change this environment variable to use another downloaded Piper voice.
PIPER_VOICE = os.getenv("PIPER_VOICE", "en_US-lessac-medium")
MODEL_PATH = VOICE_DIR / f"{PIPER_VOICE}.onnx"

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "change-this-secret-key")
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
ALLOWED_EXTENSIONS = {".md", ".markdown"}


def markdown_to_plain_text(source: str) -> str:
    """Convert Markdown into readable narration text."""
    html = markdown(source, extensions=["tables", "fenced_code"])
    soup = BeautifulSoup(html, "html.parser")

    for tag in soup(["script", "style"]):
        tag.decompose()

    # Add paragraph breaks so headings and paragraphs do not run together.
    for tag in soup.find_all(["h1", "h2", "h3", "h4", "p", "li", "tr", "pre", "blockquote"]):
        tag.insert_before("\n")
        tag.insert_after("\n")

    text = soup.get_text(" ", strip=True)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def create_audio(text: str, output_path: Path) -> None:
    """Run Piper locally. Text is passed over stdin, not as a shell command."""
    if not MODEL_PATH.is_file():
        raise FileNotFoundError(
            f"Piper voice model not found: {MODEL_PATH}. "
            "Run the voice download command in README.md first."
        )

    command = [
        sys.executable, "-m", "piper",
        "-m", str(MODEL_PATH),
        "-f", str(output_path),
    ]
    result = subprocess.run(
        command,
        input=text,
        text=True,
        capture_output=True,
        timeout=900,
        cwd=BASE_DIR,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "Piper could not generate audio")
    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise RuntimeError("Piper did not create an audio file")


@app.route("/", methods=["GET", "POST"])
def index():
    audio_file = None
    if request.method == "POST":
        uploaded = request.files.get("markdown_file")
        if not uploaded or not uploaded.filename:
            flash("Please choose a Markdown file.")
            return redirect(url_for("index"))

        suffix = Path(secure_filename(uploaded.filename)).suffix.lower()
        if suffix not in ALLOWED_EXTENSIONS:
            flash("Please upload a .md or .markdown file.")
            return redirect(url_for("index"))

        try:
            source = uploaded.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            flash("The file must be UTF-8 encoded.")
            return redirect(url_for("index"))

        spoken_text = markdown_to_plain_text(source)
        if not spoken_text:
            flash("There is no readable text in this Markdown file.")
            return redirect(url_for("index"))

        file_id = uuid4().hex
        output_path = OUTPUT_DIR / f"{file_id}.wav"
        try:
            create_audio(spoken_text, output_path)
        except FileNotFoundError as exc:
            flash(str(exc))
            return redirect(url_for("index"))
        except Exception:
            app.logger.exception("Piper audio generation failed")
            flash("Audio generation failed. Check the Piper installation and voice model.")
            return redirect(url_for("index"))

        audio_file = url_for("audio", file_id=file_id)

    return render_template("index.html", audio_file=audio_file, voice=PIPER_VOICE)


@app.route("/audio/<file_id>")
def audio(file_id):
    if not re.fullmatch(r"[0-9a-f]{32}", file_id):
        return "Not found", 404
    path = OUTPUT_DIR / f"{file_id}.wav"
    if not path.is_file():
        return "Not found", 404
    return send_file(path, mimetype="audio/wav", as_attachment=False)


@app.route("/download/<file_id>")
def download(file_id):
    if not re.fullmatch(r"[0-9a-f]{32}", file_id):
        return "Not found", 404
    path = OUTPUT_DIR / f"{file_id}.wav"
    if not path.is_file():
        return "Not found", 404
    return send_file(path, mimetype="audio/wav", as_attachment=True,
                     download_name="markdown-audio.wav")


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
