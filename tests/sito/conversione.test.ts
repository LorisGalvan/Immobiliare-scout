// Test del cambio d'uso (web/src/lib/conversione.ts): si lanciano da tests/test_sito_operazione.py con Node 22.6+.
import { test } from "node:test";
import assert from "node:assert/strict";
import { conVociCambioUso, DEFAULT_CONVERSIONE, separaIndizi, vociCambioUso } from "../../web/src/lib/conversione.ts";
import { calcola, parametriIniziali } from "../../web/src/lib/operazione.ts";

test("voci del cambio d'uso: oneri al mq, pratiche e adeguamenti a corpo", () => {
  const v = vociCambioUso(80);
  assert.deepEqual(v.map((x) => x.importo), [80 * DEFAULT_CONVERSIONE.oneri_mq, DEFAULT_CONVERSIONE.pratiche, DEFAULT_CONVERSIONE.adeguamenti]);
  assert.equal(vociCambioUso(null).length, 2);           // senza mq niente oneri al mq
});

test("le voci si sostituiscono senza toccare gli altri extra", () => {
  const extra = [{ voce: "Serramenti", importo: 8000 }, ...vociCambioUso(80)];
  const nuove = conVociCambioUso(extra, vociCambioUso(100, { oneri_mq: 100, pratiche: 0, adeguamenti: 1000 }));
  assert.deepEqual(nuove, [{ voce: "Serramenti", importo: 8000 }, { voce: "Cambio d'uso: oneri comunali", importo: 10000 },
    { voce: "Cambio d'uso: adeguamenti (finestre, altezze...)", importo: 1000 }]);
  assert.deepEqual(conVociCambioUso(extra, []), [{ voce: "Serramenti", importo: 8000 }]);
});

test("i costi del cambio d'uso abbassano il margine del calcolo", () => {
  const p = { ...parametriIniziali({ prezzo: 60_000, mq: 80, privato: true }), eur_mq_intero: 3000 };
  const senza = calcola(p, { intero: null, unita: [] }).intero.margine!;
  const con = calcola({ ...p, extra: vociCambioUso(80) }, { intero: null, unita: [] }).intero.margine!;
  assert.ok(senza - con > 80 * DEFAULT_CONVERSIONE.oneri_mq + DEFAULT_CONVERSIONE.pratiche);
});

test("indizi del bot divisi in pro e contro", () => {
  assert.deepEqual(separaIndizi(["+ bagno già presente", "− piano terra", "- affittato"]),
    { pro: ["bagno già presente"], contro: ["piano terra", "affittato"] });
  assert.deepEqual(separaIndizi(null), { pro: [], contro: [] });
});
