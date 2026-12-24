"""Turns an uploaded file into plain text."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import docx
import openpyxl
import pypdf

from .ai import UserError, read_image
from .score import SETTINGS

IMAGES = {".png", ".jpg", ".jpeg", ".webp"}
RECORDINGS = {".mp3", ".wav", ".m4a", ".mp4", ".webm", ".ogg"}
DOCUMENTS = {".pdf", ".docx", ".xlsx", ".txt"}
ALLOWED = IMAGES | RECORDINGS | DOCUMENTS


def is_recording(name):
    return Path(name).suffix.lower() in RECORDINGS


@lru_cache(maxsize=1)
def _whisper():
    from faster_whisper import WhisperModel  # slow to import, so only when needed
    # The model is downloaded once, then it works offline
    return WhisperModel(SETTINGS["whisperModel"], device="cpu", compute_type="int8")


def _transcribe(path):
    try:
        model = _whisper()
    except Exception as e:
        raise UserError("Whisper is not ready. Connect to the internet once so it can be downloaded.") from e
    try:
        segments, _ = model.transcribe(str(path), language=SETTINGS["interviewLanguage"], vad_filter=True)
        text = "\n".join(s.text.strip() for s in segments)
    except (OSError, ValueError, IndexError) as e:
        raise UserError("This recording could not be opened, or it has no sound.") from e
    if not text:
        raise UserError("Whisper heard no speech in this recording.")
    return text


def _docx_text(data):
    d = docx.Document(BytesIO(data))
    lines = [p.text for p in d.paragraphs]
    for table in d.tables:  # many CV templates put everything in tables
        lines += [" | ".join(cell.text for cell in row.cells) for row in table.rows]
    return "\n".join(lines)


def _xlsx_text(data):
    book = openpyxl.load_workbook(BytesIO(data), data_only=True)
    rows = [" | ".join(str(v) for v in row if v is not None) for sheet in book for row in sheet.iter_rows(values_only=True)]
    return "\n".join(r for r in rows if r)


def to_text(path):
    ext = path.suffix.lower()
    if ext in RECORDINGS:
        return _transcribe(path)
    data = path.read_bytes()
    if ext in IMAGES:
        return read_image(data)
    try:
        if ext == ".pdf":
            return "\n".join(page.extract_text() for page in pypdf.PdfReader(BytesIO(data)).pages)
        if ext == ".docx":
            return _docx_text(data)
        if ext == ".xlsx":
            return _xlsx_text(data)
        return data.decode("utf-8", errors="replace")
    except Exception as e:
        raise UserError("This file could not be opened. It may be damaged or protected with a password.") from e
