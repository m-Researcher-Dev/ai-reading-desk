# AI Reading Desk

A Windows desktop app (Python + PySide6) for reading English scientific books. The interface is Persian and right-to-left; book text, formulas and technical terms stay left-to-right.

Full documentation in Persian: **[README_FA.md](README_FA.md)**

## Features

- **PDF reader** with real text selection (PyMuPDF), search, zoom, bookmarks, and saved reading position.
- **Offline English→Persian dictionary** (164,524 entries, MIT) with lemma and word-form lookup. No invented meanings.
- **Offline text-to-speech** with **Pokka Mini 1.0** (Apache-2.0, 15 languages including Persian and English). The model (162 MB) is never downloaded automatically; you can install it from *Settings → TTS* after confirming the source and size. Windows SAPI is the fallback for English.
- **Local AI with Ollama**: translation, personal-translation review (*My Translation*), study assistant, formula explanations. Installed Ollama models are detected by capability; no fixed model name. Optional OpenAI-compatible cloud is off by default and needs explicit confirmation for each request.
- **Study tools**: per-book glossary, review/flashcards, notes, formulas, batch translation with resume, dashboard, and **Obsidian-compatible Markdown export**.
- **Backup/restore** of the SQLite database, light/dark theme, fully offline operation for dictionary, reading and TTS.

## Requirements

- Windows 10/11
- Python 3.12+ (tested on Python 3.14.11, Windows 10 19045)
- Optional: [Ollama](https://ollama.com) for AI features (the app still works without it)

## Quick start

1. Get the code: `git clone https://github.com/m-Researcher-Dev/ai-reading-desk.git`
2. Run `install.bat` (creates `.venv` and installs Python packages; it does **not** download any AI model).
3. Run `run.bat`.
4. Open `data/sample/sample-machine-learning.pdf` to try the app.

The offline dictionary is already included in `data/dictionaries/`. To re-download or update it (needs internet):

```bat
.venv\Scripts\python.exe scripts\install_dictionary.py
```

## Tests

```bat
.venv\Scripts\python.exe -m pytest tests -q
```

Database, PDF, dictionary, AI/translation/review/export (with a fake AI), TTS, and UI smoke tests.

## Notes and limits

- The dictionary's upstream data has partially unclear provenance and some entries were AI-generated without human review (see `data/dictionaries/licenses/`). Review licensing and accuracy before commercial use.
- OCR for scanned PDFs is not included; scanned PDFs are detected and a message is shown.
- TTS audio playback is implemented for Windows (`winsound`).
- Translation quality depends on your local Ollama model; the offline dictionary and the book glossary are the primary references.

## License

App code: [MIT](LICENSE). Third-party components keep their own licenses: PySide6 (LGPLv3), PyMuPDF (AGPL-3.0 or commercial), eng-to-ipa (MIT), pokka-tts/Pokka Mini 1.0 (Apache-2.0), English-Persian Dictionary v3.1 (MIT), Ollama (MIT, not bundled). For commercial distribution, check the PyMuPDF license.
