// Test delle case segnate "Venduta" a mano (web/src/lib/vendute.ts), usate dalla pagina Trend vendite.
// Si lanciano da tests/test_sito_operazione.py con Node 22.6+ (--experimental-strip-types).
import { test } from "node:test";
import assert from "node:assert/strict";
import { rigaDaManuale, unisciVendite, uidVendute } from "../../web/src/lib/vendute.ts";
import type { VendutaManuale, Venduto } from "../../web/src/lib/types.ts";

const manuale = (uid: string, extra: Partial<VendutaManuale> = {}): VendutaManuale => ({
  uid, territorio: "Verona", comune: "Verona", data_vendita: "2026-12-05", prezzo_vendita: null, nota: null,
  segnato: "2026-12-10T10:00:00Z", segnato_da: "loris@esempio.it",
  scheda: { indirizzo: "Via Roma 1", microzona: "Borgo Trento", fascia: "70/100", mq: 80, prezzo: 200_000,
            prezzo_iniziale: 220_000, source: "immobiliare", first_seen: "2026-11-05" },
  ...extra,
});

const bot = (uid: string, removed_at: string): Venduto => ({
  uid, territorio: "Verona", comune: null, microzona: "Borgo Trento", tipologia: null, fascia: "70/100", mq: 100,
  locali: 3, piano: "2", stato: "buono", privato: false, agenzia: "X", titolo: null, indirizzo: "Via Bot 2", url: null,
  source: "idealista", fonti: ["idealista"], lat: null, lon: null, prezzo_iniziale: 300_000, prezzo_finale: 280_000,
  prezzo_mq_finale: 2800, ribasso_pct: -6.7, n_ribassi: 1, first_seen: "2026-10-01", last_seen: "2026-11-20",
  removed_at, giorni_online: 50, doppioni: [],
});

test("una vendita segnata a mano diventa una riga del Trend vendite", () => {
  const r = rigaDaManuale(manuale("a"), "Verona");
  assert.equal(r.removed_at, "2026-12-05");
  assert.equal(r.giorni_online, 30);
  assert.equal(r.prezzo_finale, 200_000);
  assert.equal(r.prezzo_mq_finale, 2500);
  assert.equal(Math.round(r.ribasso_pct!), -9);
  assert.equal(r.n_ribassi, 1);
  assert.deepEqual(r.fonti, ["immobiliare"]);
  assert.ok(r.confermata);
});

test("col prezzo di vendita vero, il €/mq usa quello", () => {
  const r = rigaDaManuale(manuale("a", { prezzo_vendita: 180_000 }), "Verona");
  assert.equal(r.prezzo_mq_finale, 2250);
  assert.equal(r.prezzo_finale, 200_000); // l'ultima richiesta resta quella del portale
});

test("se il bot ha già la stessa casa resta una riga sola, confermata", () => {
  const righe = unisciVendite([bot("a", "2026-11-25"), bot("b", "2026-11-28")], [manuale("a", { prezzo_vendita: 250_000 })], "Verona");
  assert.equal(righe.length, 2);
  const a = righe.find((r) => r.uid === "a")!;
  assert.ok(a.confermata);
  assert.equal(a.removed_at, "2026-12-05");
  assert.equal(a.indirizzo, "Via Bot 2");
  assert.equal(a.prezzo_mq_finale, 2500);
  assert.equal(righe.find((r) => r.uid === "b")!.confermata, undefined);
  assert.equal(righe[0].uid, "a"); // la più recente per prima
});

test("si aggiungono le vendute ancora online e si escludono quelle di altri territori", () => {
  const righe = unisciVendite([bot("b", "2026-11-28")],
    [manuale("c"), manuale("d", { territorio: "Padova" })], "Verona");
  assert.deepEqual(righe.map((r) => r.uid), ["c", "b"]);
});

test("uid delle vendute", () => {
  assert.deepEqual([...uidVendute([manuale("a"), manuale("b")])].sort(), ["a", "b"]);
});
