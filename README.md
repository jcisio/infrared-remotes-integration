# Infrared Remotes for Home Assistant

Control TVs, soundbars, and other infrared appliances from Home Assistant. During setup, Infrared Remotes uses the [public catalog](https://ir.jcisio.com) only to identify your appliance and import its remote profile. **After a profile is imported, Home Assistant never contacts the catalog again to control that appliance.** It stores the profile locally and sends commands through your infrared emitter.

## Setup

Requires Home Assistant Core 2026.12 or newer and an infrared emitter.

<!-- ha-marketplace:exclude-start -->
[![Open Infrared remotes in Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=jcisio&repository=infrared-remotes-integration&category=integration)

Open the integration in **Settings → Marketplace** using the link above, select **Download**, and restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

1. Go to **Settings → Devices & services → Add integration** and select **Infrared remotes**.
2. If you use a Tasmota MQTT bridge, open the **Infrared remotes** entry, choose **Add Tasmota bridge**, and enter its existing MQTT topic. For remote matching, enable the receiver option and configure Tasmota to publish raw timings with `SetOption58 1`.
3. Choose **Add appliance** and select your emitter. Use **Search the catalog** to look up a brand, model, or device type, or select a receiver and choose **Match from remote press**. Listening starts immediately. Press a button once and follow any prompts.
4. Review the match, optionally test a command, and select **Add appliance** to save.

Every imported appliance gets a remote entity and command buttons. Supported media profiles also get a media player entity when a native control is available, such as volume steps, discrete power, direct source selection, or playback. The catalog type and verified profiles determine the default media player device class.

For a supported media appliance, select an optional **Power feedback** binary sensor when adding the appliance or from its **Reconfigure** menu. The media player follows the sensor, including when you use the physical remote. For numeric power or light readings, use a Home Assistant [Threshold helper](https://www.home-assistant.io/integrations/threshold/) as the binary sensor.

With feedback configured, a profile with a power-toggle command also gets **Turn on** and **Turn off** controls. The media player sends the toggle only when the sensor reports the opposite state. It ignores further power requests until the sensor confirms the change or 10 seconds have passed.

## Tests

Run `python -m unittest discover -s tests` in a Home Assistant Core 2026.12 environment with the client version pinned in the integration manifest.
