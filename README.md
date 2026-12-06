# Infrared remotes for Home Assistant

A custom integration for Home Assistant Core 2026.12 or newer and Tasmota MQTT bridges. It uses the native `infrared` platform and the [published Python client](https://pypi.org/project/infrared-remotes-client/) to call the [catalog API](https://github.com/jcisio/infrared-remotes-api).

## Setup flow

Install `custom_components/infrared_remotes` on Home Assistant Core 2026.12 or newer. Home Assistant installs the pinned client from PyPI. Add **Infrared remotes** under **Settings → Devices & services** with the HTTPS catalog origin and access token. Open the catalog entry to add hardware and appliances.

From the catalog entry, choose **Add Tasmota bridge** and enter its existing MQTT device topic. The built-in adapter uses the standard `cmnd/<topic>/irsend`, `tele/<topic>/RESULT`, and `tele/<topic>/LWT` topics. Enable the receiver option for a bridge with an IR receiver. Its firmware needs to publish raw timing data for matching, typically with `SetOption58 1`. Bridge setup does not change firmware settings.

Choose **Add appliance**, then select the native `infrared` emitter that represents your bridge. Select its receiver to enable **Match from remote press**. Once listening starts, press one button at a time. If there are multiple candidate command sets, the flow can prompt you for a distinguishing button. You can also choose **Look up brand and model** with any emitter. Review the selected profile, optionally test a command, and confirm the appliance.

Setup also decodes supported Samsung36 captures with Home Assistant’s infrared protocol library. It sends the decoded key alongside the raw timings so the catalog can match the signal even when the pulse lengths vary. Other captures use raw timing matching.

The profile is saved locally, so its remote and command buttons work without querying the catalog. Profiles with Volume Up and Volume Down also get a media player. It exposes explicit power commands and source sequences when the catalog maps them. Toggle power, toggle mute, and source-cycle commands remain available as named buttons. Playback uses a single raw IR press per mapped command. Protocol-specific repeats and alternate toggle bits are not yet implemented.

## Verification

The Samsung HW-H7500 (catalog profile `265203`) passed a physical test through a Tasmota MQTT bridge. The archived Anynet+ and Audio Sync pair is the repeatable fixture for testing matching. The physical result predates the switch to the PyPI client, which was verified separately with the integration test suite.

Run `python -m unittest discover -s tests` in a Home Assistant Core 2026.12 environment with the pinned client installed. The tests use synthetic catalog and infrared fixtures. To convert a learned Pronto frame to a Tasmota payload for inspection, run `python tools/pronto_to_tasmota.py 'PRONTO_WORDS'`. The converter prints the payload locally.
