import { type CSSProperties, useState } from "react";
import { useNavigate } from "react-router-dom";
import { eur, FONTE, num, piano } from "../lib/format";
import { nInserzionisti } from "../lib/doppioni";
import { indirizzoAgenzia, zonaDaVerificare } from "../lib/agenzia";
import { pianoAltoSenzaAscensore } from "../lib/ascensore";
import { punti, segnali } from "../lib/trattabilita";
import { useData } from "../lib/store";
import { useZoom } from "../lib/zoom";
import type { Annuncio } from "../lib/types";
import { nomeUtente, NESSUNA, perAnnuncio } from "../lib/valutazioni";
import { BadgeStato, Scostamento, Vuoto } from "./ui";
import { ChipVenduta, VendutaAnnuncio } from "./Venduta";
import { BottoneScartati } from "./Scartati";
import { useNascondiScartati } from "../lib/scartati";

/** Tabella su desktop, schede su telefono. */
type Inserzionista = "tutti" | "privati" | "agenzie";
const ETICHETTE: Record<Inserzionista, string> = { tutti: "Tutti", privati: "Privati", agenzie: "Agenzie" };
const passa = (a: Annuncio, f: Inserzionista) => f === "tutti" || (f === "privati" ? !!a.privato : !a.privato);

/** Tabella su desktop, schede su telefono. Sopra, il filtro Tutti / Privati / Agenzie. */
export default function ListaAnnunci({ annunci: tutti, vuoto = "Nessun annuncio", mostraZona = true, filtroInserzionista = true, inserzionista, onInserzionista }:
  { annunci: Annuncio[]; vuoto?: string; mostraZona?: boolean; filtroInserzionista?: boolean;
    /** se la pagina vuole ricordarsi la scelta, la tiene lei */
    inserzionista?: string; onInserzionista?: (v: Inserzionista) => void }) {
  const [insLocale, setInsLocale] = useState<Inserzionista>("tutti");
  const { vendutaDi } = useData();
  const [mostraVendute, setMostraVendute] = useState(false);
  const ins: Inserzionista = inserzionista && inserzionista in ETICHETTE ? (inserzionista as Inserzionista) : onInserzionista ? "tutti" : insLocale;
  const setIns = onInserzionista ?? setInsLocale;
  const perIns = filtroInserzionista ? tutti.filter((a) => passa(a, ins)) : tutti;
  // le case segnate "Venduta" dal team escono dalla lista (si possono rivedere col pulsante)
  const nVendute = perIns.filter((a) => vendutaDi.has(a.uid)).length;
  const nonVendute = mostraVendute ? perIns : perIns.filter((a) => !vendutaDi.has(a.uid));
  // gli scartati dal team escono dalla lista se l'interruttore (uguale in tutto il sito) è acceso
  const { filtra, quanti } = useNascondiScartati();
  const nScartati = quanti(nonVendute);
  const annunci = filtra(nonVendute);
  const filtro = filtroInserzionista && tutti.length > 0 && (
    <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5 text-sm" role="group" aria-label="Inserzionista">
      {(Object.keys(ETICHETTE) as Inserzionista[]).map((k) => (
        <button key={k} type="button" onClick={() => setIns(k)} aria-pressed={ins === k}
          className={`rounded-md px-3 py-1 font-medium ${ins === k ? "bg-brand-700 text-white" : "text-slate-600 hover:bg-slate-100"}`}>
          {ETICHETTE[k]} <span className={ins === k ? "text-white/70" : "text-slate-400"}>{tutti.filter((a) => passa(a, k)).length}</span>
        </button>
      ))}
    </div>
  );
  return (
    <>
      {tutti.length > 0 && (
        <div className="mb-2 flex flex-wrap items-center gap-2">
          {filtro}
          <BottoneScartati n={nScartati} />
          {nVendute > 0 && (
            <button type="button" onClick={() => setMostraVendute(!mostraVendute)} aria-pressed={mostraVendute}
              className={`chip border px-3 py-1 ${mostraVendute ? "border-slate-700 bg-slate-700 text-white" : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"}`}
              title="Case che il team ha segnato vendute: sono nascoste dalla lista">
              {mostraVendute ? "Nascondi" : "Mostra"} vendute <span className={`ml-1 ${mostraVendute ? "text-white/70" : "text-slate-400"}`}>{nVendute}</span>
            </button>
          )}
          <Zoom />
        </div>
      )}
      <Elenco annunci={annunci} vuoto={vuoto} mostraZona={mostraZona} />
    </>
  );
}

/** − 100% +: rimpicciolisce o ingrandisce la lista, per vedere tutte le colonne insieme. */
function Zoom() {
  const { zoom, meno, piu, normale } = useZoom();
  const btn = "rounded-md px-2.5 py-1 font-semibold text-slate-600 hover:bg-slate-100 disabled:opacity-30 disabled:hover:bg-transparent";
  return (
    <div className="ml-auto inline-flex items-center rounded-lg border border-slate-200 bg-white p-0.5 text-sm" role="group" aria-label="Zoom della lista">
      <span className="hidden px-2 text-xs text-slate-400 sm:inline">Zoom</span>
      <button type="button" className={btn} onClick={meno} disabled={!meno} title="Rimpicciolisci: entrano più colonne e più righe" aria-label="Rimpicciolisci">−</button>
      <button type="button" className="min-w-[3.5rem] rounded-md px-1 py-1 tabular-nums text-slate-700 hover:bg-slate-100 disabled:hover:bg-transparent"
        onClick={normale} disabled={!normale} title={normale ? "Torna al 100%" : undefined}>{zoom}%</button>
      <button type="button" className={btn} onClick={piu} disabled={!piu} title="Ingrandisci" aria-label="Ingrandisci">+</button>
    </div>
  );
}

function Elenco({ annunci, vuoto, mostraZona }: { annunci: Annuncio[]; vuoto: string; mostraZona: boolean }) {
  const nav = useNavigate();
  const { valutazioni, vendutaDi } = useData();
  const { zoom } = useZoom();
  const scala = zoom === 100 ? undefined : ({ zoom: zoom / 100 } as CSSProperties);
  const team = perAnnuncio(valutazioni);
  const teamDi = (uid: string) => team.get(uid) ?? NESSUNA;
  const statoDi = (uid: string) => teamDi(uid).stato;
  // al passaggio del mouse: chi ha valutato e cosa ha scritto
  const dettaglio = (uid: string) =>
    teamDi(uid).voci.map((v) => `${nomeUtente(v)}${v.nota?.trim() ? ": " + v.nota.trim() : ""}`).join("\n") || undefined;
  if (!annunci.length) return <Vuoto>{vuoto}</Vuoto>;
  return (
    <>
      {/* La tabella scorre dentro il suo riquadro: così la riga dei nomi colonna resta sempre in vista. */}
      <div className="card hidden max-h-[calc(100vh-5rem)] overflow-auto md:block">
        <table className="min-w-full divide-y divide-slate-100" style={scala}>
          <thead className="sticky top-0 z-10 bg-slate-50 shadow-[0_1px_0_0_theme(colors.slate.200)]">
            <tr>
              <th className="th">Scost.</th>
              {mostraZona && <th className="th">Microzona</th>}
              <th className="th">Indirizzo</th>
              <th className="th text-right">MQ</th>
              <th className="th text-right">Prezzo</th>
              <th className="th text-right">€/mq</th>
              <th className="th text-right">Rif. €/mq</th>
              <th className="th">Piano</th>
              <th className="th">Inserzionista</th>
              <th className="th text-right">Giorni</th>
              <th className="th">Team</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {annunci.map((a) => (
              <tr key={a.uid} onClick={() => nav(`/annuncio/${encodeURIComponent(a.uid)}`)}
                className={`cursor-pointer hover:bg-brand-50/50 ${a.attivo && !vendutaDi.has(a.uid) ? "" : "text-slate-400 line-through"}`}>
                <td className="td"><Scostamento v={a.scostamento_pct} /></td>
                {mostraZona && <td className="td text-slate-600">{a.microzona ?? "–"}</td>}
                <td className="td max-w-[16rem] truncate font-medium">{vendutaDi.get(a.uid) && <ChipVenduta v={vendutaDi.get(a.uid)!} />}<SedeAgenzia a={a} /><ZonaDubbia a={a} />{a.indirizzo || a.titolo}</td>
                <td className="td text-right tabular-nums">{num(a.mq)}</td>
                <td className="td text-right tabular-nums">
                  {eur(a.prezzo)}
                  {(a.ribasso_pct ?? 0) < 0 && <span className="ml-1 text-xs text-rose-600">↓{Math.abs(a.ribasso_pct!).toFixed(0)}%</span>}
                </td>
                <td className="td text-right tabular-nums">{num(a.prezzo_mq)}</td>
                <td className="td text-right tabular-nums text-slate-500">{num(a.riferimento_mq)}</td>
                <td className="td whitespace-nowrap">{piano(a.piano)}<SenzaAscensore a={a} breve /></td>
                <td className="td max-w-[13rem] truncate text-slate-600">
                  <Trattabile a={a} />
                  <Copie a={a} />
                  {a.privato ? <span className="chip bg-violet-100 text-violet-800">Privato</span> : a.agenzia ?? "–"}
                  <span className="ml-1 text-xs text-slate-400">{FONTE[a.source]?.split(".")[0]}</span>
                </td>
                <td className="td text-right tabular-nums text-slate-500">{a.giorni_online ?? "–"}</td>
                <td className="td whitespace-nowrap" title={dettaglio(a.uid)}>
                  <BadgeStato stato={statoDi(a.uid)} />
                  {teamDi(a.uid).autore && <span className="ml-1 text-xs text-slate-400">{teamDi(a.uid).autore}</span>}
                  {teamDi(a.uid).voci.some((v) => v.nota?.trim()) && <span className="ml-1 text-xs text-slate-400" aria-label="con nota">✎</span>}
                  <span className="ml-1"><VendutaAnnuncio a={a} piccolo /></span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="space-y-2 md:hidden" style={scala}>
        {annunci.map((a) => (
          <div key={a.uid} role="button" tabIndex={0} onClick={() => nav(`/annuncio/${encodeURIComponent(a.uid)}`)}
            onKeyDown={(e) => e.key === "Enter" && nav(`/annuncio/${encodeURIComponent(a.uid)}`)}
            className={`card block w-full cursor-pointer p-3 text-left ${a.attivo && !vendutaDi.has(a.uid) ? "" : "opacity-60"}`}>
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="truncate font-medium"><SedeAgenzia a={a} /><ZonaDubbia a={a} />{a.indirizzo || a.titolo}</div>
                {mostraZona && <div className="truncate text-xs text-slate-500">{a.microzona}</div>}
              </div>
              <Scostamento v={a.scostamento_pct} />
            </div>
            <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm tabular-nums">
              <span className="font-semibold">{eur(a.prezzo)}</span>
              <span>{num(a.mq)} mq</span>
              <span className="text-slate-500">{num(a.prezzo_mq)} €/mq</span>
              {(a.ribasso_pct ?? 0) < 0 && <span className="text-xs text-rose-600">↓{Math.abs(a.ribasso_pct!).toFixed(0)}%</span>}
              {a.privato && <span className="chip bg-violet-100 text-violet-800">Privato</span>}
              <Trattabile a={a} />
              <SenzaAscensore a={a} />
              <Copie a={a} />
              <BadgeStato stato={statoDi(a.uid)} />
              {teamDi(a.uid).autore && <span className="text-xs text-slate-400">{teamDi(a.uid).autore}</span>}
              <span className="ml-auto"><VendutaAnnuncio a={a} piccolo /></span>
            </div>
          </div>
        ))}
      </div>
    </>
  );
}

/** "💬 tratta": almeno due motivi, o uno forte, per pensare che il prezzo si possa abbassare. */
function Trattabile({ a }: { a: Annuncio }) {
  if (!a.attivo) return null;
  const s = segnali(a);
  if (punti(s) < 5) return null;
  return <span className="chip mr-1 bg-emerald-100 text-emerald-800" title={`Più disposto a trattare: ${s.map((x) => x.testo).join(", ")}`}>💬 tratta</span>;
}

/** "3 agenzie": lo stesso immobile è pubblicato più volte ed è raccolto in questa scheda. */
function Copie({ a }: { a: Annuncio }) {
  if (!a.doppioni?.length) return null;
  const n = Math.max(nInserzionisti(a), 1);
  const testo = n > 1 ? `${n} inserzionisti` : `${a.doppioni.length + 1} annunci`;
  return <span className="chip mr-1 bg-sky-100 text-sky-800" title={`Stesso immobile pubblicato ${a.doppioni.length + 1} volte`}>{testo}</span>;
}

/** "🧭 zona da verificare": la posizione non torna con l'annuncio, non conta nella microzona. */
function ZonaDubbia({ a }: { a: Annuncio }) {
  const motivo = zonaDaVerificare(a);
  if (motivo == null) return null;
  return (
    <span className="chip mr-1 bg-amber-100 text-amber-800" title={`Zona da verificare: esclusa dalla valutazione della microzona. ${motivo}`}>
      🧭 zona da verificare
    </span>
  );
}

/** "📍 sede agenzia": la posizione è quella dell'ufficio, l'annuncio non conta nella microzona. */
function SedeAgenzia({ a }: { a: Annuncio }) {
  const motivo = indirizzoAgenzia(a);
  if (motivo == null) return null;
  return (
    <span className="chip mr-1 bg-orange-100 text-orange-800" title={`Indirizzo dell'agenzia, non dell'immobile: escluso dalla valutazione della microzona. ${motivo}`}>
      📍 sede agenzia
    </span>
  );
}

/** "🪜 senza ascensore": dal 3° piano in su, senza ascensore (o non citato), si rivende male. */
export function SenzaAscensore({ a, breve = false }: { a: Annuncio; breve?: boolean }) {
  const motivo = pianoAltoSenzaAscensore(a);
  if (motivo == null) return null;
  const certo = motivo.includes("senza ascensore");
  return (
    <span className={`chip ml-1 ${certo ? "bg-rose-100 text-rose-800" : "bg-amber-100 text-amber-800"}`}
      title={`${motivo}: piano alto senza ascensore si rivende male, verifica prima di fare un'offerta.`}>
      🪜 {certo ? "no ascensore" : breve ? "ascensore?" : "ascensore non indicato"}
    </span>
  );
}
