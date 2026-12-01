// HA Print Hub dashboard card: print a file and start a scan.
// Plain JavaScript, no build step. The pure helpers are exported so they can be tested with Node.

export const MAX_FILE_BYTES = 25 * 1024 * 1024;
const ACCEPTED = { pdf: "application/pdf", jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png" };

// To add a language, copy the "en" block, translate the values and add it here.
export const STRINGS = {
  en: {
    print: "Print",
    scan: "Scan",
    file: "File (PDF, JPEG or PNG)",
    copies: "Copies",
    colour: "Colour",
    colour_default: "Printer default",
    colour_color: "Colour",
    colour_monochrome: "Black and white",
    sides: "Sides",
    sides_default: "Printer default",
    sides_one: "One-sided",
    sides_long: "Two-sided, long edge",
    sides_short: "Two-sided, short edge",
    button_print: "Print",
    printing: "Printing…",
    printed: "Sent to {printer}. Jobs: {jobs}.",
    scan_to: "Send the scan to",
    no_destinations: "No scan destinations are set for this card. Add them in the integration's options and list their names in the card settings.",
    scan_colour: "Scan colour",
    scan_color: "Colour",
    scan_grayscale: "Grayscale",
    scan_blackwhite: "Black and white",
    resolution: "Resolution (dpi)",
    format: "File type",
    paper: "Paper size",
    button_scan: "Scan",
    scanning: "Scanning… this can take a minute.",
    scanned: "Scanned {pages} page(s).",
    scan_choose: "Choose at least one destination.",
    err_no_file: "Choose a file first.",
    err_type: "Only PDF, JPEG and PNG files can be printed.",
    err_empty: "The file is empty.",
    err_big: "The file is too large (the limit is 25 MB).",
    err_generic: "Something went wrong.",
  },
  tr: {
    print: "Yazdır",
    scan: "Tara",
    file: "Dosya (PDF, JPEG veya PNG)",
    copies: "Kopya",
    colour: "Renk",
    colour_default: "Yazıcının varsayılanı",
    colour_color: "Renkli",
    colour_monochrome: "Siyah-beyaz",
    sides: "Yüzler",
    sides_default: "Yazıcının varsayılanı",
    sides_one: "Tek taraflı",
    sides_long: "Çift taraflı, uzun kenar",
    sides_short: "Çift taraflı, kısa kenar",
    button_print: "Yazdır",
    printing: "Yazdırılıyor…",
    printed: "{printer} yazıcısına gönderildi. İşler: {jobs}.",
    scan_to: "Taramayı şuraya gönder",
    no_destinations: "Bu kart için tarama hedefi ayarlanmamış. Hedefleri entegrasyonun seçeneklerinden ekleyin ve adlarını kart ayarlarında listeleyin.",
    scan_colour: "Tarama rengi",
    scan_color: "Renkli",
    scan_grayscale: "Gri tonlamalı",
    scan_blackwhite: "Siyah-beyaz",
    resolution: "Çözünürlük (dpi)",
    format: "Dosya türü",
    paper: "Kağıt boyutu",
    button_scan: "Tara",
    scanning: "Taranıyor… bu bir dakika sürebilir.",
    scanned: "{pages} sayfa tarandı.",
    scan_choose: "En az bir hedef seçin.",
    err_no_file: "Önce bir dosya seçin.",
    err_type: "Yalnızca PDF, JPEG ve PNG dosyaları yazdırılabilir.",
    err_empty: "Dosya boş.",
    err_big: "Dosya çok büyük (sınır 25 MB).",
    err_generic: "Bir şeyler ters gitti.",
  },
};

/** Text for a key in the user's language (falls back to English, then to the key). */
export function translate(lang, key, vars = {}) {
  const code = String(lang || "en").toLowerCase().split("-")[0];
  const text = (STRINGS[code] && STRINGS[code][key]) || STRINGS.en[key] || key;
  return text.replace(/\{(\w+)\}/g, (_, name) => (vars[name] !== undefined ? String(vars[name]) : `{${name}}`));
}

/** Returns an error key for a file that cannot be printed, or null when it is fine. */
export function checkFile(file) {
  if (!file) return "err_no_file";
  const ext = String(file.name || "").split(".").pop().toLowerCase();
  if (!(ext in ACCEPTED)) return "err_type";
  if (!file.size) return "err_empty";
  if (file.size > MAX_FILE_BYTES) return "err_big";
  return null;
}

/** The print endpoint URL with only the options that were set. */
export function printUrl(options = {}) {
  const params = new URLSearchParams();
  for (const key of ["copies", "color_mode", "sides", "orientation", "job_name", "device_id"]) {
    const value = options[key];
    if (value !== undefined && value !== null && String(value) !== "") params.set(key, String(value));
  }
  const query = params.toString();
  return "/api/print_hub/print" + (query ? "?" + query : "");
}

/** Data for the print_hub.scan service. */
export function scanData(options = {}) {
  const data = {
    destinations: [...(options.destinations || [])],
    color: options.color || "color",
    resolution: Number(options.resolution) || 300,
    document_format: options.document_format || "pdf",
    paper: options.paper || "a4",
  };
  if (options.device_id) data.device_id = options.device_id;
  return data;
}

/** One line per destination from the scan service's answer. */
export function describeScan(response, lang) {
  const lines = [translate(lang, "scanned", { pages: (response && response.pages) || 0 })];
  for (const r of (response && response.results) || []) {
    lines.push(`${r.ok ? "✔" : "✖"} ${r.destination}: ${r.detail}`);
  }
  return lines;
}

/** A message for an error thrown by a fetch or a service call. */
export function errorText(error, lang) {
  const text = error && (error.message || (typeof error === "string" ? error : ""));
  return text ? String(text) : translate(lang, "err_generic");
}

if (typeof customElements !== "undefined" && !customElements.get("print-hub-card")) {
  class PrintHubCard extends HTMLElement {
    constructor() {
      super();
      this._config = {};
      this._hass = null;
      this._built = false;
      this.attachShadow({ mode: "open" });
    }

    setConfig(config) {
      this._config = {
        title: "Print Hub",
        show_print: true,
        show_scan: true,
        destinations: [],
        device_id: "",
        ...config,
      };
      this._built = false;
      this._build();
    }

    set hass(hass) {
      const changed = !this._hass || this._hass.language !== hass.language;
      this._hass = hass;
      if (changed) {
        this._built = false;
        this._build();
      }
    }

    getCardSize() {
      return (this._config.show_print ? 4 : 0) + (this._config.show_scan ? 4 : 0) || 1;
    }

    static getStubConfig() {
      return { title: "Print Hub", destinations: [] };
    }

    _t(key, vars) {
      return translate(this._hass && this._hass.language, key, vars);
    }

    _el(tag, props = {}, children = []) {
      const node = document.createElement(tag);
      for (const [key, value] of Object.entries(props)) {
        if (key === "text") node.textContent = value; // never innerHTML: texts can come from the server
        else if (key === "class") node.className = value;
        else node.setAttribute(key, value);
      }
      for (const child of children) node.append(child);
      return node;
    }

    _field(label, control) {
      return this._el("label", { class: "field" }, [this._el("span", { text: label }), control]);
    }

    _select(name, options, selected) {
      const select = this._el("select", { name });
      for (const [value, text] of options) {
        const option = this._el("option", { value, text });
        if (value === selected) option.selected = true;
        select.append(option);
      }
      return select;
    }

    _build() {
      if (!this._config || !this._hass) return;
      this._built = true;
      const root = this.shadowRoot;
      root.replaceChildren();
      root.append(
        this._el("style", {
          text: `
            ha-card { padding: 16px; }
            h2 { margin: 0 0 12px; font-size: 1.2em; font-weight: 500; }
            h3 { margin: 16px 0 8px; font-size: 1em; font-weight: 500; }
            .field { display: flex; flex-direction: column; gap: 4px; margin-bottom: 10px; }
            .row { display: flex; gap: 12px; flex-wrap: wrap; }
            .row .field { flex: 1 1 120px; }
            select, input { padding: 8px; border-radius: 4px; border: 1px solid var(--divider-color, #888); background: var(--card-background-color, #fff); color: var(--primary-text-color, #000); }
            button { padding: 10px 16px; border: 0; border-radius: 4px; cursor: pointer; background: var(--primary-color, #03a9f4); color: var(--text-primary-color, #fff); }
            button[disabled] { opacity: 0.6; cursor: default; }
            .status { margin-top: 8px; white-space: pre-line; min-height: 1.2em; }
            .error { color: var(--error-color, #db4437); }
            .check { display: flex; gap: 8px; align-items: center; margin: 4px 0; }`,
        })
      );
      const card = this._el("ha-card");
      card.append(this._el("h2", { text: this._config.title }));
      if (this._config.show_print) card.append(this._printSection());
      if (this._config.show_scan) card.append(this._scanSection());
      root.append(card);
    }

    _printSection() {
      const file = this._el("input", { type: "file", accept: ".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" });
      const copies = this._el("input", { type: "number", min: "1", max: "99", value: "1" });
      const colour = this._select("color_mode", [["", this._t("colour_default")], ["color", this._t("colour_color")], ["monochrome", this._t("colour_monochrome")]], "");
      const sides = this._select("sides", [["", this._t("sides_default")], ["one-sided", this._t("sides_one")], ["two-sided-long-edge", this._t("sides_long")], ["two-sided-short-edge", this._t("sides_short")]], "");
      const status = this._el("div", { class: "status", role: "status" });
      const button = this._el("button", { type: "button", text: this._t("button_print") });

      button.addEventListener("click", async () => {
        const problem = checkFile(file.files && file.files[0]);
        if (problem) return this._show(status, this._t(problem), true);
        button.disabled = true;
        this._show(status, this._t("printing"));
        try {
          const response = await this._hass.fetchWithAuth(
            printUrl({ copies: copies.value, color_mode: colour.value, sides: sides.value, job_name: file.files[0].name, device_id: this._config.device_id }),
            { method: "POST", body: file.files[0], headers: { "Content-Type": "application/octet-stream" } }
          );
          let body = {};
          try {
            body = await response.json();
          } catch (_) {
            /* the body is not JSON */
          }
          if (!response.ok) throw new Error(body.message || `HTTP ${response.status}`);
          const jobs = (body.jobs || []).map((j) => j.id).join(", ") || "-";
          this._show(status, this._t("printed", { printer: body.printer || "", jobs }));
        } catch (error) {
          this._show(status, errorText(error, this._hass.language), true);
        } finally {
          button.disabled = false;
        }
      });

      return this._el("div", {}, [
        this._el("h3", { text: this._t("print") }),
        this._field(this._t("file"), file),
        this._el("div", { class: "row" }, [this._field(this._t("copies"), copies), this._field(this._t("colour"), colour), this._field(this._t("sides"), sides)]),
        button,
        status,
      ]);
    }

    _scanSection() {
      const names = this._config.destinations || [];
      const section = this._el("div", {}, [this._el("h3", { text: this._t("scan") })]);
      if (!names.length) {
        section.append(this._el("div", { class: "status", text: this._t("no_destinations") }));
        return section;
      }
      const boxes = names.map((name) => {
        const input = this._el("input", { type: "checkbox", value: name });
        input.checked = names.length === 1;
        return [input, this._el("label", { class: "check" }, [input, this._el("span", { text: name })])];
      });
      const colour = this._select("scan_colour", [["color", this._t("scan_color")], ["grayscale", this._t("scan_grayscale")], ["blackwhite", this._t("scan_blackwhite")]], "color");
      const resolution = this._select("resolution", [["150", "150"], ["300", "300"], ["600", "600"]], "300");
      const format = this._select("document_format", [["pdf", "PDF"], ["jpeg", "JPEG"]], "pdf");
      const paper = this._select("paper", [["a4", "A4"], ["a5", "A5"], ["letter", "Letter"]], "a4");
      const status = this._el("div", { class: "status", role: "status" });
      const button = this._el("button", { type: "button", text: this._t("button_scan") });

      button.addEventListener("click", async () => {
        const chosen = boxes.filter(([input]) => input.checked).map(([input]) => input.value);
        if (!chosen.length) return this._show(status, this._t("scan_choose"), true);
        button.disabled = true;
        this._show(status, this._t("scanning"));
        try {
          const result = await this._hass.callWS({
            type: "call_service",
            domain: "print_hub",
            service: "scan",
            service_data: scanData({ destinations: chosen, color: colour.value, resolution: resolution.value, document_format: format.value, paper: paper.value, device_id: this._config.device_id }),
            return_response: true,
          });
          this._show(status, describeScan(result && result.response, this._hass.language).join("\n"));
        } catch (error) {
          this._show(status, errorText(error, this._hass.language), true);
        } finally {
          button.disabled = false;
        }
      });

      section.append(
        this._el("div", { class: "field" }, [this._el("span", { text: this._t("scan_to") }), ...boxes.map(([, label]) => label)]),
        this._el("div", { class: "row" }, [this._field(this._t("scan_colour"), colour), this._field(this._t("resolution"), resolution), this._field(this._t("format"), format), this._field(this._t("paper"), paper)]),
        button,
        status
      );
      return section;
    }

    _show(node, text, isError = false) {
      node.textContent = text;
      node.classList.toggle("error", isError);
    }
  }

  customElements.define("print-hub-card", PrintHubCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "print-hub-card",
    name: "Print Hub",
    description: "Print a file and start a scan on your network printer.",
  });
}
