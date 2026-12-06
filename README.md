# Infrared Remotes for Home Assistant

Control TVs, soundbars, and other infrared appliances from Home Assistant. Find your model in the [public catalog](https://ir.jcisio.com) or identify it by pressing a button on its original remote.

## Setup

Requires Home Assistant Core 2026.12 or newer and an infrared emitter.

1. Copy `custom_components/infrared_remotes` into your Home Assistant configuration's `custom_components` folder and restart Home Assistant.
2. Go to **Settings → Devices & services → Add integration** and select **Infrared remotes**.
3. If you use a Tasmota MQTT bridge, open the **Infrared remotes** entry, choose **Add Tasmota bridge**, and enter its existing MQTT topic. For remote matching, enable the receiver option and configure Tasmota to publish raw timings with `SetOption58 1`.
4. Choose **Add appliance** and select your emitter. Use **Search the catalog** to look up a brand, model, or device type, or select a receiver and choose **Match from remote press**. Listening starts immediately. Press a button once and follow any prompts.
5. Review the match, optionally test a command, and select **Add appliance** to save.

Saved appliances can send commands without the catalog. Profiles with volume controls also get a media player entity.

## Tests

Run `python -m unittest discover -s tests` in a Home Assistant Core 2026.12 environment with the client version pinned in the integration manifest.
