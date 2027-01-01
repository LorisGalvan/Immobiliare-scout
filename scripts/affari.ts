// I migliori affari per il report del mattino: stesso ordine della pagina Occasioni (sconto sulla zona più
// trattabilità, web/src/lib/trattabilita.ts). Legge i dati già pubblicati sul sito, non modifica nulla.
//
//   node --experimental-strip-types scripts/affari.ts              (su GitHub, serve SCOUT_SUPABASE_SERVICE_KEY)
//   node --experimental-strip-types scripts/affari.ts --apri CHIAVE_PRIVATA.pem < log
//
// Il progetto e i suoi log sono pubblici: nel log va solo un blocco cifrato con data/affari/chiave_pubblica.pem.
// La chiave privata sta nei file del progetto Claude, mai qui.
import { constants, createCipheriv, createDecipheriv, privateDecrypt, publicEncrypt, randomBytes } from "node:crypto";
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { pianoAltoSenzaAscensore } from "../web/src/lib/ascensore.ts";
import { ordineAffare, punti, segnali } from "../web/src/lib/trattabilita.ts";
import { uidScartati } from "../web/src/lib/valutazioni.ts";
import type { Annuncio, Valutazione } from "../web/src/lib/types.ts";

const SOGLIA = -15;
/** Oltre questo sconto di solito è un errore o una casa non confrontabile: nel report non si propone. */
export const SCONTO_SOSPETTO = -40;
/** Il report propone solo annunci riletti da poco: quelli dei portali fuori dal giro gratuito possono non esserci più. */
const GIORNI_MAX = 4;
const MQ_MAX = 250;
// Provato sui dati veri il 1/1/2027: senza questi filtri in testa c'erano capannoni, bar, rustici e ville da 600 mq.
const NON_CASA = /capannon|\blocale\b|negozi|\bbar\b|tabacch|ristorant|licenz|avviament|laborator|magazzin|uffici|albergh|hotel|terren|rustic|cascin|casale|fienil|al grezzo|palazz(?:o|ina)\b|\bstabile\b|\basta\b/i;
const DATI_DUBBI = /mq nel testo diversi|senza coordinate|posizione approssimativa|a reddito|affittat|usufrutto|rent to buy|in campagna/i;

/** Casa confrontabile, con dati affidabili e vista online da poco: si può proporre senza controllarla a mano. */
export function proponibile(a: Annuncio, oggi = new Date()): boolean {
  const visto = a.last_seen ? (oggi.getTime() - new Date(a.last_seen.slice(0, 10) + "T00:00:00Z").getTime()) / 86_400_000 : Infinity;
  return visto <= GIORNI_MAX && a.mq <= MQ_MAX && !NON_CASA.test(`${a.titolo ?? ""} ${a.indirizzo ?? ""} ${a.url}`) &&
    !(a.flags ?? []).some((f) => DATI_DUBBI.test(f)) &&
    pianoAltoSenzaAscensore(a) == null;       // lo sconto sarebbe solo apparente
}
const INIZIO = "AFFARI-CIFRATI:";

export interface Affare {
  uid: string; indirizzo: string; microzona: string | null; comune: string | null; prezzo: number; mq: number;
  scostamento_pct: number; riferimento_mq: number | null; stato: string | null; motivi: string[]; punti: number;
  url: string; inserzionista: string; first_seen: string | null; avvisi: string[];
}

/** Occasioni attive non ancora prese in mano dal team, le migliori per prime. */
export function scegli(annunci: Annuncio[], esclusi: Set<string>, quanti = 10, oggi = new Date()): Affare[] {
  return annunci
    .filter((a) => a.attivo && (a.tipo_vendita ?? "compravendita") === "compravendita" && a.scostamento_pct != null &&
      a.scostamento_pct <= SOGLIA && a.scostamento_pct > SCONTO_SOSPETTO && !esclusi.has(a.uid) && proponibile(a, oggi))
    .map((a) => ({ a, v: ordineAffare(a, oggi) }))
    .sort((x, y) => x.v - y.v)
    .slice(0, quanti)
    .map(({ a }) => {
      const s = segnali(a, oggi);
      return {
        uid: a.uid, indirizzo: a.indirizzo || a.titolo || "", microzona: a.microzona, comune: a.comune ?? null,
        prezzo: a.prezzo, mq: a.mq, scostamento_pct: Math.round(a.scostamento_pct!), stato: a.stato,
        riferimento_mq: a.riferimento_mq, motivi: s.map((x) => x.testo), punti: punti(s), url: a.url,
        inserzionista: a.privato ? "privato" : a.agenzia ?? "", first_seen: a.first_seen, avvisi: a.flags ?? [],
      };
    });
}

export function cifra(dati: unknown, pubblica: string): string {
  const k = randomBytes(32), iv = randomBytes(12);
  const c = createCipheriv("aes-256-gcm", k, iv);
  const ct = Buffer.concat([c.update(JSON.stringify(dati), "utf8"), c.final(), c.getAuthTag()]);
  const kk = publicEncrypt({ key: pubblica, padding: constants.RSA_PKCS1_OAEP_PADDING, oaepHash: "sha256" }, k);
  return INIZIO + [kk, iv, ct].map((b) => b.toString("base64")).join(".");
}

/** Apre l'ultimo blocco cifrato che trova nel testo (es. il log del giro). */
export function apri(testo: string, privata: string): unknown {
  const blocchi = [...testo.matchAll(new RegExp(INIZIO + "([A-Za-z0-9+/=]+)\\.([A-Za-z0-9+/=]+)\\.([A-Za-z0-9+/=]+)", "g"))];
  const m = blocchi.at(-1);
  if (!m) throw new Error("nessun blocco cifrato nel testo");
  const [kk, iv, ct] = m.slice(1).map((x) => Buffer.from(x, "base64"));
  const k = privateDecrypt({ key: privata, padding: constants.RSA_PKCS1_OAEP_PADDING, oaepHash: "sha256" }, kk);
  const d = createDecipheriv("aes-256-gcm", k, iv);
  d.setAuthTag(ct.subarray(-16));
  return JSON.parse(Buffer.concat([d.update(ct.subarray(0, -16)), d.final()]).toString("utf8"));
}

async function tutte<T>(url: string, chiave: string, tabella: string, filtro: string): Promise<T[]> {
  const out: T[] = [];
  const headers: Record<string, string> = { apikey: chiave };
  if (chiave.startsWith("eyJ")) headers.Authorization = `Bearer ${chiave}`;
  for (let da = 0; ; da += 1000) {
    const r = await fetch(`${url}/rest/v1/${tabella}?${filtro}&order=uid&limit=1000&offset=${da}`, { headers });
    if (!r.ok) throw new Error(`${tabella}: HTTP ${r.status}`);
    const righe = (await r.json()) as T[];
    out.push(...righe);
    if (righe.length < 1000) return out;
  }
}

async function main() {
  const i = process.argv.indexOf("--apri");
  if (i > 0) {
    console.log(JSON.stringify(apri(readFileSync(0, "utf8"), readFileSync(process.argv[i + 1], "utf8")), null, 1));
    return;
  }
  const url = process.env.SCOUT_SUPABASE_URL, chiave = process.env.SCOUT_SUPABASE_SERVICE_KEY;
  if (!url || !chiave) throw new Error("servono SCOUT_SUPABASE_URL e SCOUT_SUPABASE_SERVICE_KEY");
  const [annunci, valutazioni, pipeline, vendute] = await Promise.all([
    tutte<Annuncio>(url, chiave, "annunci", "select=*&attivo=is.true&occasione=is.true"),
    tutte<Valutazione>(url, chiave, "valutazioni", "select=*"),
    tutte<{ uid: string }>(url, chiave, "pipeline", "select=uid"),
    tutte<{ uid: string }>(url, chiave, "vendute_manuali", "select=uid"),
  ]);
  const esclusi = new Set([...uidScartati(valutazioni), ...pipeline.map((p) => p.uid), ...vendute.map((v) => v.uid)]);
  const affari = scegli(annunci, esclusi, Number(process.env.QUANTI) || 10);
  const conta = (n: number) => annunci.filter((a) => punti(segnali(a)) >= n).length;
  console.log(`occasioni attive ${annunci.length}; con un segnale di trattabilità ${conta(1)}, forti ${conta(5)}; ` +
    `sconto oltre il ${-SCONTO_SOSPETTO}% ${annunci.filter((a) => a.scostamento_pct! <= SCONTO_SOSPETTO).length}; proponibili ${annunci.filter((a) => a.scostamento_pct! > SCONTO_SOSPETTO && proponibile(a)).length}; scelti ${affari.length}`);
  console.log(cifra({ generato: new Date().toISOString(), affari }, readFileSync(new URL("../data/affari/chiave_pubblica.pem", import.meta.url), "utf8")));
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((e) => { console.error(String(e?.message ?? e)); process.exit(1); });
}
