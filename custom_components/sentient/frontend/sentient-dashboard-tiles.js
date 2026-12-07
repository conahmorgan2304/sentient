/* On-demand editor for the tiles around the Sentient Dashboard's orb: which, in what order, named what. */
(() => {
  if (customElements.get("sentient-dashboard-tiles")) return;
  const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;",
  })[ch]);

  class SentientDashboardTiles extends HTMLElement {
    set config(config) {
      this._config = config;
      this._names = new Map(config.candidates.map(({id, name}) => [id, name]));
      // A built-in tile keeps its own name and icon until someone types another; only what differs is saved.
      this._rows = config.tiles.map((tile) => {
        const builtin = config.builtin[tile.id];
        return {
          id:tile.id, type:tile.type, area:tile.area || "", entities:[...(tile.entities || [])],
          title:builtin && tile.title === builtin.title ? "" : tile.title,
          icon:builtin && tile.icon === builtin.icon ? "" : tile.icon,
        };
      });
    }

    connectedCallback() {
      if (this.shadowRoot) return;
      const root = this.attachShadow({mode:"open"});
      root.innerHTML = `<style>
        :host{display:block;color:#dffaff;font:inherit;max-height:calc(100% - 64px);overflow:auto}
        button,select,input{font:inherit;color:inherit;background:#0d202b;border:1px solid #306172;border-radius:8px;padding:8px}
        button,select{cursor:pointer}
        button:disabled,select:disabled{opacity:.5;cursor:default}
        :is(button,select,input):focus-visible{outline:2px solid var(--cyan,#00fff7);outline-offset:2px}
        fieldset{min-width:0;margin:0;padding:0;border:0}
        .tile{border:1px solid #264552;border-radius:12px;margin-bottom:10px;padding:10px}
        .heading,.row,.actions{display:flex;align-items:center;gap:6px}
        .heading label{flex:1;min-width:0}
        label{display:block}
        input,select{display:block;box-sizing:border-box;width:100%;margin-top:4px}
        .heading button,.row button{padding:6px 8px}
        .heading button{margin-top:16px}
        .icon-preview{margin-top:16px;color:var(--cyan,#00fff7);--mdc-icon-size:22px}
        ul{padding:0;list-style:none;margin:8px 0}
        .row{justify-content:space-between;margin-top:5px}
        .row span{overflow-wrap:anywhere}
        .actions{flex-wrap:wrap;margin-top:12px}
        .hint{color:#8cabb8;margin:0 0 10px}
        h3{color:var(--cyan,#00fff7);font-size:11px;font-weight:750;letter-spacing:1.54px;text-transform:uppercase;margin:14px 0 6px}
        [data-action=save]{border-color:var(--cyan,#00fff7);color:var(--cyan,#00fff7)}
        [role=status]{color:#ffbe55;margin-bottom:0}
      </style>
      <fieldset></fieldset><p role="status"></p>
      <datalist id="devices">${this._config.candidates.map(({id, name}) =>
        `<option value="${escape(id)}">${escape(name)}</option>`).join("")}</datalist>`;
      this._body = root.querySelector("fieldset");
      this._status = root.querySelector("[role=status]");
      root.addEventListener("input", (event) => {
        const field = event.target;
        const row = this._rows[Number(field.dataset.index)];
        if (!row) return;
        if (field.matches("[data-title]")) row.title = field.value;
        else if (field.matches("[data-icon]")) {
          row.icon = field.value.trim();
          const preview = field.closest(".heading").querySelector(".icon-preview");
          if (preview) preview.setAttribute("icon", /^mdi:[a-z0-9-]+$/.test(row.icon) ? row.icon : this._defaultIcon(row));
        } else return;
        this._status.textContent = "";
      });
      root.addEventListener("change", (event) => {
        const field = event.target;
        const row = this._rows[Number(field.dataset.index)];
        if (!row) return;
        if (field.matches("[data-area]")) row.area = field.value;
        else if (field.matches("[data-add-entity]")) {
          const id = field.value.trim();
          if (this._names.has(id) && !row.entities.includes(id) && row.entities.length < 60) {
            row.entities.push(id);
            this._render(`[data-add-entity][data-index="${field.dataset.index}"]`);
          } else field.value = "";
        }
      });
      root.addEventListener("click", (event) => this._click(event));
      this._render();
    }

    _defaultIcon(row) {
      return this._config.builtin[row.id]?.icon || (row.type === "area" ? "mdi:sofa-outline" : "mdi:devices");
    }

    _render(focus) {
      const {builtin, areas, max} = this._config;
      const rooms = (selected, blank) => `<option value="">${blank}</option>` + areas.map((name) =>
        `<option value="${escape(name)}" ${name === selected ? "selected" : ""}>${escape(name)}</option>`).join("");
      const tiles = this._rows.map((row, index) => {
        const base = builtin[row.id];
        const place = row.type === "area" || row.id === "kitchen"
          ? `<label>Room<select data-area data-index="${index}">${rooms(row.area, row.type === "area" ? "Choose a room" : "Kitchen")}</select></label>`
          : row.type === "entities" ? `<ul>${row.entities.map((id, member) => `<li class="row"><span>${escape(this._names.get(id) || id)}</span>
              <button type="button" data-action="remove-entity" data-index="${index}" data-member="${member}" aria-label="Remove ${escape(this._names.get(id) || id)}">Remove</button></li>`).join("")}</ul>
            <label>Add an entity<input list="devices" data-add-entity data-index="${index}" autocomplete="off" placeholder="Choose an entity"></label>` : "";
        return `<div class="tile">
          <div class="heading"><label>Tile name<input value="${escape(row.title)}" maxlength="24" data-title data-index="${index}" placeholder="${escape(base?.title || "")}"></label>
            <label>Icon<input value="${escape(row.icon)}" maxlength="64" data-icon data-index="${index}" placeholder="${escape(this._defaultIcon(row))}"></label>
            <ha-icon class="icon-preview" icon="${escape(/^mdi:[a-z0-9-]+$/.test(row.icon) ? row.icon : this._defaultIcon(row))}"></ha-icon>
            <button type="button" data-action="up" data-index="${index}" aria-label="Move tile ${index + 1} up" ${index === 0 ? "disabled" : ""}>↑</button>
            <button type="button" data-action="down" data-index="${index}" aria-label="Move tile ${index + 1} down" ${index === this._rows.length - 1 ? "disabled" : ""}>↓</button>
            <button type="button" data-action="remove" data-index="${index}" aria-label="Remove tile ${index + 1}">${base ? "Hide" : "Remove"}</button>
          </div>${place}</div>`;
      }).join("");
      const shown = new Set(this._rows.map((row) => row.id));
      const hidden = Object.entries(builtin).filter(([id]) => !shown.has(id));
      const full = this._rows.length >= max;
      this._body.innerHTML = `
        <p class="hint">Up to 9 tiles fit around the orb.</p>
        ${tiles}
        ${hidden.length ? `<h3>Hidden tiles</h3>${hidden.map(([id, {title}]) => `<div class="row"><span>${escape(title)}</span>
          <button type="button" data-action="show" data-id="${escape(id)}" aria-label="Show ${escape(title)}" ${full ? "disabled" : ""}>Show</button></div>`).join("")}` : ""}
        <div class="actions">
          <button type="button" data-action="add-area" ${full ? "disabled" : ""}>Add a room tile</button>
          <button type="button" data-action="add-entities" ${full ? "disabled" : ""}>Add a device tile</button>
          ${this._config.restoreAvailable ? '<button type="button" data-action="default">Use the default tiles</button>' : ""}
          <button type="button" data-action="cancel">Cancel</button>
          <button type="button" data-action="save">Save tiles</button>
        </div>`;
      if (focus) this._body.querySelector(focus)?.focus();
    }

    _newId() {
      const used = new Set(this._rows.map((row) => row.id));
      let n = 1;
      while (used.has(`tile_${n}`)) n++;
      return `tile_${n}`;
    }

    _click(event) {
      const button = event.target.closest("button[data-action]");
      if (!button || this._saving) return;
      const {action, index:row, member, id} = button.dataset;
      const index = Number(row);
      switch (action) {
        case "save": this._save(this._rows); break;
        case "default": this._save(null); break;
        case "cancel": this._config.cancel(); break;
        case "add-area":
        case "add-entities": {
          const type = action === "add-area" ? "area" : "entities";
          this._rows.push({id:this._newId(), type, title:"", icon:"", area:"", entities:[]});
          this._render(`[data-title][data-index="${this._rows.length - 1}"]`);
          break;
        }
        case "show":
          this._rows.push({id, type:"builtin", title:"", icon:"", area:"", entities:[]});
          this._render(`[data-title][data-index="${this._rows.length - 1}"]`);
          break;
        case "remove":
          this._rows.splice(index, 1);
          this._render('[data-action="add-area"]');
          break;
        case "remove-entity":
          this._rows[index].entities.splice(Number(member), 1);
          this._render(`[data-add-entity][data-index="${index}"]`);
          break;
        case "up":
        case "down": {
          const position = index + (action === "up" ? -1 : 1);
          const [moved] = this._rows.splice(index, 1);
          this._rows.splice(position, 0, moved);
          this._render(`[data-title][data-index="${position}"]`);
          break;
        }
      }
    }

    // What is saved for a built-in tile is only what differs from the way it comes.
    _payload(rows) {
      const {builtin} = this._config;
      return rows.map((row) => {
        const base = builtin[row.id];
        const tile = {id:row.id, type:row.type};
        const title = row.title.trim();
        if (title) tile.title = title;
        if (row.icon && row.icon !== base?.icon) tile.icon = row.icon;
        if (row.type === "area" || (base && row.area)) tile.area = row.area;
        if (row.type === "entities") tile.entities = row.entities;
        return tile;
      });
    }

    async _save(rows) {
      if (rows) {
        const unnamed = rows.findIndex((row) => !builtinOrNamed(row, this._config.builtin));
        if (unnamed >= 0) {
          this._status.textContent = "Give each tile a name.";
          this._body.querySelector(`[data-title][data-index="${unnamed}"]`)?.focus();
          return;
        }
        const empty = rows.findIndex((row) => (row.type === "area" && !row.area) || (row.type === "entities" && !row.entities.length));
        if (empty >= 0) {
          this._status.textContent = "Choose a room or at least one device for each new tile.";
          return;
        }
      }
      this._saving = true;
      this._body.disabled = true;
      this._status.textContent = "Saving tiles…";
      try {
        await this._config.save(rows ? this._payload(rows) : null);
        if (this.isConnected) this._config.saved();
      } catch (error) {
        this._status.textContent = error?.message || "Could not save these tiles.";
      } finally {
        this._saving = false;
        this._body.disabled = false;
      }
    }
  }

  const builtinOrNamed = (row, builtin) => Boolean(builtin[row.id]) || Boolean(row.title.trim());
  customElements.define("sentient-dashboard-tiles", SentientDashboardTiles);
})();
