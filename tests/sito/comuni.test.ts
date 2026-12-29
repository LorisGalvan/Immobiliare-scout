// Menu dei comuni diviso per città (web/src/lib/comuni.ts): lanciato da tests/test_sito_operazione.py.
import { test } from "node:test";
import assert from "node:assert/strict";
import { conteggioComuni, filtraPerComune, gruppiComuni } from "../../web/src/lib/comuni.ts";
import { alPianoTerra, zonaIndustriale } from "../../web/src/lib/conversione.ts";

const zona = (nome: string, comune: string, citta: string) => ({ nome, props: { comune, citta } });
const ann = (uid: string, comune: string, microzona: string) => ({ uid, comune, microzona, attivo: true });
const dataset: any = {
  territorio: "Verona",
  zone: [zona("Chievo", "Verona", "Verona"), zona("Sona 1", "Sona", "Verona"),
    zona("Vicenza 1", "Vicenza", "Vicenza"), zona("Creazzo", "Creazzo", "Vicenza")],
  annunci: [ann("a", "Verona", "Chievo"), ann("b", "Sona", "Sona 1"), ann("c", "Vicenza", "Vicenza 1"),
    ann("d", "Creazzo", "Creazzo"), ann("e", "Creazzo", "Creazzo")],
  aste: [], commerciali: [ann("f", "Vicenza", "Vicenza 1")],
  mediane: [{ microzona: "Chievo" }, { microzona: "Vicenza 1" }, { microzona: "Creazzo" }], frazionabili: [{ uid: "a" }, { uid: "c" }],
};

test("menu: una sezione per città, il capoluogo per primo", () => {
  const g = gruppiComuni(conteggioComuni(dataset));
  assert.deepEqual(g.map((x) => [x.nome, x.attivi, x.comuni.map((c) => c.nome)]),
    [["Verona e hinterland", 2, ["Verona", "Sona"]], ["Vicenza e hinterland", 3, ["Vicenza", "Creazzo"]]]);
});

test("scelta di una città con i suoi comuni, o di un comune solo", () => {
  const vi = filtraPerComune(dataset, "Vicenza e hinterland");
  assert.deepEqual(vi.annunci.map((a) => a.uid), ["c", "d", "e"]);
  assert.deepEqual(vi.mediane.map((m) => m.microzona), ["Vicenza 1", "Creazzo"]);
  assert.deepEqual([vi.commerciali.length, vi.frazionabili.length, vi.zone.length], [1, 1, 2]);
  assert.deepEqual(filtraPerComune(dataset, "Verona e hinterland").annunci.map((a) => a.uid), ["a", "b"]);
  assert.deepEqual(filtraPerComune(dataset, "Vicenza").annunci.map((a) => a.uid), ["c"]);
});

test("dati pubblicati prima (microzone senza città): un gruppo solo, come oggi", () => {
  const vecchio = { ...dataset, zone: dataset.zone.map((z: any) => ({ ...z, props: { comune: z.props.comune } })) };
  assert.equal(gruppiComuni(conteggioComuni(vecchio)).length, 1);
});

test("negozi: piano terra e fuori dalle zone industriali", () => {
  assert.ok(alPianoTerra({ piano: "T" }) && alPianoTerra({ piano: "R" }) && !alPianoTerra({ piano: "2" }));
  assert.ok(alPianoTerra({ piano: null, categoria: "negozio" }) && !alPianoTerra({ piano: null, categoria: "ufficio" }));
  assert.ok(zonaIndustriale(["− zona industriale o artigianale (dalla mappa)"]) && !zonaIndustriale(["+ bagno già presente"]));
});
