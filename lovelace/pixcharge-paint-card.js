/**
 * PixCharge Paint Card – freihändiges Malprogramm (wie MS Paint) für das
 * ORICO PixCharge PC-15-1C (Integration "pixcharge", 16×16-Matrix).
 *
 * Funktionen:
 *  - Freihändiges Zeichnen auf dem 16×16-Canvas (Canvas-Element, skaliert,
 *    pixelated): Pinsel mit 3 Größen (1/2/3 Pixel), Radierer, Füllen,
 *    eigene Farben (Palette + Farbwähler + zuletzt benutzte),
 *    Rückgängig/Wiederholen (Strg+Z / Strg+Umschalt+Z).
 *  - „Auf Matrix anzeigen" sendet den ganzen Canvas-Zustand in einem Schritt
 *    (pixcharge.set_matrix); optional sendet jeder Strich am Ende sofort
 *    (live: true).
 *  - Entwürfe speichern/wieder öffnen/löschen (pixcharge.save_painting /
 *    get_painting / show_painting / delete_painting) in einem eigenen
 *    Gemälde-Modus-Tab: Dropdown, Raster-Vorschau, Buttons.
 *  - Power-Button, Kopfstand, Matrix laden (aktueller Gerätstand in den Editor)
 *
 * Installation: Lovelace → Einstellungen → Karten → "Custom card (raw JavaScript)"
 * und diesen Code als Ressource hinzufügen. Danach:
 *
 * type: custom:pixcharge-paint-card
 * entity: light.display
 * title: PixCharge Paint
 * # optional:
 * live: false          # true = jeder Strich wird am Ende sofort gesendet
 * cell_size: 20        # Kantenlänge eines Pixels in px (Standard 20, 8–40)
 */

const PC_PALETTE = [
  "#000000", "#333333", "#666666", "#999999", "#cccccc", "#ffffff",
  "#7f0000", "#ff0000", "#ff6600", "#ffcc00", "#ffff00", "#99ff00",
  "#00ff00", "#00ff99", "#00ffff", "#00ccff", "#0066ff", "#0000ff",
  "#6600ff", "#cc00ff", "#ff00ff", "#ff0099", "#ff9999", "#ffcc99",
  "#ffffcc", "#ccffcc", "#ccffff", "#ccccff", "#ffccff", "#996633",
  "#cc9966", "#ffccaa", "#660000", "#cc6600", "#006666", "#999900",
];

class PixChargePaintCard extends HTMLElement {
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
      ],
    };
  }

  static getDefaultConfig() {
    return { entity: "", title: "PixCharge Paint", cell_size: 20, live: false };
  }

  static getStubConfig(hass, entities, entitiesFallback) {
    const entity = entities && entities[0] ? entities[0] : "";
    return { entity, title: "PixCharge Paint", cell_size: 20, live: false };
  }

  constructor() {
    super();
    this._hass = null;
    this._config = null;
    this._selected = "#ff0000";
    this._tool = "brush";           // brush | eraser | fill | picker
    this._brushSize = 1;            // 1 | 2 | 3 Pixel
    this._recent = [];
    this._canvas = [];
    this._deviceMatrix = [];
    this._undo = [];
    this._redo = [];
    this._width = 16;
    this._height = 16;
    this._dirty = false;
    this._drawing = false;
    this._eraseStroke = false;
    this._lastX = null;
    this._lastY = null;
    this._built = false;
    this._timer = null;
    this._mode = "malen";           // malen | gemälde
    this._gvCache = {};
    this._onPointerUp = () => {
      if (!this._drawing) return;
      this._drawing = false;
      this._lastX = null;
      this._lastY = null;
      if (this._live()) this._sendCanvas();
    };
    this._onKeyDown = (e) => this._handleKey(e);
  }

  setConfig(config) {
    if (!config || !config.entity) {
      throw new Error("pixcharge-paint-card: Option 'entity' ist erforderlich");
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
    return 8;
  }

  _entity() {
    return this._config.entity;
  }

  _state() {
    return this._hass ? this._hass.states.get(this._entity()) : null;
  }

  _live() {
    const box = this.querySelector("#pc-paint-live");
    return box ? box.checked : Boolean(this._config.live);
  }

  _cellSize() {
    const size = Number(this._config.cell_size);
    return Number.isFinite(size) && size >= 8 && size <= 40 ? size : 20;
  }

  // ------------------------------------------------------------------
  // Zustand des Editors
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
    this._render();
    this._setStatus("Rückgängig");
  }

  _redoStep() {
    if (!this._redo.length) return;
    this._undo.push(this._canvas.slice());
    this._canvas = this._redo.pop();
    this._dirty = true;
    this._render();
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

  // ------------------------------------------------------------------
  // Farben
  // ------------------------------------------------------------------
  _setSelected(color) {
    this._selected = color;
    const picker = this.querySelector("#pc-paint-color");
    if (picker && picker.value.toLowerCase() !== color.toLowerCase()) {
      picker.value = color;
    }
    this.querySelectorAll(".pc-swatch").forEach((el) => {
      el.classList.toggle("active", el.dataset.color === color);
    });
    this._syncChip();
    if (this._tool === "eraser") this._markTool("brush");
  }

  _rememberColor(color) {
    if (color === "#000000") return;
    this._recent = [color, ...this._recent.filter((c) => c !== color)].slice(0, 8);
    this._renderRecent();
  }

  _renderRecent() {
    const row = this.querySelector("#pc-paint-recent");
    if (!row) return;
    row.innerHTML = this._recent
      .map(
        (c) =>
          `<button class="pc-swatch" data-color="${c}" style="background:${c}" title="${c}"></button>`
      )
      .join("");
    row.querySelectorAll(".pc-swatch").forEach((el) => {
      el.addEventListener("click", () => this._setSelected(el.dataset.color));
    });
  }

  _syncChip() {
    const chip = this.querySelector("#pc-paint-chip");
    if (chip) chip.style.background = this._selected;
  }

  // ------------------------------------------------------------------
  // Canvas: Rendern und Malen
  // ------------------------------------------------------------------
  _render() {
    const canvas = this.querySelector("#pc-paint-canvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, this._width, this._height);
    for (let y = 0; y < this._height; y++) {
      for (let x = 0; x < this._width; x++) {
        const color = this._canvas[y * this._width + x] || "#000000";
        ctx.fillStyle = color;
        ctx.fillRect(x, y, 1, 1);
      }
    }
    this._updateDirtyHint();
  }

  _updateDirtyHint() {
    const el = this.querySelector("#pc-paint-dirty");
    if (el) el.textContent = this._dirty ? "Editor weicht von der Matrix ab" : "";
  }

  _cellFromEvent(e, strict) {
    const canvas = this.querySelector("#pc-paint-canvas");
    if (!canvas) return null;
    const rect = canvas.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) return null;
    const rawX = Math.floor(((e.clientX - rect.left) / rect.width) * this._width);
    const rawY = Math.floor(((e.clientY - rect.top) / rect.height) * this._height);
    if (strict) {
      if (rawX < 0 || rawX >= this._width || rawY < 0 || rawY >= this._height) return null;
      return { x: rawX, y: rawY };
    }
    // Beim Ziehen über den Rand: am Rand bleiben statt zu stoppen.
    return {
      x: Math.max(0, Math.min(this._width - 1, rawX)),
      y: Math.max(0, Math.min(this._height - 1, rawY)),
    };
  }

  _paintAt(x, y, erase) {
    const r = this._brushSize - 1;
    const color = erase ? "#000000" : this._selected;
    for (let dy = -r; dy <= r; dy++) {
      for (let dx = -r; dx <= r; dx++) {
        if (dx * dx + dy * dy > r * r) continue;
        const px = x + dx;
        const py = y + dy;
        if (px < 0 || px >= this._width || py < 0 || py >= this._height) continue;
        const i = py * this._width + px;
        if (this._canvas[i] === color) continue;
        this._canvas[i] = color;
        this._dirty = true;
      }
    }
    this._render();
    if (!erase) this._rememberColor(color);
  }

  _paintLine(x0, y0, x1, y1, erase) {
    const dx = x1 - x0;
    const dy = y1 - y0;
    const steps = Math.max(Math.abs(dx), Math.abs(dy), 1);
    for (let i = 0; i <= steps; i++) {
      const t = i / steps;
      this._paintAt(Math.round(x0 + dx * t), Math.round(y0 + dy * t), erase);
    }
  }

  _fill(x, y, erase) {
    const target = this._canvas[y * this._width + x] || "#000000";
    const color = erase ? "#000000" : this._selected;
    if (target === color) return;
    const stack = [y * this._width + x];
    const seen = new Set();
    while (stack.length) {
      const i = stack.pop();
      if (seen.has(i)) continue;
      seen.add(i);
      if (this._canvas[i] !== target) continue;
      this._canvas[i] = color;
      this._dirty = true;
      const cx = i % this._width;
      const cy = Math.floor(i / this._width);
      if (cx > 0) stack.push(i - 1);
      if (cx < this._width - 1) stack.push(i + 1);
      if (cy > 0) stack.push(i - this._width);
      if (cy < this._height - 1) stack.push(i + this._width);
    }
    this._render();
    this._sendIfLive();
  }

  _sendIfLive() {
    if (this._live()) this._sendCanvas();
  }

  // ------------------------------------------------------------------
  // Pointer-Events
  // ------------------------------------------------------------------
  _onPointerDown(e) {
    const cell = this._cellFromEvent(e, true);
    if (!cell) return;
    e.preventDefault();
    try {
      e.target.setPointerCapture(e.pointerId);
    } catch (_err) { /* ältere Browser */ }
    const erase = e.button === 2 || this._tool === "eraser";
    if (this._tool === "picker") {
      const idx = cell.y * this._width + cell.x;
      this._setSelected(this._canvas[idx] || "#000000");
      this._setStatus("Farbe übernommen");
      this._markTool("brush");
      return;
    }
    this._pushUndo();
    this._eraseStroke = erase;
    if (this._tool === "fill") {
      this._fill(cell.x, cell.y, erase);
      return;
    }
    this._drawing = true;
    this._lastX = cell.x;
    this._lastY = cell.y;
    this._paintAt(cell.x, cell.y, erase);
  }

  _onPointerMove(e) {
    if (!this._drawing || e.buttons === 0) return;
    const cell = this._cellFromEvent(e, false);
    if (!cell) return;
    const erase = this._eraseStroke;
    this._paintLine(this._lastX, this._lastY, cell.x, cell.y, erase);
    this._lastX = cell.x;
    this._lastY = cell.y;
  }

  _markTool(tool) {
    this._tool = tool;
    this.querySelectorAll(".pc-tool").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tool === tool);
    });
  }

  _setBrushSize(size) {
    this._brushSize = size;
    this.querySelectorAll(".pc-brush").forEach((btn) => {
      btn.classList.toggle("active", Number(btn.dataset.brush) === size);
    });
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

  _sendCanvas() {
    this._callAsync("set_matrix", {
      entity_id: this._entity(),
      colors: this._canvas.slice(),
    }).then(() => {
      this._deviceMatrix = this._canvas.slice();
      this._dirty = false;
      this._updateDirtyHint();
      this._setStatus("Entwurf auf die Matrix gesendet");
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
    this._render();
    this._setStatus("Matrix in den Editor geladen");
  }

  // ------------------------------------------------------------------
  // Gemälde (Entwürfe): Speichern / Öffnen / Anzeigen / Löschen
  // ------------------------------------------------------------------
  _gvName() {
    const input = this.querySelector("#pc-paint-gv-name");
    const typed = input ? input.value.trim() : "";
    if (typed) return typed;
    const select = this.querySelector("#pc-paint-gv-select");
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
      const input = this.querySelector("#pc-paint-gv-name");
      if (input) input.value = name;
      this._setStatus(`Entwurf '${name}' gespeichert`);
      this._syncState();
      this._gvPreview();
    });
  }

  _gvShow() {
    const select = this.querySelector("#pc-paint-gv-select");
    const name = select ? select.value : "";
    if (!name) {
      this._setStatus("Bitte zuerst einen Entwurf auswählen.");
      return;
    }
    this._callAsync("show_painting", { entity_id: this._entity(), name }).then(() => {
      this._setStatus(`Entwurf '${name}' auf der Matrix`);
      this._syncState();
    });
  }

  async _gvOpen() {
    const select = this.querySelector("#pc-paint-gv-select");
    const name = select ? select.value : "";
    if (!name) {
      this._setStatus("Bitte zuerst einen Entwurf auswählen.");
      return;
    }
    const colors = await this._gvFetchPixels(name);
    if (!colors) {
      this._setStatus(`Entwurf '${name}' konnte nicht geladen werden.`);
      return;
    }
    this._pushUndo();
    this._canvas = colors.slice(0, this._width * this._height);
    while (this._canvas.length < this._width * this._height) this._canvas.push("#000000");
    this._dirty = true;
    this._setMode("malen");
    this._render();
    this._setStatus(`Entwurf '${name}' in den Editor geladen`);
  }

  _gvDelete() {
    const select = this.querySelector("#pc-paint-gv-select");
    const name = select ? select.value : "";
    if (!name) {
      this._setStatus("Bitte zuerst einen Entwurf auswählen.");
      return;
    }
    if (!window.confirm(`Entwurf '${name}' wirklich löschen?`)) return;
    this._callAsync("delete_painting", { entity_id: this._entity(), name }).then(() => {
      delete this._gvCache[name];
      this._setStatus(`Entwurf '${name}' gelöscht`);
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
    const select = this.querySelector("#pc-paint-gv-select");
    if (select) this._fillSelect(select, attrs.paintings, "keine Entwürfe");
    const el = this.querySelector("#pc-paint-gv-preview");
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
      this._setStatus(`Entwurf '${name}' konnte nicht geladen werden.`);
      return;
    }
    this._gvCache[name] = colors;
    this._renderPreview(colors);
  }

  _renderPreview(colors) {
    const el = this.querySelector("#pc-paint-gv-preview");
    if (!el) return;
    el.innerHTML = "";
    el.style.gridTemplateColumns = `repeat(${this._width}, 14px)`;
    for (let i = 0; i < this._width * this._height; i++) {
      const cell = document.createElement("div");
      cell.className = "pc-gv-cell";
      cell.style.backgroundColor = colors[i] || "#000000";
      el.appendChild(cell);
    }
  }

  // ------------------------------------------------------------------
  // Modus-Umschalter
  // ------------------------------------------------------------------
  _setMode(mode) {
    this._mode = mode;
    const card = this.querySelector(".pc-paint-card");
    if (card) card.setAttribute("data-mode", mode);
    this.querySelectorAll(".pc-mode-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.mode === mode);
      btn.setAttribute("aria-selected", btn.dataset.mode === mode ? "true" : "false");
    });
    if (mode === "gemälde") this._gvPreview();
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
    const title = this._config.title || "PixCharge Paint";
    const cell = this._cellSize();
    if (this._canvas.length !== this._width * this._height) this._canvas = this._blank();

    this.innerHTML = `
      <style>
        .pc-paint-card { background: #111418; border-radius: 12px; padding: 12px; color: #e8eaed; }
        .pc-paint-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; flex-wrap: wrap; gap: 8px; }
        .pc-paint-title { font-weight: 600; font-size: 15px; }
        .pc-paint-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 8px; }
        .pc-paint-btn { background: #2b3238; color: #e8eaed; border: none; border-radius: 6px; padding: 6px 10px; cursor: pointer; font-size: 13px; }
        .pc-paint-btn:hover { background: #3a434c; }
        .pc-paint-btn.primary { background: #1f6feb; }
        .pc-paint-btn.primary:hover { background: #2f7ffb; }
        .pc-paint-btn.danger { background: #5a1f1f; }
        .pc-paint-btn.danger:hover { background: #7a2b2b; }
        .pc-tool { background: #2b3238; color: #e8eaed; border: 1px solid #3a434c; border-radius: 6px; padding: 6px 9px; cursor: pointer; font-size: 13px; }
        .pc-tool.active { background: #1f6feb; border-color: #4d90fe; }
        .pc-brush { background: #2b3238; color: #e8eaed; border: 1px solid #3a434c; border-radius: 6px; padding: 6px 8px; cursor: pointer; font-size: 11px; }
        .pc-brush.active { background: #1f6feb; border-color: #4d90fe; }
        .pc-palette { display: grid; grid-template-columns: repeat(12, 18px); gap: 4px; }
        .pc-swatch { width: 18px; height: 18px; border-radius: 4px; border: 1px solid #3a434c; cursor: pointer; padding: 0; }
        .pc-swatch:hover { outline: 1px solid #8ab4f8; }
        .pc-swatch.active { outline: 2px solid #ffffff; }
        .pc-current { display: flex; gap: 6px; align-items: center; }
        .pc-current .pc-chip { width: 26px; height: 26px; border-radius: 6px; border: 1px solid #3a434c; background: ${this._selected}; }
        .pc-canvas-wrap { width: max-content; margin: 0 auto; }
        #pc-paint-canvas { width: ${this._width * cell}px; height: ${this._height * cell}px; image-rendering: pixelated; border-radius: 6px; background: #000; cursor: crosshair; touch-action: none; user-select: none; display: block; }
        .pc-label { font-size: 12px; color: #9aa4af; }
        .pc-hint { font-size: 11px; color: #6b7683; }
        .pc-status { margin-top: 8px; font-size: 12px; color: #9aa4af; min-height: 18px; }
        .pc-dirty { font-size: 12px; color: #f0b429; }
        .pc-modes { display: flex; gap: 4px; margin-left: auto; margin-right: 10px; }
        .pc-mode-btn { background: #2b3238; border: 1px solid #3a434c; color: #e8eaed; border-radius: 6px; padding: 5px 12px; cursor: pointer; font-size: 12px; }
        .pc-mode-btn:hover { background: #3a434c; }
        .pc-mode-btn.active { background: #1f6feb; border-color: #4d90fe; }
        .pc-gv-preview { display: grid; gap: 1px; margin: 4px 0; }
        .pc-gv-cell { width: 14px; height: 14px; border-radius: 2px; background: #000; }
        .pc-paint-card[data-mode="gemälde"] .pc-paint-editor { display: none; }
        .pc-paint-card:not([data-mode="gemälde"]) .pc-paint-paintings-view { display: none; }
        .pc-paint-paintings-view select { background: #2b3238; color: #e8eaed; border: 1px solid #3a434c; border-radius: 6px; padding: 6px; max-width: 220px; }
        .pc-paint-paintings-view input[type="text"] { background: #1b2026; color: #e8eaed; border: 1px solid #3a434c; border-radius: 6px; padding: 6px; width: 160px; }
      </style>
      <div class="pc-paint-card" data-mode="${this._mode}">
        <div class="pc-paint-header">
          <span class="pc-paint-title">${title}</span>
          <div class="pc-modes" role="tablist" aria-label="Ansicht">
            <button class="pc-mode-btn" data-mode="malen" role="tab">Malen</button>
            <button class="pc-mode-btn" data-mode="gemälde" role="tab">Gemälde</button>
          </div>
          <button class="pc-paint-btn" id="pc-paint-power">An</button>
        </div>

        <div class="pc-paint-editor">
          <div class="pc-paint-row">
            <div class="pc-palette" id="pc-paint-palette"></div>
            <div class="pc-current">
              <span class="pc-chip" id="pc-paint-chip"></span>
              <input type="color" id="pc-paint-color" value="${this._selected}" title="Eigene Farbe">
              <div id="pc-paint-recent"></div>
            </div>
          </div>

          <div class="pc-paint-row">
            <span class="pc-label">Pinsel</span>
            <button class="pc-brush" data-brush="1" title="Pinsel: 1 Pixel">●</button>
            <button class="pc-brush" data-brush="2" title="Pinsel: 3 Pixel">◐</button>
            <button class="pc-brush" data-brush="3" title="Pinsel: 5 Pixel">◉</button>
            <button class="pc-tool" data-tool="brush" title="Pinsel">Pinsel</button>
            <button class="pc-tool" data-tool="eraser" title="Radierer">Radierer</button>
            <button class="pc-tool" data-tool="fill" title="Fläche in der Farbe füllen">Füllen</button>
            <button class="pc-tool" data-tool="picker" title="Farbe von einem Pixel übernehmen">Pipette</button>
            <button class="pc-paint-btn" id="pc-paint-undo" title="Rückgängig (Strg+Z)">Rückgängig</button>
            <button class="pc-paint-btn" id="pc-paint-redo" title="Wiederholen (Strg+Umschalt+Z)">Wiederholen</button>
            <button class="pc-paint-btn" id="pc-paint-clear">Leeren</button>
          </div>

          <div class="pc-canvas-wrap">
            <canvas id="pc-paint-canvas" width="${this._width}" height="${this._height}"></canvas>
          </div>

          <div class="pc-paint-row" style="margin-top:8px">
            <button class="pc-paint-btn primary" id="pc-paint-send">Auf Matrix anzeigen</button>
            <button class="pc-paint-btn" id="pc-paint-load">Matrix laden</button>
            <label class="pc-label"><input type="checkbox" id="pc-paint-live" ${this._config.live ? "checked" : ""}> sofort senden</label>
            <span class="pc-dirty" id="pc-paint-dirty"></span>
          </div>
          <div class="pc-paint-row">
            <span class="pc-hint">Ziehen malt · Rechtsklick radiert · Pinselgröße oben wählbar</span>
          </div>
        </div>

        <div class="pc-paint-paintings-view">
          <div class="pc-paint-row">
            <span class="pc-label">Entwürfe:</span>
            <select id="pc-paint-gv-select"></select>
            <input type="text" id="pc-paint-gv-name" placeholder="Neuer Name">
            <button class="pc-paint-btn primary" id="pc-paint-gv-save">Speichern</button>
          </div>
          <div class="pc-paint-row">
            <div class="pc-gv-preview" id="pc-paint-gv-preview"></div>
          </div>
          <div class="pc-paint-row">
            <button class="pc-paint-btn primary" id="pc-paint-gv-show">Anzeigen</button>
            <button class="pc-paint-btn" id="pc-paint-gv-open">Öffnen (Editor)</button>
            <button class="pc-paint-btn danger" id="pc-paint-gv-delete">Löschen</button>
          </div>
          <div class="pc-paint-row">
            <span class="pc-hint">Entwürfe-Modus: reine Verwaltung – zum Bearbeiten wechsle zu „Malen“.</span>
          </div>
        </div>

        <div class="pc-status" id="pc-paint-status"></div>
      </div>`;

    // Farbpalette
    const palette = this.querySelector("#pc-paint-palette");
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

    // Pinselgröße
    this.querySelectorAll(".pc-brush").forEach((btn) => {
      btn.addEventListener("click", () => this._setBrushSize(Number(btn.dataset.brush)));
    });
    this._setBrushSize(this._brushSize);

    // Canvas: Pointer-Events
    const canvas = this.querySelector("#pc-paint-canvas");
    canvas.addEventListener("pointerdown", (e) => this._onPointerDown(e));
    canvas.addEventListener("pointermove", (e) => this._onPointerMove(e));
    canvas.addEventListener("contextmenu", (e) => e.preventDefault());

    // Werkzeuge
    this.querySelectorAll(".pc-tool").forEach((btn) => {
      btn.addEventListener("click", () => this._markTool(btn.dataset.tool));
    });
    this._markTool(this._tool);

    this.querySelector("#pc-paint-color").addEventListener("input", (e) => {
      this._selected = e.target.value;
      this._syncChip();
      this.querySelectorAll(".pc-swatch").forEach((el) => el.classList.remove("active"));
    });
    this._syncChip();

    this.querySelector("#pc-paint-undo").addEventListener("click", () => this._undoStep());
    this.querySelector("#pc-paint-redo").addEventListener("click", () => this._redoStep());
    this.querySelector("#pc-paint-clear").addEventListener("click", () => {
      this._pushUndo();
      this._canvas = this._blank();
      this._dirty = true;
      this._render();
      this._sendIfLive();
    });

    this.querySelector("#pc-paint-send").addEventListener("click", () => this._sendCanvas());
    this.querySelector("#pc-paint-load").addEventListener("click", () => this._loadMatrix());

    this.querySelector("#pc-paint-power").addEventListener("click", () => {
      const st = this._state();
      if (st && st.state === "on") {
        this._hass.callService("light", "turn_off", { entity_id: this._entity() });
      } else {
        this._hass.callService("light", "turn_on", { entity_id: this._entity() });
      }
    });

    // Gemälde-Modus
    this.querySelectorAll(".pc-mode-btn").forEach((btn) => {
      btn.addEventListener("click", () => this._setMode(btn.dataset.mode));
    });
    this.querySelector("#pc-paint-gv-select").addEventListener("change", () => this._gvPreview());
    this.querySelector("#pc-paint-gv-save").addEventListener("click", () => this._gvSave());
    this.querySelector("#pc-paint-gv-show").addEventListener("click", () => this._gvShow());
    this.querySelector("#pc-paint-gv-open").addEventListener("click", () => this._gvOpen());
    this.querySelector("#pc-paint-gv-delete").addEventListener("click", () => this._gvDelete());

    this._built = true;
    this._setMode(this._mode);
    this._render();
    this._syncState();
  }

  _fillSelect(select, names, placeholder) {
    if (!select) return;
    const list = names || [];
    const html = list.length
      ? list.map((n) => `<option value="${n}">${n}</option>`).join("")
      : `<option value="">${placeholder}</option>`;
    if (select.innerHTML !== html) select.innerHTML = html;
  }

  _setStatus(text) {
    const el = this.querySelector("#pc-paint-status");
    if (el) el.textContent = text;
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
      this._render();
    }

    const power = this.querySelector("#pc-paint-power");
    if (power) power.textContent = st.state === "on" ? "Aus" : "An";
    if (!st.available) this._setStatus("Gerät gerade nicht erreichbar (Bluetooth).");

    this._fillSelect(this.querySelector("#pc-paint-gv-select"), attrs.paintings, "keine Entwürfe");
  }

  destroyed() {
    if (this._timer) clearInterval(this._timer);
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

if (!window.customElements.get("pixcharge-paint-card")) {
  window.customElements.define("pixcharge-paint-card", PixChargePaintCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "pixcharge-paint-card",
    name: "PixCharge Paint Card",
    description: "Freihändiges Malprogramm (Pinsel, Radierer, Füllen) mit Entwurfsverwaltung für die PixCharge Power Bank (PC-15-1C)",
  });
}
