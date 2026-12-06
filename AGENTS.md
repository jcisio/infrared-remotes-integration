# Agent guidance

- This repository owns Home Assistant setup, Samsung36 capture decoding, and Tasmota playback. The [PHP catalog API](https://github.com/jcisio/infrared-remotes-api) owns matching and follow-up selection. The [Python client](https://github.com/jcisio/infrared-remotes-client) owns HTTP requests and is pinned in the integration manifest.
- Use Home Assistant's shared `aiohttp` session and native infrared emitter and receiver interfaces. Capture flow changes belong in `config_flow.py` and `signals.py`. Tasmota MQTT handling lives in `infrared.py` and `tasmota.py`.
- Always send signed raw timings, with a decoded key when available. Apply a command hint only when the user presses the prompted button. Keep the option to try a different button with the existing evidence.
- Keep the saved profile and playback independent of the catalog service. For setup changes run `python -m unittest discover -s tests` with Core 2026.12 and the manifest's pinned client.
- The Samsung HW-H7500 was physically verified through `irbridge3`. Archived waveforms and synthetic fixtures are the default for repeatable tests. Use live hardware only for explicitly requested physical verification, and keep Home Assistant snapshots and credentials outside this repository.
