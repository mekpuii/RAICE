@echo off
set MODEL=qwen2.5:3b
where ollama >nul 2>nul
if errorlevel 1 (
  echo [RiceFlow] Installing Ollama...
  winget install -e --id Ollama.Ollama --accept-package-agreements --accept-source-agreements
  echo If "ollama" is not found after this, close this window, open it again and re-run this file.
)
echo [RiceFlow] Downloading model %MODEL% (one time, about 1.9 GB)...
ollama pull %MODEL%
echo Done. Now run run.bat and press the pumpkin chat button.
pause
