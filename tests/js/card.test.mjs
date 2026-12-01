// Tests for the pure helpers of the dashboard card. Run: node --test tests/js
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";
import path from "node:path";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const cardPath = path.join(root, "custom_components", "print_hub", "frontend", "print-hub-card.js");
const card = await import(pathToFileURL(cardPath).href);

test("the module loads without a browser", () => {
  assert.equal(typeof card.translate, "function");
  assert.equal(typeof globalThis.customElements, "undefined");
});

test("every language has exactly the English keys and no empty text", () => {
  const english = Object.keys(card.STRINGS.en).sort();
  for (const [lang, strings] of Object.entries(card.STRINGS)) {
    assert.deepEqual(Object.keys(strings).sort(), english, `keys differ in '${lang}'`);
    for (const [key, text] of Object.entries(strings)) {
      assert.ok(typeof text === "string" && text.trim(), `empty text '${lang}.${key}'`);
      const placeholders = (s) => (s.match(/\{\w+\}/g) || []).sort().join();
      assert.equal(placeholders(text), placeholders(card.STRINGS.en[key]), `placeholders differ in '${lang}.${key}'`);
    }
  }
});

test("translate: language, region, fallback and placeholders", () => {
  assert.equal(card.translate("tr", "print"), "Yazdır");
  assert.equal(card.translate("tr-TR", "print"), "Yazdır");
  assert.equal(card.translate("de", "print"), "Print"); // unknown language falls back to English
  assert.equal(card.translate(undefined, "print"), "Print");
  assert.equal(card.translate("en", "no_such_key"), "no_such_key");
  assert.equal(card.translate("en", "printed", { printer: "P1", jobs: "7" }), "Sent to P1. Jobs: 7.");
  assert.equal(card.translate("en", "printed", {}), "Sent to {printer}. Jobs: {jobs}.");
});

test("checkFile", () => {
  assert.equal(card.checkFile(null), "err_no_file");
  assert.equal(card.checkFile({ name: "a.pdf", size: 10 }), null);
  assert.equal(card.checkFile({ name: "photo.JPG", size: 10 }), null);
  assert.equal(card.checkFile({ name: "x.png", size: 10 }), null);
  assert.equal(card.checkFile({ name: "doc.docx", size: 10 }), "err_type");
  assert.equal(card.checkFile({ name: "noextension", size: 10 }), "err_type");
  assert.equal(card.checkFile({ name: "a.pdf", size: 0 }), "err_empty");
  assert.equal(card.checkFile({ name: "a.pdf", size: card.MAX_FILE_BYTES + 1 }), "err_big");
  assert.equal(card.checkFile({ name: "a.pdf", size: card.MAX_FILE_BYTES }), null);
});

test("printUrl keeps only the options that were set and escapes them", () => {
  assert.equal(card.printUrl({}), "/api/print_hub/print");
  assert.equal(card.printUrl({ copies: 2, color_mode: "monochrome", sides: "", device_id: undefined }), "/api/print_hub/print?copies=2&color_mode=monochrome");
  const url = card.printUrl({ job_name: "a b&c=d?é" });
  assert.ok(!url.includes(" ") && !url.includes("&c="), url);
  assert.equal(new URL("http://x" + url).searchParams.get("job_name"), "a b&c=d?é");
});

test("scanData", () => {
  assert.deepEqual(card.scanData({ destinations: ["A", "B"] }), { destinations: ["A", "B"], color: "color", resolution: 300, document_format: "pdf", paper: "a4" });
  const full = card.scanData({ destinations: ["A"], color: "grayscale", resolution: "600", document_format: "jpeg", paper: "a5", device_id: "dev1" });
  assert.deepEqual(full, { destinations: ["A"], color: "grayscale", resolution: 600, document_format: "jpeg", paper: "a5", device_id: "dev1" });
  const original = ["A"];
  card.scanData({ destinations: original }).destinations.push("B");
  assert.deepEqual(original, ["A"]); // the input is not shared
});

test("describeScan and errorText", () => {
  const lines = card.describeScan({ pages: 1, results: [{ destination: "Mail", ok: true, detail: "sent" }, { destination: "NAS", ok: false, detail: "refused" }] }, "en");
  assert.deepEqual(lines, ["Scanned 1 page(s).", "✔ Mail: sent", "✖ NAS: refused"]);
  assert.deepEqual(card.describeScan(null, "en"), ["Scanned 0 page(s)."]);
  assert.equal(card.errorText(new Error("boom"), "en"), "boom");
  assert.equal(card.errorText("plain", "en"), "plain");
  assert.equal(card.errorText({}, "en"), "Something went wrong.");
  assert.equal(card.errorText(null, "tr"), "Bir şeyler ters gitti.");
});

test("the card never writes server text as HTML", () => {
  const source = readFileSync(cardPath, "utf8");
  assert.ok(!/\.innerHTML\s*=/.test(source), "innerHTML assignment found");
  assert.ok(!/insertAdjacentHTML|document\.write|eval\(/.test(source));
});

test("the card source only talks to the print endpoint and the two services", () => {
  const source = readFileSync(cardPath, "utf8");
  const urls = [...source.matchAll(/["'`](\/api\/[^"'`?]*)/g)].map((m) => m[1]);
  assert.deepEqual([...new Set(urls)], ["/api/print_hub/print"]);
  assert.ok(source.includes('domain: "print_hub"') && source.includes('service: "scan"'));
});
