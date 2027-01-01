// Test dei conti della scheda "Calcolo operazione" del sito (web/src/lib/operazione.ts).
// Si lanciano da tests/test_sito_operazione.py con Node 22.6+ (--experimental-strip-types).
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  allinea, calcola, impostaRegistro, mqUnita, parametriIniziali, riferimentoRivendita, unisci, unitaSuggerite, type Parametri, type RigaMercato,
} from "../../web/src/lib/operazione.ts";

const semplice = (): Parametri => ({
  ...parametriIniziali({ prezzo: 200_000, mq: 100, privato: true }),
  imposte_pct: 0, notaio: 0, home_staging: 0, agenzia_acquisto_pct: 0, lavori_mq: 500, tecnico_pct: 0, imprevisti_pct: 0, vendita_pct: 0,
  mesi: 12, tasso_pct: 0, gestione_mese: 0, tasse_pct: 0, margine_obiettivo_pct: 20,
  n_unita: 2, unita: [{ mq: null, eur_mq: null }, { mq: null, eur_mq: null }],
  perdita_superficie_pct: 10, impianti_unita: 0, bagno_unita: 0, cucina_unita: 0, pratiche_unita: 0, opere_frazionamento: 0,
});

test("intero: ricavo meno prezzo e lavori", () => {
  const { intero } = calcola(semplice(), { intero: 3500, unita: [null, null] });
  assert.equal(intero.ricavo, 350_000);
  assert.equal(intero.costi_totali, 50_000);
  assert.equal(intero.investimento, 250_000);
  assert.equal(intero.margine, 100_000);
  assert.equal(intero.roi_pct, 40);
  // prezzo max con margine 20%: 350k = 1,2 × (P + 50k)  =>  P = 241.666 -> 241.000
  assert.equal(intero.prezzo_max, 241_000);
});

test("frazionato: unità con la superficie utile e i costi per unità in più", () => {
  const p = { ...semplice(), impianti_unita: 9000, bagno_unita: 8000, cucina_unita: 5000, pratiche_unita: 3000, opere_frazionamento: 6000 };
  const { frazionato } = calcola(p, { intero: 3500, unita: [4000, 4000] });
  assert.deepEqual(frazionato.dettaglio_ricavo.map((d) => d.mq), [45, 45]);
  assert.equal(frazionato.ricavo, 360_000);
  // lavori 50k + (9+8+5)k per 1 unità in più + 6k opere + 2×3k pratiche
  assert.equal(frazionato.costi_totali, 50_000 + 22_000 + 6_000 + 6_000);
  assert.equal(frazionato.margine, 360_000 - 200_000 - 84_000);
});

test("i valori scritti dall'utente battono le mediane", () => {
  const p = { ...semplice(), eur_mq_intero: 3000, unita: [{ mq: 60, eur_mq: 3800 }, { mq: null, eur_mq: null }] };
  const r = calcola(p, { intero: 3500, unita: [4000, 4100] });
  assert.equal(r.intero.ricavo, 300_000);
  assert.deepEqual(r.frazionato.dettaglio_ricavo.map((d) => [d.mq, d.eur_mq]), [[60, 3800], [30, 4100]]);
});

test("percentuali, tempi, denaro e tasse", () => {
  const p = { ...semplice(), imposte_pct: 4, agenzia_acquisto_pct: 3, tecnico_pct: 10, imprevisti_pct: 10, vendita_pct: 3,
    tasso_pct: 5, gestione_mese: 100, tasse_pct: 26 };
  const { intero } = calcola(p, { intero: 4000, unita: [null, null] });
  const lavori = 50_000, tecnico = 5000, impr = 5000;
  const acq = 8000 + 6000;
  const denaro = (200_000 + acq + (lavori + tecnico + impr) / 2) * 0.05;
  const costi = acq + lavori + tecnico + impr + 12_000 + 1200 + denaro;
  assert.ok(Math.abs(intero.costi_totali! - costi) < 0.01);
  const tasse = (400_000 - 200_000 - costi) * 0.26;
  assert.ok(Math.abs(intero.tasse! - tasse) < 0.01);
  assert.ok(Math.abs(intero.margine! - (400_000 - 200_000 - costi - tasse)) < 0.01);
  // il prezzo massimo lascia davvero almeno il 20%
  const conMax = calcola({ ...p, prezzo: intero.prezzo_max }, { intero: 4000, unita: [null, null] }).intero;
  assert.ok(conMax.roi_pct! >= 20 && conMax.roi_pct! < 21);
});

test("dati mancanti: niente margine, ma dice cosa manca", () => {
  const p = { ...semplice(), prezzo: null };
  const { intero, frazionato } = calcola(p, { intero: null, unita: [4000, null] });
  assert.equal(intero.margine, null);
  assert.ok(intero.mancano.includes("prezzo di vendita €/mq"));
  assert.ok(intero.mancano.includes("prezzo d'acquisto"));
  assert.ok(frazionato.mancano.includes("prezzo di vendita di qualche unità"));
});

test("unità suggerite e allineamento della lista", () => {
  assert.equal(unitaSuggerite(null), 2);
  assert.equal(unitaSuggerite(100), 2);
  assert.equal(unitaSuggerite(150), 3);
  assert.equal(allinea([{ mq: 50, eur_mq: null }], 3).length, 3);
  assert.equal(allinea([{ mq: 50, eur_mq: null }], 3)[0].mq, 50);
  assert.deepEqual(mqUnita({ mq: 100, perdita_superficie_pct: 10, unita: [{ mq: 50, eur_mq: null }, { mq: null, eur_mq: null }, { mq: null, eur_mq: null }] }), [50, 20, 20]);
});

test("unisci: i salvati sovrascrivono, i campi nuovi restano di default", () => {
  const base = parametriIniziali({ prezzo: 150_000, mq: 120, privato: false });
  assert.equal(base.agenzia_acquisto_pct, 3);
  assert.equal(base.lavori_mq, 650);
  const p = unisci(base, { lavori_mq: 330, n_unita: 3, sconosciuto: 1 } as Partial<Parametri>);
  assert.equal(p.lavori_mq, 330);
  assert.equal(p.unita.length, 3);
  assert.equal(p.prezzo, 150_000);
  assert.ok(!("sconosciuto" in p));
});

test("mediana di rivendita: nuovo/ottimo della fascia, poi microzona, poi tutti gli stati", () => {
  const r = (fascia: string, stato: string, eur: number, extra: Partial<RigaMercato> = {}): RigaMercato =>
    ({ microzona: "Z1", fascia, stato, prezzo_mq: eur, attivo: true, ...extra });
  const righe = [
    r("30/50", "nuovo", 4000), r("30/50", "ottimo", 4200), r("30/50", "ottimo", 4400),
    r("30/50", "da_ristrutturare", 2000),
    r("100+", "nuovo", 3000), r("70/100", "ottimo", 3200),
    r("30/50", "nuovo", 9999, { tipo_vendita: "asta" }),
    r("30/50", "nuovo", 9999, { base_confronto: "posizione non attendibile: sede agenzia" }),
    r("30/50", "nuovo", 9999, { attivo: false, removed_at: "2020-01-01" }),
  ];
  const piccola = riferimentoRivendita(righe, "Z1", 45);
  assert.equal(piccola.eur_mq, 4200);
  assert.equal(piccola.n, 3);
  const grande = riferimentoRivendita(righe, "Z1", 120);   // fascia 100+ ha 1 solo: tutta la microzona nuovo/ottimo
  assert.equal(grande.n, 5);
  assert.equal(grande.eur_mq, 4000);
  assert.equal(riferimentoRivendita(righe, null, 45).eur_mq, null);
  assert.equal(riferimentoRivendita(righe, "Z9", 45).eur_mq, null);
});

test("imposta di registro dalla rendita (via Tombetta: rendita 645)", () => {
  // seconda casa: 9% di 645 × 126 = 7.314 (+100 fisse); prima casa: 2% di 645 × 115,5 = 1.490 (+100)
  assert.ok(Math.abs(impostaRegistro({ rendita_catastale: 645, prima_casa: false, imposte_pct: 6 }, 83_000) - 7414.3) < 0.01);
  assert.ok(Math.abs(impostaRegistro({ rendita_catastale: 645, prima_casa: true, imposte_pct: 6 }, 83_000) - 1589.95) < 0.01);
  assert.equal(impostaRegistro({ rendita_catastale: 100, prima_casa: true, imposte_pct: 6 }, 83_000), 1100);   // minimo 1.000
  assert.equal(impostaRegistro({ rendita_catastale: null, prima_casa: false, imposte_pct: 6 }, 100_000), 6000);
});

test("notaio a corpo e home staging per unità", () => {
  const p = { ...semplice(), notaio: 5000, home_staging: 4000 };
  const { intero, frazionato } = calcola(p, { intero: 3500, unita: [4000, 4000] });
  assert.equal(intero.costi_totali, 50_000 + 5000 + 4000);
  assert.equal(frazionato.costi_totali, 50_000 + 5000 + 8000);
});
