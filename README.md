# RAICE Dashboard

Local dashboard for listening to the bran pipe of a rice mill and warning about screen leaks. Team project, 3rd place at Innowork AdvanTech 2026.

It takes data from an ESP32 or ADAM-6017-D, classifies the state (S0–S7) and warning level (L0–L3/LF), calculates running hours and a health index, stores them in SQLite, and shows them live with a workflow diagram. Everything runs on your own computer. An internet connection is only needed for live weather and the first-time AI setup.

- **Data in:** MQTT, USB serial or Modbus/TCP (ADAM-6017)
- **Processing:** rule-based state machine and health index, a rule-and-statistics advisor, and an optional hook for a trained classifier (no trained model is included)
- **Assistant:** chat with a local LLM through Ollama
- **Stack:** Python, FastAPI, WebSocket, SQLite

## Getting started

- **Windows:** double-click `run.bat`. The first run creates `.venv` and installs the packages. Python 3.10+ is required.
- **Linux/Mac:** run `./run.sh`.
- The browser opens http://127.0.0.1:8765 automatically.

**Simulation mode** is on by default (shown by a badge in the top corner), so you can see the screens right away. The data shown is not real. You can trigger simulated events in the "Machine details" tab.

## Connecting real hardware

Edit `config.toml` (the settings are commented in Thai) and restart.

1. Turn the simulator off: `[simulator] enabled = false`
2. Enable at least one input:
   - **MQTT** (main): set `[mqtt] enabled = true` and point it to Mosquitto. The ESP32 or Raspberry Pi sends JSON to `raice/<site>/<machine>/feat`, for example `{"rms_ratio":1.2,"impact_rate":3,"persist":0.2,"current_a":6.5,"temp_c":41.5}`. Temperature can be named `temp_c`, `temperature` or `temp`. When reading from an ADAM, set `field = "temp_c"` in `[[modbus.channels]]`.
   - **USB serial:** `[serial] enabled = true`, `port = "auto"` (or COMx). The firmware prints one JSON line (or CSV line) per sample.
   - **Modbus/TCP to ADAM-6017-D:** `[modbus] enabled = true`, then set the IP and `channels` to match the manual.
3. Open the hardware and connection tab, press "Test connection", and use the MQTT sniffer to see what incoming messages look like. If the firmware uses different field names or topics, change `[field_map]` and `topic_regex`. No code change is needed.

To test from a terminal: `python -m app.tools.hwcheck all`

## Check before real use

- The actual payload and topic format of the firmware. The dashboard was written without seeing the firmware, so these are configurable.
- The ADAM-6017-D registers (function, address, value range). The code does not guess them.
- All thresholds (2.5, 4.0, L2/L3 timing and so on) are starting values and must be tuned with data from the site.
- `cal_seconds` is set to 20 for the demo. Change it to 120 for real use.
- Version 1 is advisory only. The dashboard recommends stopping but does not cut power to the machine. The light and horn are driven by the ESP32.
- The dashboard has no login, so it is bound to 127.0.0.1 only.

## Project structure

- `app/hw/`: hardware connectors (MQTT, serial, Modbus, simulator, parsing)
- `app/analytics/`: state machine, health index and the ML model hook (`ml.py`)
- `app/engine.py`: core engine, `app/storage.py`: SQLite, `app/server.py`: FastAPI and WebSocket
- `static/`: web pages (no CDN needed)
- `tests/`: run with `pip install -r requirements-dev.txt && pytest`
- To export model training data, use the events tab to get `samples.csv` and `labels.csv`.

## Advisor

The "Advisor" tab suggests whether machines A and B should **keep running, have the screen checked, stop, or hand over to the standby machine**, with a reason for each. **These are suggestions only. It never starts or stops a machine.**

- **Live readings** decide the main advice. For example, a machine at L3 gets "stop and check the screen".
- **Learning from history (rules and statistics):** leak rates are calculated by hour of day, weather (humidity, rain, temperature) and machine temperature against that machine's own 24-hour median. A group only raises the risk when it has at least `min_samples` samples and is at least `lift_min` times the machine's average. If there is too little data, it says so.
- **Live time and weather:** fetched from Open-Meteo every 10 minutes (free, no API key, non-commercial terms) and saved for learning. Set the mill's location in `[weather] latitude/longitude` in `config.toml` (the default is Bangkok). If there is no connection, it says so and uses the last values.
- All `[advisor]` settings are starting values for tuning. Learned correlations do not prove cause.
- History is kept for 30 days (`storage.retention_days`). More data makes the statistics more reliable. Do not draw conclusions about a real mill from simulated data.

## Chat with Fakthong (local model)

The button at the bottom right of the dashboard opens a chat with Fakthong ("pumpkin"). It only talks about rice, the mill and machine status, and can see the advisor's live status.

1. Double-click `setup_ai.bat` (Windows) or run `./setup_ai.sh` (Mac, Linux or Pi) once. This installs Ollama and downloads the Qwen2.5 3B model (about 1.9 GB, free), which needs around 3 GB of RAM. On a low-memory machine or a Pi 4, use `qwen2.5:1.5b` (change `model` in `config.toml`).
2. Change `[chat]` in `config.toml` to use another model, or set `api = "openai"` for an OpenAI-compatible server.
3. The chat header shows whether the model is connected. If it is not, you get ready-made answers (Thai, English or Chinese).

**Note:** chat data stays on your computer. A small model can be wrong, so always check the real machine. Fakthong only warns and never stops a machine.
