# HoverNotes AI – Local Edition Startup Script
$ErrorActionPreference = "Stop"
Set-Location "C:\HoverNotesAI"
Write-Host "Starting HoverNotes AI backend on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
& "C:\HoverNotesAI\venv\Scripts\python.exe" -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
