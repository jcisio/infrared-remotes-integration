# Physical remote card

Keep one Home Assistant device per appliance. Use its existing remote.send_command action for momentary presses. Leave power feedback, media controls, stored profiles and IR transmission unchanged.

1. **Check the reference remote.** Compare [Samsung HW-H7500 manual, pages 9–10](https://tout-telecommandes.fr/docs/Sa/Samsung-HW-H75007501.pdf#page=9) with [catalog profile 265203](https://ir.jcisio.com/v1/devices/265203/profile). Account for all 21 commands. Keep separate Play and Pause actions together and put extra direct inputs under More buttons.
2. **Expose the controls.** Publish command names and a suggested layout on the remote. Verify catalog and learned profiles, including unknown appliances, without exposing IR data.
3. **Build the card.** Bundle a local dashboard resource with the integration. Offer automatic layout selection and a manual override in the editor. Match the soundbar's volume rocker, transport and audio rows. Use a directional pad and channel controls for TVs. Fall back to a generic keypad. Hide absent keys and retain every unmatched command.
4. **Verify and document.** Exercise all Samsung commands, partial learned profiles, TV navigation, offline controls and the editor. Run the integration tests, check mobile sizing, and document setup. Use simulated presses only.

## Follow-up after v0.3.0

Steps 1–4 shipped in v0.3.0. Keep the existing Samsung mapping and automatic suggestions.

5. **Cover more appliances.** Map the remaining learned device categories and unambiguous [catalog types](https://ir.jcisio.com/v1/device-types). Keep ambiguous categories generic. Verify [Apple TV profile 274182](https://ir.jcisio.com/v1/devices/274182/profile) against the [aluminium Apple Remote](https://support.apple.com/en-gb/103233). Keep Play and Pause separate since the profile has no combined command.
6. **Repeat volume while held.** Simulate short taps, sustained presses, cancellation, slow sends, errors and card removal. Only volume steps may repeat.
7. **Support user-defined layouts.** Arrange exact saved commands in rows in the visual editor or YAML. Verify that custom names survive, missing keys cannot send commands, and unplaced commands stay accessible.

**Verification for steps 5–7:** Completed locally with Home Assistant Core 2026.12.0 and simulated browser presses. The card tests cover all nine added layouts, custom row edits and swaps, exact command names, missing commands, and volume hold cancellation. A separate 1.2-second pointer hold sent four simulated volume steps, followed by one step on the next tap. No live IR commands were sent.
