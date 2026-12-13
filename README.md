# HoverNotes AI – Local Edition (Powered by HoverBrain)

100% offline lecture note-taking and local AI study assistant powered by **Ollama (`HoverBrain:latest`)**, **FastAPI**, **SQLite**, and **Windows 11 Native OCR**.

## Quick Start
1. Ensure Ollama is running (`ollama list` shows `HoverBrain:latest`).
2. Start the backend:
   ```powershell
   cd C:\HoverNotesAI
   .\start_backend.ps1
   ```
3. Open `http://127.0.0.1:8000` in Google Chrome.
4. (Optional) Load `C:\HoverNotesAI\chrome_extension` via `chrome://extensions` -> **Load unpacked**.
