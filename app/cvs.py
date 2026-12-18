"""Reads the CV PDFs into the database so scoring and tailoring can use their text."""
import re
from pathlib import Path

from pypdf import PdfReader

from . import db
from .config import CV_DIR

# Which file is which version. Matched on the end of the file name.
VERSIONS = {
    "A": ("Operations & Projects", "_CV.pdf"),
    "B": ("Technical AI", "_B_Technical_AI.pdf"),
    "C": ("Data Analyst", "_C_Data_Analyst.pdf"),
}


def _pdf_text(path) -> str:
    text = "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
    return re.sub(r"[ \t]+", " ", text).strip()


def _files() -> dict[str, tuple[str, "Path"]]:
    """Which PDF is which version. Known file names first (version A ends with _CV.pdf, B with _B_Technical_AI.pdf, ...);
    any other PDFs in the folder fill the free letters in name order, named after the file. Up to three versions."""
    if not CV_DIR or not CV_DIR.exists():
        return {}
    pdfs = sorted(CV_DIR.glob("*.pdf"))
    out = {}
    for letter, (name, suffix) in VERSIONS.items():
        match = next((p for p in pdfs if p.name == suffix or (suffix.startswith("_") and p.name.endswith(suffix))), None)
        if match:
            out[letter] = (name, match)
    rest = [p for p in pdfs if p not in {f for _, f in out.values()}]
    for letter in [k for k in VERSIONS if k not in out]:
        if rest:
            p = rest.pop(0)
            out[letter] = (re.sub(r"[_-]+", " ", p.stem).strip(), p)
    return dict(sorted(out.items()))


def load_from_folder() -> list[str]:
    """(Re)load every CV version found in CV_DIR. Returns the letters loaded."""
    files = _files()
    with db.connect() as c:
        for letter, (name, path) in files.items():
            c.execute("INSERT INTO cv_versions (letter, name, text) VALUES (?, ?, ?) "
                      "ON CONFLICT(letter) DO UPDATE SET name = excluded.name, text = excluded.text",
                      (letter, name, _pdf_text(path)))
    return list(files)


def all_versions() -> dict[str, dict]:
    with db.connect() as c:
        return {r["letter"]: {"name": r["name"], "text": r["text"]}
                for r in c.execute("SELECT letter, name, text FROM cv_versions ORDER BY letter")}


def pdf_path(letter: str):
    f = _files().get(letter)
    return f[1] if f else None
