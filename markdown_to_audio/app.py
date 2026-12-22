
from pathlib import Path
from uuid import uuid4
import os
import re
import subprocess
import sys
import wave
import tempfile
import wave
import array
import sys

from flask import (
    Flask, render_template, request, send_file,
    url_for, flash, redirect
)
from werkzeug.utils import secure_filename
from markdown import markdown
from bs4 import BeautifulSoup


BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "generated"
VOICE_DIR = BASE_DIR / "voices"

OUTPUT_DIR.mkdir(exist_ok=True)
VOICE_DIR.mkdir(exist_ok=True)

# Configure separate Piper voices.
DE_VOICE = os.getenv("PIPER_DE_VOICE", "de_DE-thorsten-medium")
EN_VOICE = os.getenv("PIPER_EN_VOICE", "en_US-lessac-medium")

DE_MODEL_PATH = VOICE_DIR / f"{DE_VOICE}.onnx"
EN_MODEL_PATH = VOICE_DIR / f"{EN_VOICE}.onnx"

app = Flask(__name__)
app.secret_key = os.getenv(
    "FLASK_SECRET_KEY", "change-this-secret-key"
)

app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

ALLOWED_EXTENSIONS = {".md", ".markdown"}


# --------------------------------------------------
# MARKDOWN UTILITIES
# --------------------------------------------------

def clean_markdown_text(source: str) -> str:
    """Convert a Markdown fragment into clean readable text."""

    html = markdown(source, extensions=["tables", "fenced_code"])
    soup = BeautifulSoup(html, "html.parser")

    for tag in soup(["script", "style"]):
        tag.decompose()

    text = soup.get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text)

    return text.strip()


def markdown_to_plain_text(source: str) -> str:
    """Convert ordinary Markdown into readable narration."""

    html = markdown(source, extensions=["tables", "fenced_code"])
    soup = BeautifulSoup(html, "html.parser")

    for tag in soup(["script", "style"]):
        tag.decompose()

    for tag in soup.find_all([
        "h1", "h2", "h3", "h4",
        "p", "li", "tr", "pre", "blockquote"
    ]):
        tag.insert_before("\n")
        tag.insert_after("\n")

    text = soup.get_text(" ", strip=True)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)

    return text.strip()


# --------------------------------------------------
# GERMAN / ENGLISH MARKDOWN PARSER
# --------------------------------------------------

def parse_vocabulary_line(content: str):
    """
    Parse vocabulary lines such as:

    helfen – to help → Ich helfe dir.
    gefallen – to please/like → Das gefällt mir.
    geben (as in "es gibt") – tricky, mostly accusative.
    """

    segments = []

    # Extract German vocabulary word.
    match = re.match(
        r'^([^\s(]+)\s*(?:\((.*?)\))?\s*(?:[–—-]\s*(.*))?$',
        content
    )

    if not match:
        return None

    german_word, explanation, meaning = match.groups()

    # German vocabulary word.
    segments.append(("de", german_word))

    # Handle parenthetical explanations.
    if explanation:
        # Special case: German expression inside an English
        # explanation, e.g. (as in "es gibt").
        expression = re.match(
            r'^(.*?)(["“])(.*?)["”](.*)$',
            explanation
        )

        if expression:
            before, _, quoted, after = expression.groups()

            if before.strip():
                segments.append(("en", before.strip()))

            if quoted.strip():
                segments.append(("de", quoted.strip()))

            if after.strip():
                segments.append(("en", after.strip()))

        else:
            segments.append(("en", explanation))

    # English meaning or explanation.
    if meaning and meaning.strip():
        segments.append(("en", meaning.strip()))

    return segments


def markdown_to_segments(source: str):
    """
    Convert bilingual German learning Markdown into
    an ordered list of (language, text) segments.

    Supported:
    1. Headings -> English
    2. Vocabulary words -> German
    3. Meanings -> English
    4. Example sentences after arrow -> German
    5. Explanations -> English
    """

    segments = []

    for raw_line in source.splitlines():
        line = raw_line.strip()

        if not line:
            continue

        # Headings are narrated in English.
        if line.startswith("#"):
            text = clean_markdown_text(line.lstrip("#").strip())

            if text:
                segments.append(("en", text))

            continue

        # Ignore standalone Markdown separators.
        if re.fullmatch(r"[-*_]{3,}", line):
            continue

        # Remove numbered list prefix.
        numbered = re.match(r"^\d+\.\s*(.+)$", line)

        if numbered:
            content = numbered.group(1).strip()

            # Split German example sentence from the meaning.
            if "→" in content:
                left, right = content.split("→", 1)

                parsed = parse_vocabulary_line(left.strip())

                if parsed:
                    segments.extend(parsed)

                    example = clean_markdown_text(right)

                    if example:
                        segments.append(("de", example))

                    continue

            else:
                # Vocabulary entry without an example arrow.
                parsed = parse_vocabulary_line(content)

                if parsed:
                    segments.extend(parsed)
                    continue

        # Other Markdown content is treated as English.
        text = clean_markdown_text(line)

        if text:
            segments.append(("en", text))

    return segments


# --------------------------------------------------
# PIPER TEXT TO SPEECH
# --------------------------------------------------

def create_audio(text: str, output_path: Path, language: str):
    """Generate audio using the selected Piper voice."""

    model_path = (
        DE_MODEL_PATH if language == "de"
        else EN_MODEL_PATH
    )

    if not model_path.is_file():
        raise FileNotFoundError(
            f"{language.upper()} Piper model not found: "
            f"{model_path}\n"
            "Please download the required voice model."
        )

    command = [
        sys.executable,
        "-m",
        "piper",
        "-m",
        str(model_path),
        "-f",
        str(output_path),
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
        raise RuntimeError(
            result.stderr.strip()
            or f"Piper failed for {language} text."
        )

    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise RuntimeError("Piper did not create an audio file.")


def merge_audio_files(audio_files, output_path):

    TARGET_RATE = 22050

    with wave.open(str(output_path), "wb") as output:

        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(TARGET_RATE)

        for audio_file in audio_files:

            with wave.open(str(audio_file), "rb") as source:

                if source.getcomptype() != "NONE":
                    raise RuntimeError("Only PCM WAV files are supported")

                channels = source.getnchannels()
                sample_width = source.getsampwidth()
                sample_rate = source.getframerate()

                if sample_width != 2:
                    raise RuntimeError(
                        f"Expected 16-bit audio, got {sample_width * 8}-bit"
                    )

                frames = source.readframes(source.getnframes())

            samples = array.array("h")
            samples.frombytes(frames)

            if sys.byteorder != "little":
                samples.byteswap()

            # Convert stereo to mono
            if channels == 2:
                samples = array.array(
                    "h",
                    [
                        (samples[i] + samples[i + 1]) // 2
                        for i in range(0, len(samples), 2)
                    ]
                )

            elif channels != 1:
                raise RuntimeError(
                    f"Unsupported number of channels: {channels}"
                )

            # Resample to target sample rate
            if sample_rate != TARGET_RATE:

                new_length = round(
                    len(samples) * TARGET_RATE / sample_rate
                )

                resampled = array.array("h")

                for i in range(new_length):

                    position = i * sample_rate / TARGET_RATE

                    left = int(position)
                    right = min(left + 1, len(samples) - 1)

                    fraction = position - left

                    value = (
                        samples[left] * (1 - fraction)
                        + samples[right] * fraction
                    )

                    resampled.append(
                        max(-32768, min(32767, round(value)))
                    )

                samples = resampled

            if sys.byteorder != "little":
                samples.byteswap()

            output.writeframes(samples.tobytes())

    print(f"Audio merged successfully: {output_path}")


# --------------------------------------------------
# GENERATE BILINGUAL AUDIO
# --------------------------------------------------

def generate_bilingual_audio(segments, output_path: Path):
    """
    Generate individual German and English audio segments
    and merge them into one continuous WAV file.
    """

    with tempfile.TemporaryDirectory(dir=OUTPUT_DIR) as temp_dir:

        temp_path = Path(temp_dir)
        audio_files = []

        for index, (language, text) in enumerate(segments):

            if not text.strip():
                continue

            segment_path = temp_path / f"segment_{index:04d}.wav"

            create_audio(
                text=text,
                output_path=segment_path,
                language=language
            )

            audio_files.append(segment_path)

        merge_audio_files(audio_files, output_path)


# --------------------------------------------------
# FLASK ROUTES
# --------------------------------------------------

@app.route("/", methods=["GET", "POST"])
def index():

    audio_file = None

    if request.method == "POST":

        uploaded = request.files.get("markdown_file")

        if not uploaded or not uploaded.filename:
            flash("Please choose a Markdown file.")
            return redirect(url_for("index"))

        suffix = Path(
            secure_filename(uploaded.filename)
        ).suffix.lower()

        if suffix not in ALLOWED_EXTENSIONS:
            flash("Please upload a .md or .markdown file.")
            return redirect(url_for("index"))

        try:
            source = uploaded.read().decode("utf-8-sig")

        except UnicodeDecodeError:
            flash("The file must be UTF-8 encoded.")
            return redirect(url_for("index"))

        segments = markdown_to_segments(source)

        if not segments:
            flash("There is no readable text in this Markdown file.")
            return redirect(url_for("index"))

        file_id = uuid4().hex
        output_path = OUTPUT_DIR / f"{file_id}.wav"

        try:
            generate_bilingual_audio(
                segments,
                output_path
            )

        except FileNotFoundError as exc:
            flash(str(exc))
            return redirect(url_for("index"))

        except Exception:
            app.logger.exception(
                "Bilingual Piper audio generation failed"
            )

            flash(
                "Audio generation failed. "
                "Check Piper installation and voice models."
            )

            return redirect(url_for("index"))

        audio_file = url_for(
            "audio",
            file_id=file_id
        )

    return render_template(
        "index.html",
        audio_file=audio_file,
        voice=f"German: {DE_VOICE} | English: {EN_VOICE}"
    )


@app.route("/audio/<file_id>")
def audio(file_id):

    if not re.fullmatch(r"[0-9a-f]{32}", file_id):
        return "Not found", 404

    path = OUTPUT_DIR / f"{file_id}.wav"

    if not path.is_file():
        return "Not found", 404

    return send_file(
        path,
        mimetype="audio/wav",
        as_attachment=False
    )


@app.route("/download/<file_id>")
def download(file_id):

    if not re.fullmatch(r"[0-9a-f]{32}", file_id):
        return "Not found", 404

    path = OUTPUT_DIR / f"{file_id}.wav"

    if not path.is_file():
        return "Not found", 404

    return send_file(
        path,
        mimetype="audio/wav",
        as_attachment=True,
        download_name="german-english-audio.wav"
    )


if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=5000,
        debug=True
    )
