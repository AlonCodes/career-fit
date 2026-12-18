"""Reads the CV PDFs into the database so scoring and tailoring can use their text."""
import re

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


def load_from_folder() -> list[str]:
    """(Re)load every CV version found in CV_DIR. Returns the letters loaded."""
    if not CV_DIR or not CV_DIR.exists():
        return []
    loaded = []
    pdfs = list(CV_DIR.glob("*.pdf"))
    with db.connect() as c:
        for letter, (name, suffix) in VERSIONS.items():
            match = next((p for p in pdfs if p.name == suffix or (suffix.startswith("_") and p.name.endswith(suffix))), None)
            if match:
                c.execute("INSERT INTO cv_versions (letter, name, text) VALUES (?, ?, ?) "
                          "ON CONFLICT(letter) DO UPDATE SET name = excluded.name, text = excluded.text",
                          (letter, name, _pdf_text(match)))
                loaded.append(letter)
    return loaded


def all_versions() -> dict[str, dict]:
    with db.connect() as c:
        return {r["letter"]: {"name": r["name"], "text": r["text"]}
                for r in c.execute("SELECT letter, name, text FROM cv_versions ORDER BY letter")}


def pdf_path(letter: str):
    if letter not in VERSIONS or not CV_DIR or not CV_DIR.exists():
        return None
    suffix = VERSIONS[letter][1]
    return next((p for p in CV_DIR.glob("*.pdf") if p.name == suffix or (suffix.startswith("_") and p.name.endswith(suffix))), None)
