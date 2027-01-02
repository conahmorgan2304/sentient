/* Search the options of an editor select. The select still owns the value and its change handler. */
const PAGE_SIZE = 60;
const searchable = (text) => text.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase();

export function entityPicker(editor, areaOf) {
  const dialog = document.createElement("dialog");
  dialog.className = "entity-picker";
  dialog.setAttribute("aria-labelledby", "entity-picker-title");
  dialog.innerHTML = `<div class="entity-picker-body">
    <h2 id="entity-picker-title"></h2>
    <label><span>Search entities</span><input type="search" autocomplete="off" aria-controls="entity-picker-results" autofocus></label>
    <p role="status"><span>Items found</span> <b data-no-i18n></b></p>
    <p data-empty role="status" hidden>No matching entities</p>
    <div id="entity-picker-results" class="finder-results"></div>
    <div class="row"><button type="button" data-more>More entities</button><button type="button" data-cancel>Cancel</button></div>
  </div>`;
  editor.append(dialog);
  const title = dialog.querySelector("h2"), input = dialog.querySelector("input"),
    count = dialog.querySelector("[role=status]"), empty = dialog.querySelector("[data-empty]"),
    results = dialog.querySelector("#entity-picker-results"), more = dialog.querySelector("[data-more]");
  let source = null, rows = [], matches = [], limit = PAGE_SIZE;

  function close() {
    if (!dialog.open) return;
    source = null;
    dialog.close();
  }

  function render() {
    const words = searchable(input.value).trim().split(/\s+/).filter(Boolean);
    matches = rows.filter((row) => words.every((word) => row.search.includes(word)));
    count.hidden = matches.length === 0;
    count.lastElementChild.textContent = matches.length;
    empty.hidden = matches.length !== 0;
    more.hidden = matches.length <= limit;
    results.replaceChildren(...matches.slice(0, limit).map((row, index) => {
      const button = document.createElement("button"), name = document.createElement("span");
      button.type = "button";
      button.dataset.choice = index;
      if (row.selected) button.setAttribute("aria-current", "true");
      name.textContent = row.name;
      name.setAttribute("data-no-i18n", ""); // the options are already translated, or are the household's own names
      button.append(name);
      if (row.id) {
        const detail = document.createElement("small");
        detail.textContent = row.area ? `${row.id} · ${row.area}` : row.id;
        detail.setAttribute("data-no-i18n", "");
        button.append(detail);
      }
      return button;
    }));
  }

  function open(trigger) {
    const select = trigger.previousElementSibling;
    if (dialog.open || !select || select.disabled) return;
    source = select;
    title.textContent = select.labels[0].textContent;
    title.setAttribute("data-no-i18n", "");
    rows = Array.from(select.options).filter((option) => !option.disabled).map((option) => {
      const name = option.dataset.entityName || option.label;
      const id = option.dataset.entityName === undefined ? "" : option.value, area = id ? areaOf(id) : "";
      return {name, id, area, value:option.value, selected:option.selected, search:searchable(`${name} ${id} ${area}`)};
    });
    input.value = "";
    limit = PAGE_SIZE;
    render();
    results.scrollTop = 0;
    dialog.showModal();
  }

  dialog.addEventListener("input", (event) => {
    event.stopPropagation();
    limit = PAGE_SIZE;
    render();
    results.scrollTop = 0;
  });
  dialog.addEventListener("change", (event) => event.stopPropagation());
  dialog.addEventListener("cancel", (event) => { event.preventDefault(); close(); });
  dialog.addEventListener("click", (event) => {
    event.stopPropagation();
    const button = event.target.closest("button");
    if (button?.matches("[data-cancel]")) return close();
    if (button === more) {
      const next = limit;
      limit += PAGE_SIZE;
      render();
      results.children[next]?.focus();
      return;
    }
    const row = matches[button?.dataset.choice];
    if (!row || !source?.isConnected) return;
    const select = source, changed = select.value !== row.value, field = select.dataset.s;
    close();
    if (changed) {
      select.value = row.value;
      select.dispatchEvent(new Event("change", {bubbles:true}));
    }
    const focus = editor.querySelector(`[data-entity-search="${field}"]`) || editor.querySelector("#e-panel");
    focus?.focus({preventScroll:true});
  });
  dialog.addEventListener("keydown", (event) => {
    event.stopPropagation();
    if (event.isComposing) return;
    const {key, target} = event;
    if (key === "Escape") { event.preventDefault(); close(); return; }
    if (target === input && ["ArrowDown", "Enter"].includes(key)) {
      event.preventDefault();
      results.firstElementChild?.focus();
    } else if (results.contains(target) && ["ArrowUp", "ArrowDown", "Home", "End"].includes(key)) {
      event.preventDefault();
      const next = {ArrowUp:target.previousElementSibling || input, ArrowDown:target.nextElementSibling || (!more.hidden && more),
        Home:results.firstElementChild, End:results.lastElementChild}[key];
      if (next) next.focus();
    }
  });
  return {open, close};
}
