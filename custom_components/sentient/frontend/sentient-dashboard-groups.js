/* On-demand group editor for the Lights and Devices drawers. */
(() => {
  if (customElements.get("sentient-dashboard-groups")) return;
  const escape = (value) => String(value).replace(/[&<>"']/g, (ch) => ({
    "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;",
  })[ch]);

  class SentientDashboardGroups extends HTMLElement {
    set config(config) {
      this._config = config;
      this._groups = config.groups.map(({title, entities}) => ({title, entities:[...entities]}));
      this._names = new Map(config.candidates.map(({id, name}) => [id, name]));
    }

    connectedCallback() {
      if (this.shadowRoot) return;
      const root = this.attachShadow({mode:"open"});
      root.innerHTML = `<style>
        :host{color:#dffaff;font:inherit}
        button,select,input{font:inherit;color:inherit;background:#0d202b;border:1px solid #306172;border-radius:8px;padding:8px}
        button,select{cursor:pointer}
        button:disabled,select:disabled{opacity:.5;cursor:default}
        :is(button,select,input):focus-visible{outline:2px solid var(--cyan,#00fff7);outline-offset:2px}
        fieldset{min-width:0;margin:0;padding:0;border:0}
        .group{border:1px solid #264552;border-radius:12px;margin-bottom:12px;padding:12px}
        .row,.actions,.group-heading{display:flex;align-items:center;gap:6px}
        .group-heading label{flex:1;min-width:0}
        label{display:block}
        input,select{display:block;box-sizing:border-box;width:100%;margin-top:4px}
        .group-heading button,.row button{padding:6px 8px}
        .group-heading button{margin-top:16px}
        ul{padding:0;list-style:none;margin:8px 0}
        .row{justify-content:space-between;margin-top:5px}
        .row span{overflow-wrap:anywhere}
        .actions{flex-wrap:wrap;margin-top:12px}
        [data-action=save]{border-color:var(--cyan,#00fff7);color:var(--cyan,#00fff7)}
        [role=status]{color:#ffbe55;margin-bottom:0}
      </style>
      <fieldset></fieldset><p role="status"></p>`;
      this._body = root.querySelector("fieldset");
      this._status = root.querySelector("[role=status]");
      root.addEventListener("input", (event) => {
        if (event.target.matches("[data-title]")) {
          this._groups[Number(event.target.dataset.title)].title = event.target.value;
          this._status.textContent = "";
        }
      });
      root.addEventListener("change", (event) => {
        const select = event.target.closest("[data-add-entity]");
        if (!select || !this._names.has(select.value) || this._groups.some((group) => group.entities.includes(select.value))) return;
        const index = Number(select.dataset.addEntity);
        this._groups[index].entities.push(select.value);
        this._render(`[data-add-entity="${index}"]`);
      });
      root.addEventListener("click", (event) => this._click(event));
      this._render(this._groups.length ? "[data-title]" : '[data-action="add"]');
    }

    _render(focus) {
      const used = new Set(this._groups.flatMap((group) => group.entities));
      const options = this._config.candidates.filter(({id}) => !used.has(id))
        .map(({id, name}) => `<option value="${escape(id)}">${escape(name)} · ${escape(id)}</option>`).join("");
      const groups = this._groups.map((group, index) => `<div class="group">
        <div class="group-heading"><label>Group name
          <input value="${escape(group.title)}" maxlength="80" data-title="${index}">
        </label>
          <button type="button" data-action="up" data-index="${index}" aria-label="Move group ${index+1} up" ${index === 0 ? "disabled" : ""}>↑</button>
          <button type="button" data-action="down" data-index="${index}" aria-label="Move group ${index+1} down" ${index === this._groups.length-1 ? "disabled" : ""}>↓</button>
          <button type="button" data-action="remove-group" data-index="${index}" aria-label="Remove group ${index+1}">Remove group</button>
        </div>
        <ul>${group.entities.map((id, member) => {
          const name = this._names.get(id) || id;
          return `<li class="row"><span>${escape(name)}</span><button type="button" data-action="remove-entity" data-index="${index}" data-member="${member}" aria-label="Remove ${escape(name)}">Remove</button></li>`;
        }).join("")}</ul>
        <label>Add an entity<select data-add-entity="${index}" ${options ? "" : "disabled"}>
          <option value="">${options ? "Choose an entity" : "All available entities are grouped"}</option>${options}
        </select></label>
      </div>`).join("");
      this._body.innerHTML = `
        ${this._automatic ? "<p>Home Assistant areas will supply the groups when you save.</p>" : groups}
        <div class="actions">
          ${this._automatic ? '<button type="button" data-action="manual">Customise groups</button>'
            : '<button type="button" data-action="add">Add group</button>'}
          ${!this._automatic && this._config.restoreAvailable ? '<button type="button" data-action="automatic">Use automatic grouping</button>' : ""}
          <button type="button" data-action="cancel">Cancel</button>
          <button type="button" data-action="save">Save groups</button>
        </div>`;
      if (focus) this._body.querySelector(focus)?.focus();
    }

    _click(event) {
      const button = event.target.closest("button[data-action]");
      if (!button || this._saving) return;
      const {action, index:row, member} = button.dataset;
      const index = Number(row);
      switch (action) {
        case "save": this._save(); break;
        case "cancel": this._config.cancel(); break;
        case "automatic":
        case "manual":
          this._automatic = action === "automatic";
          this._render(this._automatic ? '[data-action="save"]' : '[data-action="add"]');
          break;
        case "add":
          this._groups.push({title:"",entities:[]});
          this._render(`[data-title="${this._groups.length-1}"]`);
          break;
        case "remove-group":
          this._groups.splice(index, 1);
          this._render('[data-action="add"]');
          break;
        case "remove-entity":
          this._groups[index].entities.splice(Number(member), 1);
          this._render(`[data-add-entity="${index}"]`);
          break;
        case "up":
        case "down": {
          const position = index + (action === "up" ? -1 : 1);
          const [group] = this._groups.splice(index, 1);
          this._groups.splice(position, 0, group);
          this._render(`[data-title="${position}"]`);
          break;
        }
      }
    }

    async _save() {
      const groups = this._automatic ? null : this._groups.map(({title,entities}) => ({title:title.trim(),entities}));
      const unnamed = groups?.findIndex(({title}) => !title) ?? -1;
      if (unnamed >= 0) {
        this._status.textContent = "Give each group a name.";
        this._body.querySelector(`[data-title="${unnamed}"]`).focus();
        return;
      }
      this._saving = true;
      this._body.disabled = true;
      this._status.textContent = "Saving groups…";
      try {
        await this._config.save(groups);
        if (this.isConnected) this._config.saved();
      } catch (error) {
        this._status.textContent = error?.message || "Could not save these groups.";
      } finally {
        this._saving = false;
        this._body.disabled = false;
      }
    }
  }

  customElements.define("sentient-dashboard-groups", SentientDashboardGroups);
})();
