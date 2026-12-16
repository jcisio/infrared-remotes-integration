# Universal Infrared (IR) Remotes

Find IR profiles in a [catalog of 278,000+ device models](https://ir.jcisio.com) or learn commands from your original remote.

## Setup

Requires Home Assistant Core 2026.12 or newer and an infrared emitter.

<!-- ha-marketplace:exclude-start -->
[![Open Universal Infrared (IR) Remotes in Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=jcisio&repository=infrared-remotes-integration&category=integration)

Open the integration in **Settings → Marketplace** using the link above, select **Download**, and restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

When you use **Search the catalog**, Home Assistant sends the brand and model text you enter and any selected device type to `ir.jcisio.com` over HTTPS. When you use **Match from remote press**, it sends the captured infrared timings and any decoded infrared command to the same catalog over HTTPS.

1. Go to **Settings → Devices & services → Add integration** and select **Universal Infrared (IR) Remotes**.
2. If you use a Tasmota MQTT bridge, open the integration entry, choose **Add Tasmota bridge**, and enter its existing MQTT topic. For remote matching, enable the receiver option and configure Tasmota to publish raw timings with `SetOption58 1`.
3. Choose **Add appliance** and select your emitter. Use **Search the catalog** to look up a brand, model, or device type, or select a receiver and choose **Match from remote press** or **Learn from my remote**.
4. Review the catalog profile or learn the buttons you need. Optionally test a command before saving.

Every imported appliance gets a remote entity and command buttons. Supported media profiles also get a media player entity when a native control is available, such as volume steps, discrete power, direct source selection, or playback. The catalog type and verified profiles determine the default media player device class.

For a supported media appliance, select an optional **Power feedback** binary sensor when adding the appliance or from its **Reconfigure** menu. The media player follows the sensor, including when you use the physical remote. For numeric power or light readings, use a Home Assistant [Threshold helper](https://www.home-assistant.io/integrations/threshold/) as the binary sensor.

With feedback configured, a profile with a power-toggle command also gets **Turn on** and **Turn off** controls. The media player sends the toggle only when the sensor reports the opposite state. It ignores further power requests until the sensor confirms the change or 10 seconds have passed.

### Learn from a physical remote

Select both an emitter and a receiver. If you use Tasmota, enable raw captures with `SetOption58 1`. In **Learn from my remote**, name the appliance and pick its type to see suggested buttons, such as volume and input for a TV or brightness for a light. Choose a suggestion or enter your own button name, then point the remote at the receiver and press the button once.

Use **Test a button** to replay the capture before saving. For air conditioners that transmit their entire state, learn the modes and temperatures you use as separate commands. If the receiver does not report a carrier frequency, playback uses 38 kHz.

After you learn at least one button, **Save appliance** creates a remote entity and a button entity for each command. Open **Reconfigure** to add more buttons or select a learned button to replace its signal. Your changes take effect when you save.

## IR Remote dashboard card

After updating the integration, restart Home Assistant and refresh the browser. Edit a dashboard, choose **Add card → IR Remote**, and select an appliance remote. The integration loads the card locally. No separate dashboard resource is needed.

When adding a card by entity, select a remote from this integration and choose **IR Remote** under **Community**. The suggestion uses that remote and selects the layout automatically.

**Automatic** uses a model-specific layout for the Samsung HW-H7500 and Apple TV (2nd / 3rd generation). Otherwise the card uses the learned appliance type or a recognized catalog category. Ambiguous categories such as amplifiers and general home appliances get a generic keypad. Choose **Layout** to override it.

Tap once to send one command. Hold a volume up or down key to repeat until you release it. Each step waits for the previous request to finish. The card does not infer mute or power state. Play and Pause stay separate when the profile stores them separately.

### Arrange your own remote

Choose **Layout → Custom** in the visual editor. Select a command under **+ Row** to start a row and **+ Key** to add up to four buttons per row. Select an assigned key and choose **Swap with** to exchange positions, or **Remove** to take it out of the layout. This leaves its saved signal intact. Unplaced commands appear under **More buttons**. With no matching rows, the card shows all available commands as a keypad.

For YAML, use the exact names from the remote's `commands` attribute. For example, this puts the Samsung soundbar's volume controls above the playback row.

```yaml
type: custom:infrared-remote-card
entity: remote.samsung_hw_h7500
template: custom
rows:
  - [PowerToggle, Source]
  - [VolumeDown, Mute, VolumeUp]
  - [SkipBack, Play, Pause, SkipForward]
```

Omit `template` for automatic selection. Built-in options are `auto`, `soundbar`, `tv`, `receiver`, `projector`, `set_top_box`, `media_player`, `apple_tv`, `fan`, `light`, `climate`, `blinds`, and `generic`. Only `custom` uses `rows`. Climate presets send the saved signal for that exact mode and temperature.

## Tests

Run `python -m unittest discover -s tests` in a Home Assistant Core 2026.12 environment with the client version pinned in the integration manifest.

Open `tests/remote-card.html` in a browser to run simulated button and editor checks. The page shows **PASS** when they succeed.
