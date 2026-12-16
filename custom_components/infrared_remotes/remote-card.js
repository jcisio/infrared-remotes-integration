// Each built-in slot lists a display label followed by equivalent command names.
const power = "⏻|PowerToggle|Power";
const powerRow = [power, "Source|Input|InputNext"];
const discretePower = ["On|PowerOn", "Off|PowerOff"];
const volume = ["Vol −|VolumeDown|VolDown|Volume-", "Mute", "Vol +|VolumeUp|VolUp|Volume+"];
const playback = ["⏮|SkipBack|Previous", "▶Ⅱ|PlayPause", "▶|Play", "Ⅱ|Pause", "⏭|SkipForward|Next"];
const pad = [
  [null, "▲|DirectionUp|Up|CursorUp", null],
  ["◀|DirectionLeft|Left|CursorLeft", "OK|Select|Enter", "▶|DirectionRight|Right|CursorRight"],
  [null, "▼|DirectionDown|Down|CursorDown", null],
];
const navigation = [...pad, ["Back|Return", "Home", "Menu"]];
const numbers = [["1", "2", "3"], ["4", "5", "6"], ["7", "8", "9"], [null, "0", null]];
const layouts = {
  soundbar: [
    powerRow,
    ["Vol +|VolumeUp|VolUp|Volume+", "Mute"],
    ["Vol −|VolumeDown|VolDown|Volume-", "Repeat"],
    playback,
    ["Sound effect", "Surround|SurroundSound", "Audio sync"],
    ["BT power|BluetoothPower", "EQ / Woofer|EqualizerWoofer", "Anynet+"],
    ["Bass −|BassDown", "Bass +|BassUp", "Sound mode"],
  ],
  tv: [
    powerRow,
    ["Vol +|VolumeUp|VolUp|Volume+", "Mute", "CH +|ChannelUp|ChUp"],
    ["Vol −|VolumeDown|VolDown|Volume-", "Guide", "CH −|ChannelDown|ChDown"],
    ...navigation, playback, ...numbers,
  ],
  receiver: [
    powerRow, discretePower, volume,
    ["HDMI 1|InputHDMI1", "HDMI 2|InputHDMI2", "TV|InputTV", "Aux|InputAux"],
    ["Stereo", "Surround|SurroundSound", "Sound mode"],
    ["Zone 2|Zone2PowerToggle", "Zone 3|Zone3PowerToggle"], ...navigation,
  ],
  projector: [
    powerRow, discretePower, ["HDMI 1|InputHDMI1", "HDMI 2|InputHDMI2", "Blank"],
    ...navigation, ["Zoom −|ZoomOut", "Lens|LensShift", "Zoom +|ZoomIn"],
    ["Focus −|FocusDown", "Keystone", "Focus +|FocusUp"],
  ],
  set_top_box: [
    powerRow, ["CH −|ChannelDown|ChDown", "Guide", "CH +|ChannelUp|ChUp"],
    ...navigation, ["Info", "Exit", "Record"], playback, ...numbers,
  ],
  media_player: [powerRow, ...navigation, playback, ["Rewind", "Stop", "Fast forward"]],
  apple_tv: [...pad, ["Menu", "▶|Play", "Ⅱ|Pause"]],
  fan: [
    [power, "Timer"], ["Speed −|SpeedDown|FanSpeedDown", "Speed|FanSpeed", "Speed +|SpeedUp|FanSpeedUp"],
    ["Oscillate|Oscillation|Swing", "Mode"],
  ],
  light: [
    [power], discretePower, ["Dimmer|BrightnessDown|Dim", "Brighter|BrightnessUp|Bright"],
    ["Red", "Green", "Blue", "White"], ["Color|Colour", "Mode"],
  ],
  climate: [
    [power, "Mode"], discretePower,
    ["Temp −|TempDown|TemperatureDown", "Temp +|TempUp|TemperatureUp"],
    ["Cool", "Heat", "Dry"], ["Fan only", "Fan speed", "Swing"],
    ["Timer", "Sleep"],
  ],
  blinds: [["Open|Up", "Stop", "Close|Down"]],
  generic: [],
};

const layoutNames = {
  auto: "Automatic", soundbar: "Soundbar", tv: "TV", receiver: "AV receiver",
  projector: "Projector", set_top_box: "Set-top box", media_player: "Media player",
  apple_tv: "Apple TV (2nd / 3rd generation)", fan: "Fan", light: "Light",
  climate: "Climate / air conditioner", blinds: "Blinds / curtains", generic: "Generic",
  custom: "Custom",
};

const normalize = name => name.toLowerCase().replace(/−/g, "-").replace(/[\s_]|-(?=\w)/g, "");
const volumeSteps = new Set(["volumeup", "volumedown", "volup", "voldown", "vol+", "vol-", "volume+", "volume-"]);

function element(tag, text = "") {
  const el = document.createElement(tag);
  el.textContent = text;
  return el;
}

function isInfraredRemote(hass, id) {
  return id.startsWith("remote.") && hass.entities[id]?.platform === "infrared_remotes";
}

class InfraredRemoteCard extends HTMLElement {
  static getConfigElement() {
    return element("infrared-remote-editor");
  }

  static getStubConfig(hass) {
    const entity = Object.keys(hass.states).find(id => isInfraredRemote(hass, id));
    return { entity: entity || "" };
  }

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
  }

  setConfig(config) {
    if (config.template === "custom" && config.rows !== undefined &&
        (!Array.isArray(config.rows) || config.rows.some(row => !Array.isArray(row) ||
          row.length > 4 || row.some(name => typeof name !== "string")))) {
      throw new Error("Custom rows must each contain up to four command names.");
    }
    this.config = config;
    this.render();
  }

  set hass(hass) {
    const previous = this._hass?.states[this.config?.entity];
    this._hass = hass;
    if (!this.shadowRoot.childElementCount || previous !== hass.states[this.config?.entity]) this.render();
  }

  disconnectedCallback() {
    this.stopHold?.();
  }

  enableVolumeHold(button, send) {
    let repeated = false;
    button.style.touchAction = "none";
    button.oncontextmenu = event => event.preventDefault();
    button.onpointerdown = event => {
      if (!event.isPrimary || event.button !== 0) return;
      this.stopHold?.();
      repeated = false;
      button.setPointerCapture(event.pointerId);
      const controller = new AbortController();
      const { signal } = controller;
      const stop = () => {
        clearTimeout(timer);
        controller.abort();
        this.stopHold = null;
      };
      const repeat = async () => {
        repeated = true;
        const sent = await send();
        if (signal.aborted) return;
        if (!sent) stop();
        else timer = setTimeout(repeat, 220);
      };
      let timer = setTimeout(repeat, 450);
      this.stopHold = stop;
      for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
        button.addEventListener(type, stop, { signal });
      }
      window.addEventListener("blur", stop, { signal });
      document.addEventListener("visibilitychange", stop, { signal });
    };
    button.onclick = event => {
      if (!repeated || !event.detail) send();
    };
  }

  render() {
    this.stopHold?.();
    if (!this.config || !this._hass) return;
    const { entity, template } = this.config;
    const state = this._hass.states[entity];
    const card = element("ha-card");
    const style = element("style", `
      ha-card { display: block; padding: 16px; }
      section { max-width: 320px; margin: auto; }
      h3 { font-size: 16px; text-align: center; margin: 0 0 16px; overflow-wrap: anywhere; }
      .row, .keys { display: grid; gap: 6px; margin: 6px 0; }
      .row { grid-auto-columns: minmax(0, 1fr); grid-auto-flow: column; }
      .row:first-of-type, .row:has(.transport) { margin-bottom: 14px; }
      .row:has(.transport) { margin-top: 14px; }
      .keys { grid-template-columns: repeat(auto-fit, minmax(min(88px, 100%), 1fr)); }
      button { color: var(--primary-text-color, #172334); background: var(--secondary-background-color, #eff2f5);
        border: 1px solid var(--divider-color, #dce1e6); border-radius: 16px; min-height: 46px;
        padding: 6px 3px; font: 500 14px/1.2 system-ui; overflow-wrap: anywhere; cursor: pointer;
        touch-action: manipulation; }
      button.transport, button.nav { background: #293745; color: white; border: 0; font-size: 17px; }
      button.power { color: white; background: #b52e39; font-size: 21px; }
      button:active { background: var(--primary-color, #147faf); color: white; }
      summary { text-align: center; padding: 12px; cursor: pointer; color: var(--primary-color); }
      [role=alert] { color: var(--error-color); }
    `);
    const panel = element("section");
    card.append(panel);
    this.shadowRoot.replaceChildren(style, card);
    panel.append(element("h3", state?.attributes.friendly_name || entity || "IR Remote"));
    if (!state || state.state === "unavailable" || !Array.isArray(state.attributes.commands)) {
      panel.append(element("p", state?.state === "unavailable" ? "Remote unavailable" : "Select an Infrared (IR) Remotes entity."));
      return;
    }

    const error = element("div");
    error.setAttribute("role", "alert");
    const key = (name, label) => {
      const button = element("button", label);
      button.title = name;
      button.setAttribute("aria-label", name);
      if (label === "⏻") button.className = "power";
      const send = async () => {
        error.textContent = "";
        try {
          await this._hass.callService("remote", "send_command", { entity_id: entity, command: name });
          return true;
        } catch (err) {
          error.textContent = err.message || "Could not send command";
        }
      };
      if (volumeSteps.has(normalize(name))) this.enableVolumeHold(button, send);
      else button.onclick = send;
      return button;
    };

    const remaining = new Set(state.attributes.commands);
    const layout = template && template !== "auto" ? template : state.attributes.remote_layout;
    const custom = layout === "custom";
    const builtIn = Object.hasOwn(layouts, layout) ? layouts[layout] : [];
    const rows = custom ? this.config.rows ?? [] : builtIn;
    for (const slots of rows) {
      const row = element("div");
      row.className = "row";
      for (const slot of slots) {
        const [label, ...aliases] = custom ? [slot] : slot?.split("|") ?? [];
        const names = [label, ...aliases].filter(Boolean).map(normalize);
        const match = custom ? (remaining.has(slot) && slot)
          : [...remaining].find(name => names.includes(normalize(name)));
        if (match) {
          remaining.delete(match);
          const button = key(match, label);
          if (slots === playback) button.className = "transport";
          else if (pad.includes(slots)) button.className = "nav";
          row.append(button);
        } else if (slots.includes(null) || pad.includes(slots)) {
          row.append(element("span"));
        }
      }
      if (row.querySelector("button")) panel.append(row);
    }
    if (layout === "climate") {
      const presets = element("div");
      presets.className = "keys";
      for (const name of remaining) {
        if (/^(cool|heat)\s*\d{1,2}\s*°?[cf]?$/i.test(name)) {
          presets.append(key(name, name));
          remaining.delete(name);
        }
      }
      if (presets.childElementCount) panel.append(presets);
    }
    if (remaining.size) {
      const keys = element("div");
      keys.className = "keys";
      for (const name of remaining) keys.append(key(name, name));
      if (panel.querySelector("button")) {
        const more = element("details");
        more.append(element("summary", "More buttons"), keys);
        panel.append(more);
      } else {
        panel.append(keys);
      }
    }
    panel.append(error);
  }
}

class InfraredRemoteEditor extends HTMLElement {
  setConfig(config) {
    this.config = config;
    this.render();
  }

  set hass(hass) {
    this._hass = hass;
    if (!this.childElementCount) this.render();
  }

  update(changes) {
    this.config = { ...this.config, ...changes };
    this.render();
    this.dispatchEvent(new CustomEvent("config-changed", {
      detail: { config: this.config }, bubbles: true, composed: true,
    }));
  }

  render() {
    if (!this.config || !this._hass) return;
    this.replaceChildren();
    const options = Object.keys(this._hass.states).filter(id => isInfraredRemote(this._hass, id));
    const fields = {
      entity: { "": "Choose a remote", ...Object.fromEntries(options.map(id => [id, id])) },
      template: layoutNames,
    };
    for (const [field, values] of Object.entries(fields)) {
      const label = element("label", field === "entity" ? "Remote " : "Layout ");
      const select = element("select");
      select.style.cssText = "width:100%;padding:10px;margin:6px 0 16px;font:inherit";
      for (const [value, name] of Object.entries(values)) select.add(new Option(name, value));
      select.value = this.config[field] || (field === "entity" ? "" : "auto");
      select.onchange = () => this.update({ [field]: select.value });
      label.append(select);
      this.append(label);
    }
    if (this.config.template === "custom") this.renderRows();
  }

  renderRows() {
    const commands = this._hass.states[this.config.entity]?.attributes.commands ?? [];
    const rows = this.config.rows ?? [];
    const used = new Set(rows.flat());
    this.append(element("p", "Choose up to four keys per row. Unused keys remain available under More buttons."));
    for (const [index, row] of [...rows, []].entries()) {
      const group = element("div");
      group.style.cssText = "display:flex;gap:4px;margin-bottom:8px";
      const slots = row.length < 4 ? [...row, ""] : row;
      for (const [column, name] of slots.entries()) {
        const select = element("select");
        select.style.cssText = "flex:1;min-width:0;padding:8px 0";
        select.setAttribute("aria-label", `Row ${index + 1}, key ${column + 1}`);
        select.add(new Option(name ? "Remove" : row.length ? "+ Key" : "+ Row", ""));
        if (name) select.add(new Option(name, name));
        for (const command of commands) {
          if (!used.has(command)) select.add(new Option(command, command));
          else if (name && name !== command) select.add(new Option("Swap with " + command, command));
        }
        select.value = name;
        select.onchange = () => {
          const next = rows.map(keys => keys.map(key => key === select.value ? name : key));
          next[index] ??= [];
          if (select.value) next[index][column] = select.value;
          else next[index].splice(column, 1);
          this.update({ rows: next.filter(keys => keys.length) });
        };
        group.append(select);
      }
      this.append(group);
    }
  }
}

customElements.define("infrared-remote-editor", InfraredRemoteEditor);
customElements.define("infrared-remote-card", InfraredRemoteCard);
(window.customCards ??= []).push({
  getEntitySuggestion(hass, entity) {
    if (!isInfraredRemote(hass, entity)) return null;
    return { config: { type: "custom:infrared-remote-card", entity } };
  },
  type: "infrared-remote-card", name: "IR Remote", description: "Physical remote controls for Infrared (IR) Remotes.",
});
