# Physical remote card

Keep one Home Assistant device per appliance. Use its existing remote.send_command action for momentary presses. Leave power feedback, media controls, stored profiles and IR transmission unchanged.

1. **Check the reference remote.** Compare [Samsung HW-H7500 manual, pages 9–10](https://tout-telecommandes.fr/docs/Sa/Samsung-HW-H75007501.pdf#page=9) with [catalog profile 265203](https://ir.jcisio.com/v1/devices/265203/profile). Account for all 21 commands. Keep separate Play and Pause actions together and put extra direct inputs under More buttons.
2. **Expose the controls.** Publish command names and a suggested layout on the remote. Verify catalog and learned profiles, including unknown appliances, without exposing IR data.
3. **Build the card.** Bundle a local dashboard resource with the integration. Offer automatic layout selection and a manual override in the editor. Match the soundbar's volume rocker, transport and audio rows. Use a directional pad and channel controls for TVs. Fall back to a generic keypad. Hide absent keys and retain every unmatched command.
4. **Verify and document.** Exercise all Samsung commands, partial learned profiles, TV navigation, offline controls and the editor. Run the integration tests, check mobile sizing, and document setup. Use simulated presses only.
