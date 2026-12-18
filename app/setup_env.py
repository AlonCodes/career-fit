"""Asks for the Gemini key and CV folder and writes .env. Run by setup.bat; safe with Hebrew folder names."""
import sys
import webbrowser
from pathlib import Path

ENV = Path(__file__).resolve().parent.parent / ".env"


def ask(prompt: str) -> str:
    try:
        return input(prompt).strip().strip('"').strip()
    except EOFError:
        return ""


def main() -> None:
    if ENV.exists():
        print(" Settings file .env already exists: keeping it. Delete it and run setup again to start over.")
        return
    print("\n The app uses Google Gemini, which is free. Get a key here (sign in with Google, click \"Create API key\"):")
    print(" https://aistudio.google.com/apikey")
    if sys.stdin.isatty():
        webbrowser.open("https://aistudio.google.com/apikey")
    key = ""
    while not key:
        key = ask("\n Paste your Gemini API key and press Enter: ")
    print("\n Put your CV PDFs in one folder: up to three versions, e.g. one for data jobs and one for operations.")
    while True:
        folder = ask(" Paste the folder's path (in Explorer: click the address bar, copy) and press Enter: ")
        p = Path(folder)
        if folder and p.is_dir():
            if not list(p.glob("*.pdf")):
                print(" No PDF in that folder yet. That's fine: add your CVs there before you start the app.")
            break
        print(" That folder doesn't exist. Try again.")
        if not sys.stdin.isatty() and not folder:
            sys.exit(" No folder given.")
    ENV.write_text(f"LLM_PROVIDER=gemini\nGEMINI_API_KEY={key}\nCV_DIR={p.resolve()}\n"
                   "GEMINI_MODEL=gemini-3.5-flash\nGEMINI_FALLBACK_MODEL=gemini-3.5-flash-lite\n", encoding="utf-8")
    print(" Saved. Your key stays in the .env file on this computer.")


if __name__ == "__main__":
    main()
