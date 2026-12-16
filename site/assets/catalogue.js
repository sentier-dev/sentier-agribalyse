(() => {
  const controls = document.querySelector("#catalogue-controls");
  const release = document.querySelector("#catalogue-release");
  const kind = document.querySelector("#catalogue-kind");
  const search = document.querySelector("#catalogue-search");
  const status = document.querySelector("#catalogue-status");
  const results = document.querySelector("#catalogue-results");
  const more = document.querySelector("#catalogue-more");
  const here = document.currentScript.src;
  // Each release names its files, the newest first. The names of the flows and parameters come
  // from ADEME's export of each release in the repository. The foods of 3.2 are in its
  // catalogue; those of 4.0 are in its reference, which 4.0 then cannot do without.
  const releases = {
    "4.0": { catalogue: new URL("agribalyse-catalogue-4.0.json", here), reference: new URL("ademe-reference-4.0.json", here), foodsInReference: true, inventory: true },
    "3.2": { catalogue: new URL("agribalyse-catalogue.json", here), reference: new URL("ademe-reference.json", here), inventory: true }
  };
  const settings = {
    foods: { example: "e.g. lentil, yaourt or 26232", singular: "food", plural: "foods" },
    flows: { example: "e.g. methane or river", singular: "flow entry", plural: "flow entries" },
    parameters: { example: "e.g. packaging or yield", singular: "parameter entry", plural: "parameter entries" }
  };
  const inventoryKinds = ["flows", "parameters"];
  const indicator = document.querySelector("#catalogue-indicator");
  const table = document.querySelector("#reference-table");
  const tableBody = table.querySelector("tbody");
  settings.results = settings.foods;
  const loaded = {};
  const pageSize = 20;
  let catalogue, reference, matches, shown;

  function fold(text) {
    return text.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/œ/g, "oe");
  }

  async function json(url) {
    const response = await fetch(url);
    if (!response.ok) throw new Error("Catalogue unavailable");
    return response.json();
  }

  // the files of a release, fetched once
  function data(id) {
    if (!loaded[id]) {
      const files = releases[id];
      const reference = files.foodsInReference ? json(files.reference) : json(files.reference).catch(() => null);
      loaded[id] = Promise.all([json(files.catalogue), reference]).then(([found, ref]) => [
        { foods: files.foodsInReference ? ref.foods : found.foods, flows: found.flows || [], parameters: found.parameters || [] },
        ref
      ]);
    }
    return loaded[id];
  }

  function item(row) {
    const li = document.createElement("li");
    const title = document.createElement(kind.value === "foods" ? "a" : "strong");
    const detail = document.createElement("small");
    if (kind.value === "foods") {
      const [french, english, agb, ciqual, group] = row;
      title.textContent = english;
      title.href = "https://agribalyse.ademe.fr/app/aliments/" + encodeURIComponent(agb);
      const translation = document.createElement("div");
      translation.lang = "fr";
      translation.textContent = french;
      detail.textContent = "AGRIBALYSE " + agb + " · CIQUAL " + ciqual + " · " + group;
      li.append(title, translation, detail);
    } else {
      title.textContent = row[0];
      detail.textContent = kind.value === "flows"
        ? row.slice(1).filter(Boolean).join(" · ")
        : row[1] + " parameter";
      li.append(title, detail);
    }
    return li;
  }

  function scoreRow(row) {
    const [french, english, code] = row;
    const tr = document.createElement("tr");
    const header = document.createElement("th");
    header.scope = "row";
    const link = document.createElement("a");
    link.href = "https://agribalyse.ademe.fr/app/aliments/" + encodeURIComponent(code);
    link.textContent = english;
    const detail = document.createElement("small");
    detail.lang = "fr";
    detail.textContent = french + " · " + code;
    header.append(link, detail);
    const cell = tr.insertCell();
    const value = reference.scores[code][indicator.selectedIndex];
    cell.textContent = value == null ? "Unavailable" : String(value);
    tr.prepend(header);
    return tr;
  }

  function appendPage() {
    const next = matches.slice(shown, shown + pageSize);
    if (kind.value === "results") tableBody.append(...next.map(scoreRow));
    else results.append(...next.map(item));
    shown += next.length;
    more.hidden = shown >= matches.length;
    const { singular, plural } = settings[kind.value];
    status.textContent = matches.length
      ? "Showing " + shown.toLocaleString("en") + " of " + matches.length.toLocaleString("en") + " " + (matches.length === 1 ? singular : plural) + " of AGRIBALYSE " + release.value + "."
      : "No matches. Try a shorter name or another code.";
  }

  // A release without an inventory has no flows or parameters: they are shown as such and cannot be chosen.
  function markInventoryKinds() {
    const has = releases[release.value].inventory;
    for (const option of kind.options) {
      if (!inventoryKinds.includes(option.value)) continue;
      option.disabled = !has;
      option.textContent = option.dataset.label + (has ? "" : " (not in this release)");
    }
  }

  function selectResults() {
    search.placeholder = settings[kind.value].example;
    const tokens = fold(search.value).trim().split(/\s+/).filter(Boolean);
    const scores = kind.value === "results";
    const missingScores = scores && !reference;
    table.hidden = !scores || missingScores;
    results.hidden = scores;
    document.querySelector("#reference-source").hidden = !scores;
    for (const note of document.querySelectorAll("#reference-source [data-release]")) {
      note.hidden = note.dataset.release !== release.value;
    }
    document.querySelector("#indicator-field").hidden = !scores || missingScores;
    if (missingScores) {
      more.hidden = true;
      status.textContent = "The impact results could not be loaded. Reload this page or open ADEME’s published table.";
      return;
    }
    if (scores) {
      const option = indicator.selectedOptions[0];
      table.caption.textContent = option.label + ", AGRIBALYSE " + release.value + " (" + reference.indicators[indicator.selectedIndex].unit + " per kg of food)";
    }
    matches = catalogue[scores ? "foods" : kind.value].filter(row => {
      const text = fold(row.join(" "));
      return tokens.every(token => text.includes(token));
    });
    tableBody.replaceChildren();
    results.replaceChildren();
    shown = 0;
    appendPage();
  }

  // a release without inventory has no flows or parameters to show: back to its foods
  function fitKind() {
    if (inventoryKinds.includes(kind.value) && !releases[release.value].inventory) {
      kind.value = "foods";
      search.value = "";
    }
  }

  async function show() {
    fitKind();
    markInventoryKinds();
    [catalogue, reference] = await data(release.value);
    const chosen = indicator.value;
    indicator.replaceChildren(...(reference?.indicators || []).map(field => new Option(field.name, field.id)));
    if (reference?.indicators.some(field => field.id === chosen)) indicator.value = chosen;
    selectResults();
  }

  function update() {
    fitKind();
    const url = new URL(location.href);
    url.searchParams.set("release", release.value);
    url.searchParams.set("kind", kind.value);
    if (kind.value === "results") url.searchParams.set("indicator", indicator.value);
    else url.searchParams.delete("indicator");
    if (search.value) url.searchParams.set("q", search.value);
    else url.searchParams.delete("q");
    history.replaceState(null, "", url);
    show().catch(() => {
      status.textContent = "AGRIBALYSE " + release.value + " could not be loaded. Reload this page or choose another release.";
    });
  }

  async function load() {
    status.textContent = "Loading catalogue…";
    try {
      for (const option of kind.options) option.dataset.label = option.textContent;
      const query = new URLSearchParams(location.search);
      const initial = query.get("kind") || (location.hash === "#reference-results" ? "results" : "foods");
      kind.value = Object.hasOwn(settings, initial) ? initial : "foods";
      // the release the address names, else the newest that has what was asked for
      const asked = query.get("release");
      const fits = Object.keys(releases).filter(id => !inventoryKinds.includes(kind.value) || releases[id].inventory);
      release.value = Object.hasOwn(releases, asked) ? asked : fits[0] || "4.0";
      if (inventoryKinds.includes(kind.value) && !releases[release.value].inventory) kind.value = "foods";
      search.value = query.get("q") || "";
      indicator.add(new Option("", query.get("indicator") || ""));
      indicator.value = query.get("indicator") || "";
      await show();
      controls.hidden = false;
      document.querySelector("#catalogue-fallback").hidden = true;
      let previous = kind.value;
      kind.addEventListener("change", () => {
        if (settings[previous] !== settings[kind.value]) search.value = "";
        previous = kind.value;
        update();
      });
      release.addEventListener("change", update);
      indicator.addEventListener("change", update);
      search.addEventListener("input", update);
      controls.addEventListener("submit", event => { event.preventDefault(); update(); });
      more.addEventListener("click", () => {
        const container = kind.value === "results" ? tableBody : results;
        const firstNew = container.children.length;
        appendPage();
        const row = container.children[firstNew];
        if (row) { row.tabIndex = -1; row.focus(); }
      });
    } catch {
      status.textContent = "The catalogue could not be loaded. Reload this page or open ADEME’s food table below.";
    }
  }

  load();
})();
