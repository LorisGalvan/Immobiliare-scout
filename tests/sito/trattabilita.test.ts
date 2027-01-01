import { test } from "node:test";
import assert from "node:assert/strict";
import { giorniOnline, ordineAffare, PESI, punti, segnali } from "../../web/src/lib/trattabilita.ts";

const oggi = new Date("2027-01-01T12:00:00Z");
const casa = (x = {}) => ({ privato: false, giorni_online: 10, ribasso_pct: 0, n_ribassi: 0, titolo: "", descrizione: "",
  data_pubblicazione: null, scostamento_pct: -20, ...x });
const voti = (x = {}) => segnali(casa(x), oggi).map((s) => s.punti);

test("nessun segnale: conta solo lo sconto", () => {
  assert.deepEqual(voti(), []);
  assert.equal(ordineAffare(casa(), oggi), -20);
});

test("privato, annuncio fermo e ribassi ripetuti", () => {
  assert.deepEqual(voti({ privato: true }), [PESI.privato]);
  assert.deepEqual(voti({ giorni_online: 89 }), []);
  assert.deepEqual(voti({ giorni_online: 90 }), [PESI.fermo_90]);
  assert.deepEqual(voti({ giorni_online: 200 }), [PESI.fermo_180]);
  assert.deepEqual(voti({ ribasso_pct: -4 }), [PESI.un_ribasso]);
  assert.deepEqual(voti({ ribasso_pct: -9, n_ribassi: 3 }), [PESI.piu_ribassi]);
});

test("vale la data di pubblicazione se è più vecchia della prima lettura", () => {
  assert.equal(giorniOnline(casa({ data_pubblicazione: "2026-06-01" }), oggi), 214);
  assert.equal(giorniOnline(casa({ data_pubblicazione: "2026-12-31" }), oggi), 10);
  assert.equal(giorniOnline(casa({ data_pubblicazione: "2027-03-01" }), oggi), 10);
});

test("testo che apre o chiude alla trattativa", () => {
  assert.deepEqual(voti({ descrizione: "Prezzo trattabile, libero subito" }), [PESI.testo]);
  assert.deepEqual(voti({ descrizione: "Prezzo non trattabile" }), []);
  assert.deepEqual(voti({ descrizione: "Trattativa riservata" }), []);
});

test("i segnali spostano l'ordine, con un tetto", () => {
  const forte = casa({ privato: true, ribasso_pct: -10, n_ribassi: 2, giorni_online: 200, descrizione: "trattabile" });
  assert.equal(punti(segnali(forte, oggi)), PESI.massimo);
  assert.ok(ordineAffare(forte, oggi) < ordineAffare(casa({ scostamento_pct: -30 }), oggi));
});
