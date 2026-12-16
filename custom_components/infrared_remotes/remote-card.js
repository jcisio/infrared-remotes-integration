// Each slot lists a display label followed by equivalent command names.
const powerRow = ["⏻|PowerToggle|Power", "Source|Input|InputNext"];
const playback = ["⏮|SkipBack|Previous", "▶Ⅱ|PlayPause", "▶|Play", "Ⅱ|Pause", "⏭|SkipForward|Next"];
const layouts = {
  soundbar: [
    powerRow,
    ["Vol +|VolumeUp|VolUp", "Mute"],
    ["Vol −|VolumeDown|VolDown", "Repeat"],
    playback,
    ["Sound effect", "Surround|SurroundSound", "Audio sync"],
    ["BT power|BluetoothPower", "EQ / Woofer|EqualizerWoofer", "Anynet+"],
  ],
  tv: [
    powerRow,
    ["Vol +|VolumeUp|VolUp", "Mute", "CH +|ChannelUp|ChUp"],
    ["Vol −|VolumeDown|VolDown", "Guide", "CH −|ChannelDown|ChDown"],
    [null, "▲|DirectionUp|Up|CursorUp", null],
    ["◀|DirectionLeft|Left|CursorLeft", "OK|Select|Enter", "▶|DirectionRight|Right|CursorRight"],
    [null, "▼|DirectionDown|Down|CursorDown", null],
    ["Back|Return", "Home", "Menu"],
    playback,
    ["1", "2", "3"], ["4", "5", "6"], ["7", "8", "9"], [null, "0", null],
  ],
  generic: [],
};

const normalize = name => name.toLowerCase().replace(/[\s_-]+/g, "");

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
    this.config = config;
    this.render();
  }

  set hass(hass) {
    const previous = this._hass?.states[this.config?.entity];
    this._hass = hass;
    if (!this.shadowRoot.childElementCount || previous !== hass.states[this.config?.entity]) this.render();
  }

  render() {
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
      button.onclick = async () => {
        error.textContent = "";
        try {
          await this._hass.callService("remote", "send_command", { entity_id: entity, command: name });
        } catch (err) {
          error.textContent = err.message || "Could not send command";
        }
      };
      return button;
    };

    const remaining = new Set(state.attributes.commands);
    const layout = template && template !== "auto" ? template : state.attributes.remote_layout;
    for (const slots of Object.hasOwn(layouts, layout) ? layouts[layout] : []) {
      const row = element("div");
      row.className = "row";
      for (const slot of slots) {
        const [label, ...aliases] = slot?.split("|") ?? [];
        const names = [label, ...aliases].filter(Boolean).map(normalize);
        const match = [...remaining].find(name => names.includes(normalize(name)));
        if (match) {
          remaining.delete(match);
          const button = key(match, label);
          if (slots === playback) button.className = "transport";
          else if (["▲", "▼", "◀", "OK", "▶"].includes(label)) button.className = "nav";
          row.append(button);
        } else if (slots.includes(null) || slots[1]?.startsWith("OK|")) {
          row.append(element("span"));
        }
      }
      if (row.querySelector("button")) panel.append(row);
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

  render() {
    if (!this.config || !this._hass) return;
    this.replaceChildren();
    const options = Object.keys(this._hass.states).filter(id => isInfraredRemote(this._hass, id));
    const fields = {
      entity: { "": "Choose a remote", ...Object.fromEntries(options.map(id => [id, id])) },
      template: { auto: "Automatic", soundbar: "Soundbar", tv: "TV", generic: "Generic" },
    };
    for (const [field, values] of Object.entries(fields)) {
      const label = element("label", field === "entity" ? "Remote " : "Layout ");
      const select = element("select");
      select.style.cssText = "width:100%;padding:10px;margin:6px 0 16px;font:inherit";
      for (const [value, name] of Object.entries(values)) select.add(new Option(name, value));
      select.value = this.config[field] || (field === "entity" ? "" : "auto");
      select.onchange = () => {
        this.config = { ...this.config, [field]: select.value };
        this.dispatchEvent(new CustomEvent("config-changed", {
          detail: { config: this.config }, bubbles: true, composed: true,
        }));
      };
      label.append(select);
      this.append(label);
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
