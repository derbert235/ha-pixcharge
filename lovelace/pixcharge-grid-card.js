/**
 * PixCharge Grid Card – Lovelace Custom Card für das ORICO PixCharge PC-15-1C
 * (Integration "pixcharge"), passend zur Integration 0.8.
 *
 * Funktionen:
 *  - Pixel-Malprogramm: jedes Pixel mit der Maus malbar (Klicken und Ziehen),
 *    Rechtsklick radiert. Farbpalette, eigener Farbwähler, zuletzt benutzte
 *    Farben, Pipette, Farbeimer, Radierer, Rückgängig/Wiederholen.
 *  - Gemälde: aktuellen Zustand speichern, über das Dropdown wieder öffnen
 *    (ins Malprogramm laden) und löschen (pixcharge.save_painting /
 *    get_painting / show_painting / delete_painting).
 *  - Eigener Gemälde-Modus (Tab in der Card): reine Gemälde-Ansicht ohne
 *    Malprogramm — Dropdown, Raster-Vorschau und Buttons für
 *    Speichern/Anzeigen/Öffnen/Löschen.
 *  - "Auf Matrix anzeigen" sendet den ganzen Zustand in einem Schritt
 *    (pixcharge.set_matrix); optional überträgt jeder Strich sofort ein Pixel.
 *  - Helligkeits-Schieberegler (1-100), An/Aus, Kopfstand
 *  - Bild-Upload (Datei -> Base64 -> pixcharge.upload_image)
 *  - Dropdown gespeicherter Bilder (pixcharge.show_image / delete_image)
 *  - Dropdown aller Profile, z. B. CPU/RAM als Balken (pixcharge.show_profile)
 *
 * Installation: Lovelace -> Einstellungen -> Karten -> "Custom card (raw JavaScript)"
 * und diesen Code als Ressource hinzufügen. Danach:
 *
 * type: custom:pixcharge-grid-card
 * entity: light.pixcharge_display
 * title: PixCharge PC-15-1C
 * # optional:
 * cell_size: 20        # Kantenlänge eines Pixels in px (Standard 20)
 * live: false          # true = jeder Strich sofort auf die Matrix senden
 */

const PC_PALETTE = [
  "#000000", "#333333", "#666666", "#999999", "#cccccc", "#ffffff",
  "#7f0000", "#ff0000", "#ff6600", "#ffcc00", "#ffff00", "#99ff00",
  "#00ff00", "#00ff99", "#00ffff", "#00ccff", "#0066ff", "#0000ff",
  "#6600ff", "#cc00ff", "#ff00ff", "#ff0099", "#ff9999", "#ffcc99",
  "#ffffcc", "#ccffcc", "#ccffff", "#ccccff", "#ffccff", "#996633",
  "#cc9966", "#ffccaa", "#660000", "#cc6600", "#006666", "#999900",
];

class PixChargeGridCard extends HTMLElement {
  // Unterstützt den visuellen Card-Editor in Lovelace (hui-form-editor).
  static getConfigForm() {
    return {
      schema: [
        {
          name: "entity",
          required: true,
          selector: { entity: { filter: { domain: "light" } } },
        },
        { name: "title", selector: { text: {} } },
        {
          name: "cell_size",
          default: 20,
          selector: { number: { min: 8, max: 40, step: 1, mode: "box" } },
        },
        { name: "live", default: false, selector: { boolean: {} } },
        {
          name: "profiles_entity",
          selector: { entity: { filter: { domain: "select" } } },
        },
      ],
    };
  }

  static getDefaultConfig() {
    return { entity: "", title: "PixCharge PC-15-1C", cell_size: 20, live: false };
  }

  static getStubConfig(hass, entities, entitiesFallback) {
    const entity = entities && entities[0] ? entities[0] : "";
    return { entity, title: "PixCharge PC-15-1C", cell_size: 20, live: false };
  }

  constructor() {
    super();
    this._hass = null;
    this._config = null;
    this._selected = "#ff0000";
    this._tool = "brush";
    this._recent = [];
    this._canvas = [];
    this._deviceMatrix = [];
    this._undo = [];
    this._redo = [];
    this._width = 16;
    this._height = 16;
    this._dirty = false;
    this._painting = false;
    this._eraseStroke = false;
    this._built = false;
    this._timer = null;
    this._brightnessTimer = null;
    this._mode = "malen";
    this._gvCache = {};
    this._onPointerUp = () => {
      this._painting = false;
      this._eraseStroke = false;
    };
    this._onKeyDown = (e) => this._handleKey(e);
  }

  setConfig(config) {
    if (!config || !config.entity) {
      throw new Error("pixcharge-grid-card: Option 'entity' ist erforderlich");
    }
    this._config = config;
  }

  setHass(hass) {
    this._hass = hass;
    this._ensureBuilt();
    this._syncState();
    this._startTicker();
  }

  _startTicker() {
    if (this._timer || !this._hass) return;
    this._timer = setInterval(() => this._syncState(), 2000);
    window.addEventListener("pointerup", this._onPointerUp);
    window.addEventListener("pointercancel", this._onPointerUp);
    window.addEventListener("keydown", this._onKeyDown);
  }

  connectedCallback() {
    this._startTicker();
  }

  // Neuere Lovelace-Versionen nutzen den Setter statt setHass().
  set hass(hass) {
    this.setHass(hass);
  }

  getCard() {
    return this;
  }

  getCardSize() {
    return 7;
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

  _cellSize() {
    const size = Number(this._config.cell_size);
    return Number.isFinite(size) && size >= 8 && size <= 40 ? size : 20;
  }

  _live() {
    const box = this.querySelector("#pc-live");
    return box ? box.checked : Boolean(this._config.live);
  }

  // ------------------------------------------------------------------
  // Malprogramm: Zustand des Editors
  // ------------------------------------------------------------------
  _blank() {
    return new Array(this._width * this._height).fill("#000000");
  }

  _pushUndo() {
    this._undo.push(this._canvas.slice());
    if (this._undo.length > 40) this._undo.shift();
    this._redo = [];
  }

  _undoStep() {
    if (!this._undo.length) return;
    this._redo.push(this._canvas.slice());
    this._canvas = this._undo.pop();
    this._dirty = true;
    this._repaintAll();
    this._setStatus("Rückgängig");
  }

  _redoStep() {
    if (!this._redo.length) return;
    this._undo.push(this._canvas.slice());
    this._canvas = this._redo.pop();
    this._dirty = true;
    this._repaintAll();
    this._setStatus("Wiederhergestellt");
  }

  _handleKey(e) {
    if (!this.isConnected) return;
    if (!(e.ctrlKey || e.metaKey)) return;
    const key = e.key.toLowerCase();
    if (key === "z" && !e.shiftKey) {
      e.preventDefault();
      this._undoStep();
    } else if ((key === "z" && e.shiftKey) || key === "y") {
      e.preventDefault();
      this._redoStep();
    }
  }

  _setSelected(color) {
    this._selected = color;
    const picker = this.querySelector("#pc-color");
    if (picker && picker.value.toLowerCase() !== color.toLowerCase()) {
      picker.value = color;
    }
    this.querySelectorAll(".pc-swatch").forEach((el) => {
      el.classList.toggle("active", el.dataset.color === color);
    });
    this._markTool("brush");
  }

  _rememberColor(color) {
    if (color === "#000000") return;
    this._recent = [color, ...this._recent.filter((c) => c !== color)].slice(0, 8);
    this._renderRecent();
  }

  _renderRecent() {
    const row = this.querySelector("#pc-recent");
    if (!row) return;
    row.innerHTML = this._recent
      .map(
        (c) =>
          `<button class="pc-swatch" data-color="${c}" style="background:${c}" title="${c}"></button>`
      )
      .join("");
  }

  _setPixel(index, color) {
    if (index == null || index < 0 || index >= this._canvas.length) return;
    if (this._canvas[index] === color) return;
    this._canvas[index] = color;
    this._dirty = true;
    const cell = this._cellAt(index);
    if (cell) cell.style.backgroundColor = color;
    this._updateDirtyHint();
    if (this._live()) {
      this._call("set_pixel", {
        entity_id: this._entity(),
        x: index % this._width,
        y: Math.floor(index / this._width),
        color,
      });
    }
  }

  _cellAt(index) {
    const grid = this.querySelector("#pc-grid");
    return grid ? grid.children[index] : null;
  }

  _repaintAll() {
    const grid = this.querySelector("#pc-grid");
    if (!grid) return;
    Array.from(grid.children).forEach((cell, i) => {
      cell.style.backgroundColor = this._canvas[i] || "#000000";
    });
    this._updateDirtyHint();
  }

  _floodFill(index, color) {
    const target = this._canvas[index];
    if (target === color) return;
    const w = this._width;
    const h = this._height;
    const stack = [index];
    while (stack.length) {
      const i = stack.pop();
      if (i < 0 || i >= this._canvas.length) continue;
      if (this._canvas[i] !== target) continue;
      this._canvas[i] = color;
      this._dirty = true;
      const cell = this._cellAt(i);
      if (cell) cell.style.backgroundColor = color;
      const x = i % w;
      if (x > 0) stack.push(i - 1);
      if (x < w - 1) stack.push(i + 1);
      if (i - w >= 0) stack.push(i - w);
      if (i + w < w * h) stack.push(i + w);
    }
    this._updateDirtyHint();
    this._sendIfLive();
  }

  _sendIfLive() {
    // Grosse Flchen (Fullen, Alle einfärben, Leeren) in einem Schritt senden.
    if (this._live()) this._sendCanvas();
  }

  _applyTool(index, erase) {
    if (index == null) return;
    if (this._tool === "picker") {
      this._setSelected(this._canvas[index] || "#000000");
      this._setStatus("Farbe übernommen");
      return;
    }
    const color = erase ? "#000000" : this._selected;
    if (this._tool === "bucket") {
      this._floodFill(index, color);
    } else if (this._tool === "eraser" || erase) {
      this._setPixel(index, "#000000");
    } else {
      this._setPixel(index, color);
      if (!erase) this._rememberColor(color);
    }
  }

  _indexFromEvent(e) {
    // Bei Berührung bleibt e.target beim ursprünglich getroffenen Pixel stehen,
    // deshalb zuerst über die Position gehen.
    let el = null;
    if (typeof e.clientX === "number" && typeof e.clientY === "number") {
      el = document.elementFromPoint(e.clientX, e.clientY);
    }
    if (!el || !el.classList || !el.classList.contains("pc-cell")) el = e.target;
    if (!el || !el.classList || !el.classList.contains("pc-cell")) return null;
    const index = Number(el.dataset.i);
    return Number.isNaN(index) ? null : index;
  }

  _onPointerDown(e) {
    const index = this._indexFromEvent(e);
    if (index == null) return;
    e.preventDefault();
    this._pushUndo();
    this._eraseStroke = e.button === 2 || this._tool === "eraser";
    this._applyTool(index, this._eraseStroke);
    // Pipette und Farbeimer wirken nur einmal, Pinsel/Radierer beim Ziehen.
    this._painting = this._tool === "brush" || this._tool === "eraser";
  }

  _onPointerMove(e) {
    if (!this._painting || e.buttons === 0) return;
    const index = this._indexFromEvent(e);
    if (index == null) return;
    this._setPixel(index, this._eraseStroke ? "#000000" : this._selected);
  }

  _markTool(tool) {
    this._tool = tool;
    this.querySelectorAll(".pc-tool").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tool === tool);
    });
  }

  // ------------------------------------------------------------------
  // Gemälde und Matrix übertragen
  // ------------------------------------------------------------------
  _paintingName() {
    const input = this.querySelector("#pc-painting-name");
    const typed = input ? input.value.trim() : "";
    if (typed) return typed;
    const select = this.querySelector("#pc-paintings");
    if (select && select.value) return select.value.replace(/\.png$/i, "");
    const now = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    return `gemalde_${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(
      now.getDate()
    )}_${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
  }

  _savePainting() {
    const name = this._paintingName();
    this._callAsync("save_painting", {
      entity_id: this._entity(),
      name,
      colors: this._canvas.slice(),
    }).then(() => {
      this._setStatus(`Gemälde '${name}' gespeichert`);
      this._syncState();
    });
  }

  async _openPainting() {
    const select = this.querySelector("#pc-paintings");
    const name = select ? select.value : "";
    if (!name) {
      this._setStatus("Bitte zuerst ein Gemälde auswählen.");
      return;
    }
    const colors = await this._paintingPixels(name);
    if (!colors) {
      this._setStatus(`Gemälde '${name}' konnte nicht geladen werden.`);
      return;
    }
    this._pushUndo();
    this._canvas = colors.slice(0, this._width * this._height);
    while (this._canvas.length < this._width * this._height) this._canvas.push("#000000");
    this._dirty = true;
    this._repaintAll();
    const input = this.querySelector("#pc-painting-name");
    if (input) input.value = name.replace(/\.png$/i, "");
    this._setStatus(`Gemälde '${name}' geladen – ändern und neu speichern möglich`);
  }

  async _paintingPixels(name) {
    // Antwort-Aktion: Pixel direkt ins Malprogramm, ohne das Gerät zu berühren.
    try {
      const response = await this._hass.connection.sendMessagePromise({
        type: "call_service",
        domain: "pixcharge",
        service: "get_painting",
        service_data: { entity_id: this._entity(), name },
        return_response: true,
      });
      const colors = response && response.response && response.response.colors;
      if (Array.isArray(colors) && colors.length) return colors;
    } catch (err) {
      console.warn("PixCharge: get_painting nicht verfügbar, Fallback", err);
    }
    // Fallback (ältere Integration): Gemälde anzeigen und Matrix ablesen.
    try {
      await this._callAsync("show_painting", { entity_id: this._entity(), name });
    } catch (err) {
      return null;
    }
    await new Promise((resolve) => setTimeout(resolve, 900));
    const st = this._state();
    return st && st.attributes && st.attributes.matrix ? st.attributes.matrix : null;
  }

  _showPainting() {
    const select = this.querySelector("#pc-paintings");
    const name = select ? select.value : "";
    if (!name) {
      this._setStatus("Bitte zuerst ein Gemälde auswählen.");
      return;
    }
    this._callAsync("show_painting", { entity_id: this._entity(), name }).then(() => {
      this._setStatus(`Gemälde '${name}' auf der Matrix`);
      this._syncState();
    });
  }

  _deletePainting() {
    const select = this.querySelector("#pc-paintings");
    const name = select ? select.value : "";
    if (!name) {
      this._setStatus("Bitte zuerst ein Gemälde auswählen.");
      return;
    }
    if (!window.confirm(`Gemälde '${name}' wirklich löschen?`)) return;
    this._callAsync("delete_painting", { entity_id: this._entity(), name }).then(() => {
      this._setStatus(`Gemälde '${name}' gelöscht`);
      this._syncState();
    });
  }

  // ------------------------------------------------------------------
  // Gemälde-Modus: reine Gemälde-Ansicht (Dropdown + Vorschau + Buttons)
  // ------------------------------------------------------------------
  _setMode(mode) {
    this._mode = mode;
    const card = this.querySelector(".pc-card");
    if (card) card.setAttribute("data-mode", mode);
    this.querySelectorAll(".pc-mode-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.mode === mode);
      btn.setAttribute("aria-selected", btn.dataset.mode === mode ? "true" : "false");
    });
    if (mode === "gemälde") this._gvPreview();
  }

  _gvName() {
    const input = this.querySelector("#pc-gv-name");
    const typed = input ? input.value.trim() : "";
    if (typed) return typed;
    const select = this.querySelector("#pc-gv-select");
    if (select && select.value) return select.value.replace(/\.png$/i, "");
    const now = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    return `gemalde_${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(
      now.getDate()
    )}_${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
  }

  _gvSave() {
    const name = this._gvName();
    this._callAsync("save_painting", {
      entity_id: this._entity(),
      name,
      colors: this._canvas.slice(),
    }).then(() => {
      this._gvCache[name] = this._canvas.slice();
      const input = this.querySelector("#pc-gv-name");
      if (input) input.value = name;
      this._setStatus(`Gemälde '${name}' gespeichert`);
      this._syncState();
      this._gvPreview();
    });
  }

  _gvShow() {
    const select = this.querySelector("#pc-gv-select");
    const name = select ? select.value : "";
    if (!name) {
      this._setStatus("Bitte zuerst ein Gemälde auswählen.");
      return;
    }
    this._callAsync("show_painting", { entity_id: this._entity(), name }).then(() => {
      this._setStatus(`Gemälde '${name}' auf der Matrix`);
      this._syncState();
    });
  }

  async _gvOpen() {
    const select = this.querySelector("#pc-gv-select");
    const name = select ? select.value : "";
    if (!name) {
      this._setStatus("Bitte zuerst ein Gemälde auswählen.");
      return;
    }
    const colors = await this._gvFetchPixels(name);
    if (!colors) {
      this._setStatus(`Gemälde '${name}' konnte nicht geladen werden.`);
      return;
    }
    this._pushUndo();
    this._canvas = colors.slice(0, this._width * this._height);
    while (this._canvas.length < this._width * this._height) this._canvas.push("#000000");
    this._dirty = true;
    this._setMode("malen");
    this._repaintAll();
    this._setStatus(`Gemälde '${name}' in den Editor geladen`);
  }

  _gvDelete() {
    const select = this.querySelector("#pc-gv-select");
    const name = select ? select.value : "";
    if (!name) {
      this._setStatus("Bitte zuerst ein Gemälde auswählen.");
      return;
    }
    if (!window.confirm(`Gemälde '${name}' wirklich löschen?`)) return;
    this._callAsync("delete_painting", { entity_id: this._entity(), name }).then(() => {
      delete this._gvCache[name];
      this._setStatus(`Gemälde '${name}' gelöscht`);
      this._syncState();
      this._gvPreview();
    });
  }

  async _gvFetchPixels(name) {
    // Reine Leseaktion: keine Fallback-Matrix-Anzeige.
    try {
      const response = await this._hass.connection.sendMessagePromise({
        type: "call_service",
        domain: "pixcharge",
        service: "get_painting",
        service_data: { entity_id: this._entity(), name },
        return_response: true,
      });
      const colors = response && response.response && response.response.colors;
      if (Array.isArray(colors) && colors.length) return colors;
    } catch (err) {
      console.warn("PixCharge: get_painting nicht verfügbar", err);
    }
    return null;
  }

  async _gvPreview() {
    const st = this._state();
    const attrs = st ? st.attributes || {} : {};
    const select = this.querySelector("#pc-gv-select");
    if (select) this._fillSelect(select, attrs.paintings, "keine Gemälde");
    const el = this.querySelector("#pc-gv-preview");
    if (!el) return;
    const name = select ? select.value : "";
    if (!name) {
      el.innerHTML = "";
      return;
    }
    const cached = this._gvCache[name];
    if (cached) {
      this._renderPreview(cached);
      return;
    }
    const colors = await this._gvFetchPixels(name);
    if (!colors) {
      el.innerHTML = "";
      this._setStatus(`Gemälde '${name}' konnte nicht geladen werden.`);
      return;
    }
    this._gvCache[name] = colors;
    this._renderPreview(colors);
  }

  _renderPreview(colors) {
    const el = this.querySelector("#pc-gv-preview");
    if (!el) return;
    el.innerHTML = "";
    el.style.gridTemplateColumns = `repeat(${this._width}, 12px)`;
    for (let i = 0; i < this._width * this._height; i++) {
      const cell = document.createElement("div");
      cell.className = "pc-gv-cell";
      cell.style.backgroundColor = colors[i] || "#000000";
      el.appendChild(cell);
    }
  }

  _sendCanvas() {
    this._callAsync("set_matrix", {
      entity_id: this._entity(),
      colors: this._canvas.slice(),
    }).then(() => {
      this._deviceMatrix = this._canvas.slice();
      this._dirty = false;
      this._updateDirtyHint();
      this._setStatus("Gemälde auf die Matrix gesendet");
    });
  }

  _loadMatrix() {
    if (!this._deviceMatrix.length) {
      this._setStatus("Matrix ist gerade unbekannt – Gerät erreichbar?");
      return;
    }
    this._pushUndo();
    this._canvas = this._deviceMatrix.slice();
    this._dirty = false;
    this._repaintAll();
    this._setStatus("Matrix in den Editor geladen");
  }

  _updateDirtyHint() {
    const el = this.querySelector("#pc-dirty");
    if (!el) return;
    el.textContent = this._dirty ? "Editor weicht von der Matrix ab" : "";
  }

  // ------------------------------------------------------------------
  // Home-Assistant-Aufrufe
  // ------------------------------------------------------------------
  _call(service, data) {
    this._callAsync(service, data).catch(() => undefined);
  }

  _callAsync(service, data) {
    if (!this._hass) return Promise.reject(new Error("kein hass"));
    return this._hass
      .callService("pixcharge", service, data)
      .then(() => {
        setTimeout(() => this._syncState(), 300);
      })
      .catch((err) => {
        console.error("PixCharge:", err);
        this._setStatus(`Fehler bei '${service}': ${err.message || err}`);
        throw err;
      });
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

  // ------------------------------------------------------------------
  // Aufbau der Card
  // ------------------------------------------------------------------
  _ensureBuilt() {
    const st = this._state();
    const width = (st && st.attributes.width) || this._config.width || 16;
    const height = (st && st.attributes.height) || this._config.height || 16;
    if (this._built && width === this._width && height === this._height) return;
    this._width = width;
    this._height = height;
    this._build();
  }

  _build() {
    const title = this._config.title || "PixCharge PC-15-1C";
    const cell = this._cellSize();
    if (this._canvas.length !== this._width * this._height) this._canvas = this._blank();

    this.innerHTML = `
      <style>
        .pc-card { background: #111418; border-radius: 12px; padding: 12px; color: #e8eaed; }
        .pc-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; }
        .pc-title { font-weight: 600; font-size: 15px; }
        .pc-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 8px; }
        .pc-btn { background: #2b3238; color: #e8eaed; border: none; border-radius: 6px; padding: 6px 10px; cursor: pointer; font-size: 13px; }
        .pc-btn:hover { background: #3a434c; }
        .pc-btn.primary { background: #1f6feb; }
        .pc-btn.primary:hover { background: #2f7ffb; }
        .pc-btn.danger { background: #5a1f1f; }
        .pc-btn.danger:hover { background: #7a2b2b; }
        .pc-tool { background: #2b3238; color: #e8eaed; border: 1px solid #3a434c; border-radius: 6px; padding: 6px 9px; cursor: pointer; font-size: 13px; }
        .pc-tool.active { background: #1f6feb; border-color: #4d90fe; }
        .pc-slider { width: 130px; }
        .pc-palette { display: grid; grid-template-columns: repeat(12, 18px); gap: 4px; }
        .pc-swatch { width: 18px; height: 18px; border-radius: 4px; border: 1px solid #3a434c; cursor: pointer; padding: 0; }
        .pc-swatch:hover { outline: 1px solid #8ab4f8; }
        .pc-swatch.active { outline: 2px solid #ffffff; }
        .pc-current { display: flex; gap: 6px; align-items: center; }
        .pc-current .pc-chip { width: 26px; height: 26px; border-radius: 6px; border: 1px solid #3a434c; background: ${this._selected}; }
        .pc-grid { display: grid; gap: 2px; touch-action: none; user-select: none; width: max-content; }
        .pc-cell { width: ${cell}px; height: ${cell}px; border: 1px solid #2b3238; border-radius: 3px; background: #000; cursor: crosshair; padding: 0; }
        .pc-cell:hover { outline: 1px solid #8ab4f8; }
        .pc-paintings select, .pc-images select, .pc-profiles select, .pc-paintings-view select {
          background: #2b3238; color: #e8eaed; border: 1px solid #3a434c; border-radius: 6px; padding: 6px; max-width: 220px;
        }
        .pc-paintings input[type="text"], .pc-paintings-view input[type="text"] {
          background: #1b2026; color: #e8eaed; border: 1px solid #3a434c; border-radius: 6px; padding: 6px; width: 160px;
        }
        .pc-label { font-size: 12px; color: #9aa4af; }
        .pc-energy { margin-top: 8px; font-size: 12px; color: #7fd6a1; }
        .pc-status { margin-top: 8px; font-size: 12px; color: #9aa4af; }
        .pc-dirty { font-size: 12px; color: #f0b429; }
        .pc-hint { font-size: 11px; color: #6b7683; }
        .pc-modes { display: flex; gap: 4px; margin-left: auto; margin-right: 10px; }
        .pc-mode-btn { background: #2b3238; border: 1px solid #3a434c; color: #e8eaed; border-radius: 6px; padding: 5px 12px; cursor: pointer; font-size: 12px; }
        .pc-mode-btn:hover { background: #3a434c; }
        .pc-mode-btn.active { background: #1f6feb; border-color: #4d90fe; }
        .pc-gv-preview { display: grid; gap: 1px; margin: 4px 0; }
        .pc-gv-cell { width: 12px; height: 12px; border-radius: 2px; background: #000; }
        .pc-card[data-mode="gemälde"] .pc-editor { display: none; }
        .pc-card:not([data-mode="gemälde"]) .pc-paintings-view { display: none; }
      </style>
      <div class="pc-card" data-mode="${this._mode}">
        <div class="pc-header">
          <span class="pc-title">${title}</span>
          <div class="pc-modes" role="tablist" aria-label="Ansicht">
            <button class="pc-mode-btn" data-mode="malen" role="tab">Malen</button>
            <button class="pc-mode-btn" data-mode="gemälde" role="tab">Gemälde</button>
          </div>
          <button class="pc-btn" id="pc-power">An</button>
        </div>

        <div class="pc-editor">
        <div class="pc-row">
          <div class="pc-palette" id="pc-palette"></div>
          <div class="pc-current">
            <span class="pc-chip" id="pc-chip"></span>
            <input type="color" id="pc-color" value="${this._selected}" title="Eigene Farbe">
            <div id="pc-recent"></div>
          </div>
        </div>

        <div class="pc-row">
          <button class="pc-tool" data-tool="brush" title="Pinsel (ziehen zum Malen)">Pinsel</button>
          <button class="pc-tool" data-tool="eraser" title="Radierer">Radierer</button>
          <button class="pc-tool" data-tool="bucket" title="Fläche in der gewählten Farbe füllen">Füllen</button>
          <button class="pc-tool" data-tool="picker" title="Farbe von einem Pixel übernehmen">Pipette</button>
          <button class="pc-btn" id="pc-undo" title="Rückgängig (Strg+Z)">Rückgängig</button>
          <button class="pc-btn" id="pc-redo" title="Wiederholen (Strg+Umschalt+Z)">Wiederholen</button>
          <button class="pc-btn" id="pc-fill">Alle einfärben</button>
          <button class="pc-btn" id="pc-clear">Leeren</button>
        </div>

        <div class="pc-grid" id="pc-grid"></div>

        <div class="pc-row" style="margin-top:8px">
          <button class="pc-btn primary" id="pc-send">Auf Matrix anzeigen</button>
          <button class="pc-btn" id="pc-load-matrix">Matrix laden</button>
          <label class="pc-label"><input type="checkbox" id="pc-live" ${this._config.live ? "checked" : ""}> sofort senden</label>
          <span class="pc-dirty" id="pc-dirty"></span>
        </div>
        <div class="pc-row">
          <span class="pc-hint">Klicken oder ziehen malt · Rechtsklick radiert · Pipette übernimmt eine Farbe</span>
        </div>

        <div class="pc-row pc-paintings">
          <span class="pc-label">Gemälde:</span>
          <select id="pc-paintings"></select>
          <input type="text" id="pc-painting-name" placeholder="Name für neues Gemälde">
          <button class="pc-btn primary" id="pc-save-painting">Speichern</button>
          <button class="pc-btn" id="pc-open-painting">Öffnen</button>
          <button class="pc-btn" id="pc-show-painting">Anzeigen</button>
          <button class="pc-btn danger" id="pc-delete-painting">Löschen</button>
        </div>

        <div class="pc-row pc-images">
          <span class="pc-label">Bilder:</span>
          <select id="pc-images"></select>
          <button class="pc-btn" id="pc-show">Anzeigen</button>
          <button class="pc-btn danger" id="pc-delete-image">Löschen</button>
          <input type="file" id="pc-upload" accept="image/*">
        </div>

        <div class="pc-row pc-profiles">
          <span class="pc-label">Profile:</span>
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
          <label class="pc-label">Helligkeit
            <input type="range" class="pc-slider" id="pc-brightness" min="1" max="100" value="100">
          </label>
          <label class="pc-label"><input type="checkbox" id="pc-flip"> Kopfstand</label>
        </div>

        <div class="pc-energy" id="pc-energy"></div>
        </div>

        <div class="pc-paintings-view">
          <div class="pc-row">
            <span class="pc-label">Gemälde:</span>
            <select id="pc-gv-select"></select>
            <input type="text" id="pc-gv-name" placeholder="Neuer Name">
            <button class="pc-btn primary" id="pc-gv-save">Speichern</button>
          </div>
          <div class="pc-row">
            <div class="pc-gv-preview" id="pc-gv-preview"></div>
          </div>
          <div class="pc-row">
            <button class="pc-btn primary" id="pc-gv-show">Anzeigen</button>
            <button class="pc-btn" id="pc-gv-open">Öffnen (Editor)</button>
            <button class="pc-btn danger" id="pc-gv-delete">Löschen</button>
          </div>
          <div class="pc-row">
            <span class="pc-hint">Gemälde-Modus: reine Verwaltung – zum Bearbeiten wechsle zu „Malen“.</span>
          </div>
        </div>

        <div class="pc-status" id="pc-status"></div>
      </div>`;

    // Farbpalette
    const palette = this.querySelector("#pc-palette");
    PC_PALETTE.forEach((color) => {
      const swatch = document.createElement("button");
      swatch.className = "pc-swatch";
      swatch.dataset.color = color;
      swatch.style.background = color;
      swatch.title = color;
      swatch.addEventListener("click", () => this._setSelected(color));
      palette.appendChild(swatch);
    });
    this._renderRecent();

    // Pixelraster
    const grid = this.querySelector("#pc-grid");
    grid.style.gridTemplateColumns = `repeat(${this._width}, ${cell}px)`;
    for (let i = 0; i < this._width * this._height; i++) {
      const pixel = document.createElement("div");
      pixel.className = "pc-cell";
      pixel.dataset.i = String(i);
      pixel.title = `Pixel ${i % this._width},${Math.floor(i / this._width)}`;
      pixel.style.backgroundColor = this._canvas[i] || "#000000";
      grid.appendChild(pixel);
    }
    grid.addEventListener("pointerdown", (e) => this._onPointerDown(e));
    grid.addEventListener("pointermove", (e) => this._onPointerMove(e));
    grid.addEventListener("contextmenu", (e) => e.preventDefault());

    // Werkzeuge
    this.querySelectorAll(".pc-tool").forEach((btn) => {
      btn.addEventListener("click", () => this._markTool(btn.dataset.tool));
    });
    this._markTool(this._tool);

    this.querySelector("#pc-color").addEventListener("input", (e) => {
      this._selected = e.target.value;
      this._syncChip();
      this.querySelectorAll(".pc-swatch").forEach((el) => el.classList.remove("active"));
    });
    this._syncChip();

    this.querySelector("#pc-undo").addEventListener("click", () => this._undoStep());
    this.querySelector("#pc-redo").addEventListener("click", () => this._redoStep());

    this.querySelector("#pc-fill").addEventListener("click", () => {
      this._pushUndo();
      this._canvas = new Array(this._width * this._height).fill(this._selected);
      this._dirty = true;
      this._repaintAll();
      this._sendIfLive();
    });

    this.querySelector("#pc-clear").addEventListener("click", () => {
      this._pushUndo();
      this._canvas = this._blank();
      this._dirty = true;
      this._repaintAll();
      this._sendIfLive();
    });

    this.querySelector("#pc-send").addEventListener("click", () => this._sendCanvas());
    this.querySelector("#pc-load-matrix").addEventListener("click", () => this._loadMatrix());

    this.querySelector("#pc-save-painting").addEventListener("click", () => this._savePainting());
    this.querySelector("#pc-open-painting").addEventListener("click", () => this._openPainting());
    this.querySelector("#pc-show-painting").addEventListener("click", () => this._showPainting());
    this.querySelector("#pc-delete-painting").addEventListener("click", () => this._deletePainting());

    // Gemälde-Modus
    this.querySelectorAll(".pc-mode-btn").forEach((btn) => {
      btn.addEventListener("click", () => this._setMode(btn.dataset.mode));
    });
    this.querySelector("#pc-gv-select").addEventListener("change", () => this._gvPreview());
    this.querySelector("#pc-gv-save").addEventListener("click", () => this._gvSave());
    this.querySelector("#pc-gv-show").addEventListener("click", () => this._gvShow());
    this.querySelector("#pc-gv-open").addEventListener("click", () => this._gvOpen());
    this.querySelector("#pc-gv-delete").addEventListener("click", () => this._gvDelete());

    this.querySelector("#pc-power").addEventListener("click", () => {
      const st = this._state();
      if (st && st.state === "on") {
        this._hass.callService("light", "turn_off", { entity_id: this._entity() });
      } else {
        this._hass.callService("light", "turn_on", { entity_id: this._entity() });
      }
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

    this.querySelector("#pc-show").addEventListener("click", () => {
      const name = this.querySelector("#pc-images").value;
      if (name) this._call("show_image", { entity_id: this._entity(), name });
    });

    this.querySelector("#pc-delete-image").addEventListener("click", () => {
      const name = this.querySelector("#pc-images").value;
      if (!name) return;
      if (!window.confirm(`Bild '${name}' wirklich löschen?`)) return;
      this._callAsync("delete_image", { entity_id: this._entity(), name }).then(() => {
        this._setStatus(`Bild '${name}' gelöscht`);
        this._syncState();
      });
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

    this._built = true;
    this._setMode(this._mode);
    this._syncState();
  }

  _syncChip() {
    const chip = this.querySelector("#pc-chip");
    if (chip) chip.style.background = this._selected;
  }

  _setStatus(text) {
    const el = this.querySelector("#pc-status");
    if (el) el.textContent = text;
  }

  _fillSelect(select, names, placeholder) {
    if (!select) return;
    const list = names || [];
    const html = list.length
      ? list.map((n) => `<option value="${n}">${n}</option>`).join("")
      : `<option value="">${placeholder}</option>`;
    if (select.innerHTML !== html) select.innerHTML = html;
  }

  _syncState() {
    const st = this._state();
    if (!st) {
      this._setStatus("Entity nicht gefunden – zuerst die Integration einrichten.");
      return;
    }
    this._ensureBuilt();

    const attrs = st.attributes || {};
    const matrix = attrs.matrix || [];
    const previous = this._deviceMatrix;
    this._deviceMatrix = matrix;
    const changed =
      matrix.length !== previous.length || matrix.some((color, i) => color !== previous[i]);

    // Ungespeicherte Malerei nicht überschreiben.
    if (!this._dirty && matrix.length && changed) {
      this._canvas = matrix.slice();
      this._repaintAll();
    }

    const slider = this.querySelector("#pc-brightness");
    if (slider) {
      slider.value = attrs.device_brightness != null
        ? attrs.device_brightness
        : Math.round(((attrs.brightness || 100) * 100) / 255);
    }

    this._fillSelect(this.querySelector("#pc-paintings"), attrs.paintings, "keine Gemälde");
    this._fillSelect(this.querySelector("#pc-gv-select"), attrs.paintings, "keine Gemälde");
    this._fillSelect(this.querySelector("#pc-images"), attrs.images, "keine Bilder");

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
    window.removeEventListener("pointerup", this._onPointerUp);
    window.removeEventListener("pointercancel", this._onPointerUp);
    window.removeEventListener("keydown", this._onKeyDown);
    this._timer = null;
  }

  destroy() {
    this.destroyed();
  }

  disconnectedCallback() {
    this.destroyed();
  }
}

if (!window.customElements.get("pixcharge-grid-card")) {
  window.customElements.define("pixcharge-grid-card", PixChargeGridCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "pixcharge-grid-card",
    name: "PixCharge Grid Card",
    description: "Pixel-Malprogramm mit Gemälde-Speicher für die PixCharge Power Bank (PC-15-1C)",
  });
}
