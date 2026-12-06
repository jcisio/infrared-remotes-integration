# Infrared remotes for Home Assistant

Targets Home Assistant Core 2026.12 and Tasmota MQTT bridges. The first milestone tests the LAN hardware path with the Samsung HW-H7500. The Python helper converts a learned Pronto frame into a raw Tasmota payload without publishing it.

Run the converter tests with `python3 -m unittest discover -s tests`. Run the converter with `python3 tools/pronto_to_tasmota.py 'PRONTO_WORDS'`.

For the Salon bridge, capture a physical button on `tele/irbridge3/RESULT` and send the verified payload to `cmnd/irbridge3/irsend` with retain disabled. The helper is for a single-frame proof. The integration will separately implement protocol repeats and toggles.
