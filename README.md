# Infrared remotes for Home Assistant

Targets Home Assistant Core 2026.12 and Tasmota MQTT bridges. The first milestone tests the LAN hardware path with the Samsung HW-H7500. The Python helper converts a learned Pronto frame into a raw Tasmota payload without publishing it.

Run the converter tests with `python3 -m unittest discover -s tests`. Run the converter with `python3 tools/pronto_to_tasmota.py 'PRONTO_WORDS'`.

For the Salon bridge, capture a physical button on `tele/irbridge3/RESULT` and send the verified payload to `cmnd/irbridge3/irsend` with retain disabled. The helper is for a single-frame proof. The integration will separately implement protocol repeats and toggles.

## Setup flow

Install `custom_components/infrared_remotes` on Home Assistant Core 2026.12 or newer. Add **Infrared remotes** under **Settings → Devices & services** with the HTTPS catalog origin and access token. Open the catalog entry and choose **Add appliance**.

Select the native `infrared` emitter that represents your bridge. Select its receiver to enable **Match from remote press**. Once listening starts, press one button at a time. If there are multiple candidate command sets, the flow can prompt you for a distinguishing button. You can also choose **Look up brand and model** with any emitter. Review the selected profile, optionally test a command, and confirm the appliance.

The profile is saved locally, so its remote and command buttons work without querying the catalog. This update expects the bridge's emitter and receiver to be provided by a hardware integration or Home Assistant's MQTT Infrared platform. A built-in Tasmota adapter and device-specific media player controls are pending.

The setup-flow tests use Home Assistant Core 2026.12 with synthetic catalog and infrared fixtures. They do not connect to a real catalog, MQTT broker, or soundbar.
