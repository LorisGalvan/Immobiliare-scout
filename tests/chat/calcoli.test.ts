// Test dei calcoli della chat (supabase/functions/chiedi/calcoli.ts).
// Si lanciano da pytest (tests/test_chat_calcoli.py) oppure a mano:
//   node --experimental-strip-types --test tests/chat/
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  contoFrazionamento,
  entraNelCampione,
  fasciaDi,
  interpretaRicerca,
  mediana,
  mqUnita,
  riferimento,
  scegliMicrozona,
  statistiche,
} from "../../supabase/functions/chiedi/calcoli.ts";

test("codice, link, numero e indirizzo", () => {
  assert.deepEqual(interpretaRicerca("idealista:35188972"), { uid: "idealista:35188972", numeri: ["35188972"], testo: null });
  assert.deepEqual(interpretaRicerca("https://www.idealista.it/immobile/35188972/").numeri, ["35188972"]);
  assert.deepEqual(interpretaRicerca("guarda l'annuncio 35188972 per favore").numeri, ["35188972"]);
  const ind = interpretaRicerca("Via Mazzini, 12 (Verona)");
  assert.equal(ind.uid, null);
  assert.deepEqual(ind.numeri, []);
  assert.equal(ind.testo, "Via Mazzini 12 Verona");
  assert.equal(interpretaRicerca("ab").testo, null);
});

test("fasce come config.yaml", () => {
  assert.equal(fasciaDi(69), "50/70");
  assert.equal(fasciaDi(70), "70/100");
  assert.equal(fasciaDi(100), "100+");
  assert.equal(fasciaDi(25), null);
});

test("mediana e percentili come pandas", () => {
  assert.equal(mediana([3000, 1000, 2000]), 2000);
  assert.equal(mediana([1000, 2000, 3000, 4000]), 2500);
  assert.equal(mediana([]), null);
  const s = statistiche([1000, 2000, 3000, 4000, 5000]);
  assert.deepEqual(s, { n: 5, mediana: 3000, p25: 2000, p75: 4000, min: 1000, max: 5000 });
});

test("microzona da nome parziale", () => {
  const zone = ["3 Borgo Trento m3", "5 Borgo Trento m5", "14 Cittadella m1", "Sud m7"];
  assert.deepEqual(scegliMicrozona("borgo trento m5", zone), { nome: "5 Borgo Trento m5" });
  assert.deepEqual(scegliMicrozona("cittadella", zone), { nome: "14 Cittadella m1" });
  const doppia = scegliMicrozona("Borgo Trento", zone);
  assert.ok("errore" in doppia && doppia.candidate?.length === 2);
  assert.ok("errore" in scegliMicrozona("Mantova", zone));
});

test("campione: posizioni non attendibili e annunci tolti da troppo", () => {
  const oggi = new Date("2026-11-30");
  assert.ok(entraNelCampione({ prezzo_mq: 3000, attivo: true }, oggi));
  assert.ok(entraNelCampione({ prezzo_mq: 3000, attivo: false, removed_at: "2026-10-01" }, oggi));
  assert.ok(!entraNelCampione({ prezzo_mq: 3000, attivo: false, removed_at: "2026-01-01" }, oggi));
  assert.ok(!entraNelCampione({ prezzo_mq: 3000, base_confronto: "posizione non attendibile: indirizzo dell'agenzia" }, oggi));
  assert.ok(!entraNelCampione({ prezzo_mq: null }, oggi));
});

test("riferimento: fascia, poi microzona intera, poi niente", () => {
  const d = { fascia: "70/100", microzona: "4 Borgo Trento m4" };
  assert.equal(riferimento({ mediana: 3500, n: 8 }, { mediana: 3000, n: 40 }, d).mediana_mq, 3500);
  const zona = riferimento({ mediana: 4000, n: 1 }, { mediana: 3000, n: 40 }, d);
  assert.equal(zona.mediana_mq, 3000);
  assert.match(zona.base, /intera/);
  assert.equal(riferimento({ mediana: null, n: 0 }, { mediana: 3000, n: 2 }, d).mediana_mq, null);
});

test("mq delle unità", () => {
  assert.equal(mqUnita(150, 2, null), 69);
  assert.equal(mqUnita(150, 2, 70), 70);
  assert.equal(mqUnita(null, 2, null), null);
});

test("conto del frazionamento: esempio di Borgo Trento m3", () => {
  // 2 × 70 mq × 3.737 €/mq = 523.180 €
  const c = contoFrazionamento({ mq: 150, prezzo: 300000, n_unita: 2, mq_unita: 70, mediana_mq: 3737 });
  assert.equal(c.valore_unita, 261590);
  assert.equal(c.valore_dopo, 523180);
  assert.equal(c.margine_lordo, 223180);
  assert.equal(c.margine_lordo_pct, 74.4);
  const costi = c.costi as Record<string, number>;
  assert.equal(costi.lavori, 97500); // 150 × 650
  assert.equal(costi.spese_tecniche, 7800);
  assert.equal(costi.impianti, 18000);
  assert.equal(costi.oneri_comunali_e_pratiche, 7000);
  assert.equal(costi.notaio_e_imposte_acquisto, 12000);
  assert.equal(costi.provvigioni_vendita, 15695);
  const inv = 300000 + 97500 + 7800 + 18000 + 7000 + 12000 + 15695.4;
  assert.equal(c.investimento_totale, Math.round(inv));
  assert.equal(c.margine_netto, Math.round(523180 - inv));
  // al prezzo massimo il margine netto è proprio quello obiettivo (20%)
  const pmax = c.prezzo_massimo_acquisto as number;
  const c2 = contoFrazionamento({ mq: 150, prezzo: pmax, n_unita: 2, mq_unita: 70, mediana_mq: 3737 });
  assert.ok(Math.abs((c2.margine_netto_pct_su_investimento as number) - 20) < 0.3);
});

test("conto senza prezzo o senza mq", () => {
  const senzaPrezzo = contoFrazionamento({ mq: 150, prezzo: null, n_unita: 2, mq_unita: 69, mediana_mq: 3000 });
  assert.equal(senzaPrezzo.margine_lordo, undefined);
  assert.ok((senzaPrezzo.prezzo_massimo_acquisto as number) > 0);
  const senzaMq = contoFrazionamento({ mq: null, prezzo: 200000, n_unita: 2, mq_unita: 70, mediana_mq: 3000 });
  assert.equal(senzaMq.margine_lordo, 220000);
  assert.ok(senzaMq.nota_costi);
});

import { distanzaDaZona, linkLeggibile, puntoDentro, stessoComune, testoDaHtml } from "../../supabase/functions/chiedi/calcoli.ts";

const quadrato = { type: "Polygon", coordinates: [[[11.0, 45.0], [11.01, 45.0], [11.01, 45.01], [11.0, 45.01], [11.0, 45.0]]] };
const conBuco = {
  type: "MultiPolygon",
  coordinates: [[
    [[11.0, 45.0], [11.01, 45.0], [11.01, 45.01], [11.0, 45.01], [11.0, 45.0]],
    [[11.004, 45.004], [11.006, 45.004], [11.006, 45.006], [11.004, 45.006], [11.004, 45.004]],
  ]],
};

test("punto dentro la microzona (anche multipoligoni con buchi)", () => {
  assert.ok(puntoDentro(11.005, 45.005, quadrato));
  assert.ok(!puntoDentro(11.02, 45.005, quadrato));
  assert.ok(puntoDentro(11.002, 45.002, conBuco));
  assert.ok(!puntoDentro(11.005, 45.005, conBuco));
  assert.ok(!puntoDentro(11.005, 45.005, { type: "Point", coordinates: [11, 45] }));
});

test("distanza dal bordo della microzona", () => {
  assert.equal(distanzaDaZona(11.005, 45.005, quadrato), 0);
  const d = distanzaDaZona(11.005, 45.011, quadrato); // 0,001° di latitudine a nord ≈ 110 m
  assert.ok(d > 100 && d < 120, String(d));
});

test("stesso comune", () => {
  assert.ok(stessoComune("Comune di Verona", "verona"));
  assert.ok(stessoComune("San Giovanni Lupatoto", "san giovanni lupatoto"));
  assert.ok(!stessoComune("Verona", "Villafranca di Verona"));
  assert.ok(!stessoComune(undefined, "Verona"));
});

test("link leggibili: solo siti pubblici", () => {
  assert.ok(linkLeggibile("https://www.proprieta.intesasanpaolo.com/ID142351024"));
  assert.equal(linkLeggibile("ftp://example.com/x"), null);
  assert.equal(linkLeggibile("http://127.0.0.1/admin"), null);
  assert.equal(linkLeggibile("http://localhost:8080/"), null);
  assert.equal(linkLeggibile("https://example.com:8443/"), null);
  assert.equal(linkLeggibile("http://[::1]/"), null);
  assert.equal(linkLeggibile("https://abc.supabase.co/rest/v1/annunci"), null);
  assert.equal(linkLeggibile("https://user:pw@example.com/"), null);
  assert.equal(linkLeggibile("non è un link"), null);
});

test("testo da una pagina HTML", () => {
  const html = `<html><head><title>Appartamento 142 m&sup2; &ndash; Verona</title>
    <meta name="description" content="Via Cesare Battisti 7, 275.000 &euro;">
    <script type="application/ld+json">{"@type":"Offer","price":275000}</script>
    <style>.x{color:red}</style></head>
    <body><script>var segreto = 1;</script><h1>Trilocale</h1><p>Superficie: 142 mq</p><p>Piano 2&deg;, da ristrutturare</p></body></html>`;
  const p = testoDaHtml(html);
  assert.match(p.titolo, /142 m² /);
  assert.equal(p.descrizione, "Via Cesare Battisti 7, 275.000 €");
  assert.match(p.dati, /"price":275000/);
  assert.match(p.testo, /Superficie: 142 mq/);
  assert.ok(!p.testo.includes("segreto") && !p.testo.includes("color"));
});

import { chiaveVia, parolaChiaveVia, somiglianzaVia } from "../../supabase/functions/chiedi/calcoli.ts";

test("nome della via ridotto all'essenziale", () => {
  assert.equal(chiaveVia("Via del Caval 12"), "caval");
  assert.equal(chiaveVia("via caval"), "caval");
  assert.equal(chiaveVia("V.le Cesare Battisti, 7/a"), "cesare battisti");
  assert.equal(chiaveVia("Via IV Novembre 3"), "iv novembre");
  assert.equal(chiaveVia("Via 4 Novembre"), "4 novembre");
  assert.equal(chiaveVia("Piazza dell'Erbe"), "erbe");
  assert.equal(chiaveVia("Località Ca' di Cozzi snc"), "ca cozzi");
  assert.equal(chiaveVia("Via Roma"), "roma");
  assert.equal(parolaChiaveVia("via Cesare Battisti 7"), "battisti");
});

test("somiglianza tra nomi di via", () => {
  assert.equal(somiglianzaVia("via caval", "Via del Caval"), 1);
  assert.ok(somiglianzaVia("via caval", "Via Cavalponte") >= 0.75);
  assert.ok(somiglianzaVia("via battisti", "Via Cesare Battisti 7") >= 0.75);
  assert.ok(somiglianzaVia("via mazzinni", "Via Giuseppe Mazzini") >= 0.75);
  assert.ok(somiglianzaVia("via marconi 5", "Via Guglielmo Marconi") >= 0.75);
  assert.ok(somiglianzaVia("via caval", "Via Mazzini") < 0.75);
  assert.ok(somiglianzaVia("via verdi", "Via Venezia") < 0.75);
  assert.equal(somiglianzaVia("", "Via Roma"), 0);
});
