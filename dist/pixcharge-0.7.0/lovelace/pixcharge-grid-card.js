/**
 * PixCharge Grid Card – Lovelace Custom Card für das ORICO PixCharge PC-15-1C
 * (Integration "pixcharge").
 *
 * Funktionen:
 *  - 16x16 Pixel-Grid: Klick malt mit der ausgewählten Farbe,
 *    Doppelklick öffnet einen Farbwähler für genau dieses Pixel
 *  - Helligkeits-Schieberegler (1-100)
 *  - "Einfärben" und "Löschen"
 *  - Bild-Upload (Datei -> Base64 -> pixcharge.upload_image)
 *  - Dropdown aller gespeicherten Bilder (pixcharge.show_image)
  *  - Dropdown aller Profile, z. B. CPU/RAM als Balken (pixcharge.show_profile)
 *
 * Installation: Lovelace -> Einstellungen -> Karten -> "Custom card (raw JavaScript)"
 * und diesen Code als Ressource hinzufügen. Danach:
 *
 * type: custom:pixcharge-grid-card
 * entity: light.pixcharge_display
 * title: PixCharge PC-15-1C
 */

class PixChargeGridCard extends HTMLElement {
  constructor() {
    this._hass = null;
    this._config = null;
    this._selected = "#ff0000";
    this._timer = null;
    this._brightnessTimer = null;
  }

  setConfig(config) {
    if (!config || !config.entity) {
      throw new Error("pixcharge-grid-card: Option 'entity' ist erforderlich");
    }
    this._config = config;
  }

  setHass(hass) {
    this._hass = hass;
    this._render();
    if (!this._timer) {
      this._timer = setInterval(() => this._syncState(), 2000);
    }
  }

  getCard() {
    return this;
  }

  _entity() {
    return this._config.entity;
  }

  _profilesEntity() {
    return this._config.profiles_entity || "select.profil";
  }

  _state() {
    return this._hass ? this._hass.states.get(this._entity()) : null;
  }

  _energyEntities() {
    return this._config.energy || {
      PV: "sensor.evcc_pv_power",
      Netz: "sensor.evcc_grid_power",
      Haus: "sensor.evcc_home_power",
      Batt: "sensor.evcc_battery_soc",
    };
  }

  _renderEnergyReadout() {
    const el = this.querySelector("#pc-energy");
    if (!el || !this._hass) return;
    const displayState = this._state();
    const attrs = displayState ? displayState.attributes || {} : {};
    const parts = [];
    for (const [label, id] of Object.entries(this._energyEntities())) {
      const st = this._hass.states.get(id);
      if (!st || st.state === "unavailable" || st.state === "unknown") continue;
      const value = parseFloat(st.state);
      if (Number.isNaN(value)) continue;
      const unit = st.attributes.unit_of_measurement || "";
      parts.push(`${label} ${Math.round(value)}${unit ? " " + unit : ""}`);
    }
    const interval = attrs.profile_interval != null ? attrs.profile_interval : 0;
    if (interval) parts.push(`Auto: alle ${interval} s`);
    el.textContent = parts.length ? "Energie live: " + parts.join(" · ") : "";
  }

  _call(service, data) {
    if (!this._hass) return;
    this._hass
      .callService("pixcharge", service, data)
      .then(() => setTimeout(() => this._syncState(), 400))
      .catch((err) => console.error("PixCharge:", err));
  }

  _render() {
    const st = this._state();
    const width = (st && st.attributes.width) || this._config.width || 16;
    const height = (st && st.attributes.height) || this._config.height || 16;
    const title = this._config.title || "PixCharge PC-15-1C";

    this.innerHTML = `
      <style>
        .pc-card { background: #111418; border-radius: 12px; padding: 12px; }
        .pc-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
        .pc-title { font-weight: 600; font-size: 15px; color: #e8eaed; }
        .pc-toolbar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 10px; }
        .pc-btn { background: #2b3238; color: #e8eaed; border: none; border-radius: 6px; padding: 6px 10px; cursor: pointer; font-size: 13px; }
        .pc-btn:hover { background: #3a434c; }
        .pc-slider { width: 140px; }
        .pc-grid { display: grid; gap: 2px; }
        .pc-cell { width: 16px; height: 16px; border: 1px solid #2b3238; border-radius: 3px; background: #000; cursor: pointer; padding: 0; }
        .pc-cell:hover { outline: 1px solid #8ab4f8; }
        .pc-images { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 10px; }
        .pc-images select { background: #2b3238; color: #e8eaed; border: 1px solid #3a434c; border-radius: 6px; padding: 6px; }
        .pc-profiles select { background: #2b3238; color: #e8eaed; border: 1px solid #3a434c; border-radius: 6px; padding: 6px; }
        .pc-energy { margin-top: 8px; font-size: 12px; color: #7fd6a1; }
        .pc-status { margin-top: 8px; font-size: 12px; color: #9aa4af; }
        .pc-picker { display: none; gap: 8px; align-items: center; margin-bottom: 8px; background: #1b2026; border-radius: 8px; padding: 8px; }
      </style>
      <div class="pc-card">
        <div class="pc-header">
          <span class="pc-title">${title}</span>
          <button class="pc-btn" id="pc-power">An</button>
        </div>
        <div class="pc-toolbar">
          <input type="color" id="pc-color" value="${this._selected}">
          <button class="pc-btn" id="pc-fill">Alle einfärben</button>
          <button class="pc-btn" id="pc-clear">Löschen</button>
          <label class="pc-brightness">Helligkeit
            <input type="range" class="pc-slider" id="pc-brightness" min="1" max="100" value="100">
          </label>
          <label><input type="checkbox" id="pc-flip"> Kopfstand</label>
        </div>
        <div class="pc-picker" id="pc-picker">
          <input type="color" id="pc-pick-color" value="#ffffff">
          <button class="pc-btn" id="pc-pick-apply">Pixel färben</button>
          <button class="pc-btn" id="pc-pick-cancel">Abbrechen</button>
        </div>
        <div class="pc-grid" id="pc-grid"></div>
        <div class="pc-images">
          <select id="pc-images"></select>
          <button class="pc-btn" id="pc-show">Bild anzeigen</button>
          <input type="file" id="pc-upload" accept="image/*">
        </div>
        <div class="pc-profiles">
          <select id="pc-profiles"></select>
          <button class="pc-btn" id="pc-show-profile">Profil anzeigen</button>
          <button class="pc-btn" id="pc-show-energy">Energie live</button>
          <select id="pc-interval">
            <option value="0">Auto: aus</option>
            <option value="30">alle 30 s</option>
            <option value="60">alle 1 min</option>
            <option value="120">alle 2 min</option>
            <option value="300">alle 5 min</option>
            <option value="600">alle 10 min</option>
            <option value="3600">alle 1 h</option>
          </select>
        </div>
        <div class="pc-energy" id="pc-energy"></div>
        <div class="pc-status" id="pc-status"></div>
      </div>`;

    const grid = this.querySelector("#pc-grid");
    grid.style.gridTemplateColumns = `repeat(${width}, 18px)`;
    for (let i = 0; i < width * height; i++) {
      const cell = document.createElement("button");
      cell.className = "pc-cell";
      cell.title = `Pixel ${i % width},${Math.floor(i / width)}`;
      cell.addEventListener("click", () => {
        const color = this.querySelector("#pc-color").value;
        this._selected = color;
        cell.style.backgroundColor = color;
        this._call("set_pixel", {
          entity_id: this._entity(),
          x: i % width,
          y: Math.floor(i / width),
          color,
        });
      });
      cell.addEventListener("dblclick", () => {
        const picker = this.querySelector("#pc-picker");
        const pickColor = this.querySelector("#pc-pick-color");
        pickColor.value = cell.style.backgroundColor || "#000000";
        picker.dataset.index = String(i);
        picker.style.display = "flex";
      });
      grid.appendChild(cell);
    }

    this.querySelector("#pc-power").addEventListener("click", () => {
      const st = this._state();
      if (st && st.state === "on") {
        this._hass.callService("light", "turn_off", { entity_id: this._entity() });
      } else {
        this._hass.callService("light", "turn_on", { entity_id: this._entity() });
      }
    });

    this.querySelector("#pc-color").addEventListener("change", (e) => {
      this._selected = e.target.value;
    });

    this.querySelector("#pc-fill").addEventListener("click", () => {
      this._call("fill", { entity_id: this._entity(), color: this._selected });
    });

    this.querySelector("#pc-clear").addEventListener("click", () => {
      this._call("clear", { entity_id: this._entity() });
    });

    this.querySelector("#pc-brightness").addEventListener("input", (e) => {
      const value = Number(e.target.value);
      if (this._brightnessTimer) clearTimeout(this._brightnessTimer);
      this._brightnessTimer = setTimeout(() => {
        this._call("set_brightness", { entity_id: this._entity(), brightness: value });
      }, 300);
    });

    this.querySelector("#pc-flip").addEventListener("change", (e) => {
      this._call("upside_down", { entity_id: this._entity(), enabled: e.target.checked });
    });

    this.querySelector("#pc-pick-apply").addEventListener("click", () => {
      const picker = this.querySelector("#pc-picker");
      const index = Number(picker.dataset.index || "0");
      const color = this.querySelector("#pc-pick-color").value;
      const cell = this.querySelector("#pc-grid").children[index];
      if (cell) cell.style.backgroundColor = color;
      this._call("set_pixel", {
        entity_id: this._entity(),
        x: index % width,
        y: Math.floor(index / width),
        color,
      });
      picker.style.display = "none";
    });

    this.querySelector("#pc-pick-cancel").addEventListener("click", () => {
      this.querySelector("#pc-picker").style.display = "none";
    });

    this.querySelector("#pc-show").addEventListener("click", () => {
      const name = this.querySelector("#pc-images").value;
      if (name) this._call("show_image", { entity_id: this._entity(), name });
    });

    this.querySelector("#pc-show-profile").addEventListener("click", () => {
      const profile = this.querySelector("#pc-profiles").value;
      if (profile) {
        this._call("show_profile", { entity_id: this._entity(), profile });
        this._setStatus(`Profil '${profile}' gesendet`);
      }
    });

    this.querySelector("#pc-show-energy").addEventListener("click", () => {
      this._call("show_profile", { entity_id: this._entity(), profile: "Energie" });
      this._setStatus("Energieprofil gesendet");
    });

    this.querySelector("#pc-interval").addEventListener("change", (event) => {
      const interval = parseInt(event.target.value, 10) || 0;
      this._call("set_profile_interval", { entity_id: this._entity(), interval });
      this._setStatus(
        interval ? `Profil wird alle ${interval} Sekunden aktualisiert` : "Auto-Aktualisierung ausgeschaltet"
      );
    });

    this.querySelector("#pc-upload").addEventListener("change", (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        this._call("upload_image", {
          entity_id: this._entity(),
          name: file.name,
          image: reader.result,
        });
        this._setStatus(`Bild '${file.name}' hochgeladen`);
      };
      reader.readAsDataURL(file);
    });

    this._syncState();
  }

  _setStatus(text) {
    const el = this.querySelector("#pc-status");
    if (el) el.textContent = text;
  }

  _syncState() {
    const st = this._state();
    if (!st) {
      this._setStatus("Entity nicht gefunden – zuerst die Integration einrichten.");
      return;
    }
    const attrs = st.attributes;
    const grid = this.querySelector("#pc-grid");
    if (grid) {
      const matrix = attrs.matrix || [];
      const cells = grid.querySelectorAll(".pc-cell");
      cells.forEach((cell, i) => {
        cell.style.backgroundColor = matrix[i] || "#000000";
      });
    }
    const slider = this.querySelector("#pc-brightness");
    if (slider) {
      slider.value = attrs.device_brightness != null
        ? attrs.device_brightness
        : Math.round(((attrs.brightness || 100) * 100) / 255);
    }
    const select = this.querySelector("#pc-images");
    if (select) {
      const images = attrs.images || [];
      select.innerHTML = images.map((n) => `<option value="${n}">${n}</option>`).join("");
    }

    const profileSelect = this.querySelector("#pc-profiles");
    if (profileSelect) {
      const profileState = this._hass.states.get(this._profilesEntity());
      const profiles = (profileState && profileState.attributes.options && profileState.attributes.options.length)
        ? profileState.attributes.options
        : (attrs.profiles && attrs.profiles.length ? attrs.profiles : ["System", "CPU", "RAM", "Energie", "Keines"]);
      if (profileSelect.innerHTML !== profiles.map((n) => `<option value="${n}">${n}</option>`).join("")) {
        profileSelect.innerHTML = profiles.map((n) => `<option value="${n}">${n}</option>`).join("");
      }
    }
    const intervalSelect = this.querySelector("#pc-interval");
    if (intervalSelect) {
      const configured = attrs.profile_interval != null
        ? attrs.profile_interval
        : (this._config.profile_interval != null ? this._config.profile_interval : 0);
      intervalSelect.value = String(configured);
    }
    this._renderEnergyReadout();
    const power = this.querySelector("#pc-power");
    if (power) power.textContent = st.state === "on" ? "Aus" : "An";
    if (!st.available) this._setStatus("Gerät gerade nicht erreichbar (Bluetooth).");
  }

  destroyed() {
    if (this._timer) clearInterval(this._timer);
    if (this._brightnessTimer) clearTimeout(this._brightnessTimer);
  }

  destroy() {
    this.destroyed();
  }
}

window.customCards = window.customCards || [];
window.customCards.push({
  type: "pixcharge-grid-card",
  name: "PixCharge Grid Card",
  description: "Pixel-Matrix-Editor für PixCharge Power Bank (PC-15-1C)",
});
