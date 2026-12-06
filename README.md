# Infrared remotes for Home Assistant

Targets Home Assistant Core 2026.12 and Tasmota MQTT bridges. The first milestone tests the LAN hardware path with the Samsung HW-H7500. The Python helper converts a learned Pronto frame into a raw Tasmota payload without publishing it.

Run the converter tests with `python3 -m unittest discover -s tests`. Run the converter with `python3 tools/pronto_to_tasmota.py 'PRONTO_WORDS'`.

For the Salon bridge, capture a physical button on `tele/irbridge3/RESULT` and send the verified payload to `cmnd/irbridge3/irsend` with retain disabled. The helper is for a single-frame proof. The integration will separately implement protocol repeats and toggles.

## Setup flow

Install `custom_components/infrared_remotes` on Home Assistant Core 2026.12 or newer. Add **Infrared remotes** under **Settings → Devices & services** with the HTTPS catalog origin and access token. Open the catalog entry to add hardware and appliances.

From the catalog entry, choose **Add Tasmota bridge** and enter its existing MQTT device topic. The built-in adapter uses the standard `cmnd/<topic>/irsend`, `tele/<topic>/RESULT`, and `tele/<topic>/LWT` topics. Enable the receiver option for a bridge with an IR receiver. Its firmware needs to publish raw timing data for matching, typically with `SetOption58 1`. Bridge setup does not change firmware settings.

Choose **Add appliance**, then select the native `infrared` emitter that represents your bridge. Select its receiver to enable **Match from remote press**. Once listening starts, press one button at a time. If there are multiple candidate command sets, the flow can prompt you for a distinguishing button. You can also choose **Look up brand and model** with any emitter. Review the selected profile, optionally test a command, and confirm the appliance.

Setup also decodes supported Samsung36 captures with Home Assistant’s infrared protocol library. It sends the decoded key alongside the raw timings so the catalog can match the signal even when the pulse lengths vary. Other captures use raw timing matching.

The profile is saved locally, so its remote and command buttons work without querying the catalog. Profiles with Volume Up and Volume Down also get a media player. It exposes explicit power commands and source sequences when the catalog maps them. Toggle power, toggle mute, and source-cycle commands remain available as named buttons. Playback uses a single raw IR press per mapped command. Protocol-specific repeats and alternate toggle bits are not yet implemented.

The setup-flow tests use Home Assistant Core 2026.12 with synthetic catalog and infrared fixtures. They do not connect to a real catalog, MQTT broker, or soundbar.
