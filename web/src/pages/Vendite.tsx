import { useEffect, useMemo, useState } from "react";
import { vendite as caricaVendite } from "../lib/data";
import { cittaComuni, nellaScelta } from "../lib/comuni";
import { useFiltri } from "../lib/filtri";
import { data, eur, FONTE, num, pct, STATO } from "../lib/format";
import { etichettaFase } from "../lib/pipeline";
import { useData } from "../lib/store";
import type { ControlloFonte, RigaVendita } from "../lib/types";
import { unisciVendite } from "../lib/vendute";
import { dettaglioVenduta } from "../components/Venduta";
import { perAnnuncio } from "../lib/valutazioni";
import { AzzeraFiltri, Kpi, Titolo, Vuoto } from "../components/ui";

const PERIODI = [
  { v: 90, label: "3 mesi" },
  { v: 180, label: "6 mesi" },
  { v: 365, label: "1 anno" },
  { v: 0, label: "Tutto" },
];

const mediana = (xs: number[]) => {
  const v = xs.filter((x) => x != null && !isNaN(x)).sort((a, b) => a - b);
  if (!v.length) return null;
  const m = Math.floor(v.length / 2);
  return v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2;
};
const oggiIso = () => new Date().toISOString().slice(0, 10);
const giorniFa = (n: number) => new Date(Date.now() - n * 86400000).toISOString().slice(0, 10);
const meseLabel = (m: string) =>
  new Date(m + "-01T00:00:00").toLocaleDateString("it-IT", { month: "short", year: "2-digit" });
const giorniTra = (a: string, b: string) =>
  Math.round((new Date(b + "T00:00:00").getTime() - new Date(a + "T00:00:00").getTime()) / 86400000);

export default function Vendite() {
  const { dataset, tutto, territorio, valutazioni, pipeline, comune, vendute, vendutaDi } = useData();
  const [righeBot, setRighe] = useState<RigaVendita[] | null>(null);
  const [controlli, setControlli] = useState<ControlloFonte[]>([]);
  const [errore, setErrore] = useState<string | null>(null);
  const { f, imposta, azzera, attivi } = useFiltri("vendite", { periodo: 180, zona: "", stato: "", fascia: "", confermate: false });
  // spariti dai portali (bot) + case segnate "Venduta" a mano dal team
  const righe = useMemo(() => (righeBot && territorio ? unisciVendite(righeBot, vendute, territorio) : righeBot), [righeBot, vendute, territorio]);

  useEffect(() => {
    if (!territorio) return;
    setRighe(null);
    caricaVendite(territorio)
      .then((r) => { setRighe(r.vendite); setControlli(r.controlli); setErrore(null); })
      .catch((e) => setErrore(String(e.message ?? e)));
  }, [territorio]);

  const team = useMemo(() => perAnnuncio(valutazioni), [valutazioni]);
  const fasePipeline = useMemo(() => new Map(pipeline.map((p) => [p.uid, p.fase])), [pipeline]);
  const da = f.periodo ? giorniFa(f.periodo) : "";

  const citta = useMemo(() => (tutto ? cittaComuni(tutto) : new Map<string, string>()), [tutto]);
  // filtri comuni a tutto (tranne la zona, che filtra solo l'elenco in fondo)
  const base = useMemo(() => (righe ?? []).filter((r) =>
    (!da || r.removed_at >= da) && (!comune || !tutto || nellaScelta(r.comune || tutto.territorio, comune, citta, tutto.territorio)) &&
    (!f.stato || (f.stato === "ristrutturato" ? r.stato === "ottimo" || r.stato === "nuovo" : r.stato === f.stato)) &&
    (!f.fascia || r.fascia === f.fascia) && (!f.confermate || !!r.confermata || !!r.venduto_foto)), [righe, da, comune, citta, tutto, f.stato, f.fascia, f.confermate]);
  const lista = useMemo(() => base.filter((r) => !f.zona || (r.microzona ?? "") === f.zona), [base, f.zona]);

  // mesi coperti dal periodo (per i "mesi di offerta"): dal primo sparito visto a oggi
  const mesiPeriodo = useMemo(() => {
    // non contare i mesi in cui il bot non guardava ancora: si parte dal primo sparito registrato
    const prima = (righe ?? []).reduce((m, r) => (r.removed_at < m ? r.removed_at : m), oggiIso());
    const inizio = da > prima ? da : prima;
    return Math.max(giorniTra(inizio, oggiIso()), 14) / 30.4;
  }, [da, righe]);

  const zone = useMemo(() => {
    if (!dataset) return [];
    const per = new Map<string, RigaVendita[]>();
    for (const r of base) {
      const k = r.microzona ?? "";
      per.set(k, [...(per.get(k) ?? []), r]);
    }
    const attiviZona = (z: string) => dataset.annunci.filter((a) => a.attivo && !vendutaDi.has(a.uid) && (a.microzona ?? "") === z &&
      (!f.fascia || a.fascia === f.fascia) &&
      (!f.stato || (f.stato === "ristrutturato" ? a.stato === "ottimo" || a.stato === "nuovo" : a.stato === f.stato))).length;
    return [...per.entries()].map(([z, vs]) => {
      const att = attiviZona(z);
      const alMese = vs.length / mesiPeriodo;
      return {
        zona: z, n: vs.length, attivi: att,
        giorni: mediana(vs.map((v) => v.giorni_online ?? NaN)),
        mq: mediana(vs.map((v) => v.prezzo_mq_finale ?? NaN)),
        ribasso: mediana(vs.map((v) => v.ribasso_pct ?? NaN)),
        mesiOfferta: alMese > 0 ? att / alMese : null,
      };
    }).sort((a, b) => b.n - a.n);
  }, [base, dataset, mesiPeriodo, f.fascia, f.stato, vendutaDi]);

  const mesi = useMemo(() => {
    const conta = new Map<string, number>();
    for (const r of base) conta.set(r.removed_at.slice(0, 7), (conta.get(r.removed_at.slice(0, 7)) ?? 0) + 1);
    if (!conta.size) return [];
    const chiavi = [...conta.keys()].sort();
    const out: { mese: string; n: number }[] = [];
    const d = new Date(chiavi[0] + "-01T00:00:00");
    const fine = oggiIso().slice(0, 7);
    while (out.length < 36) {
      const k = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
      out.push({ mese: k, n: conta.get(k) ?? 0 });
      if (k >= fine) break;
      d.setMonth(d.getMonth() + 1);
    }
    return out.slice(-12);
  }, [base]);
  const [hover, setHover] = useState<number | null>(null);

  if (!dataset) return null;
  if (errore) {
    return (
      <>
        <Titolo>Trend vendite</Titolo>
        <Vuoto>
          La pagina non è ancora pronta: il database deve ricevere le nuove tabelle (succede da solo dopo
          l'aggiornamento del sito) e il bot deve fare un giro. <span className="block pt-2 text-xs text-slate-400">{errore}</span>
        </Vuoto>
      </>
    );
  }
  const maxMese = Math.max(1, ...mesi.map((m) => m.n));
  const conRibasso = base.filter((r) => (r.ribasso_pct ?? 0) < 0).length;
  const vecchio = giorniFa(10);

  return (
    <>
      <Titolo sotto="Immobili spariti da tutti i portali: probabilmente venduti (o ritirati dal venditore). In più le case che il team ha segnato Venduta a mano e quelle ancora online con la scritta VENDUTO sulla foto: sono vendite confermate.">
        Trend vendite {righe && <span className="text-slate-400">({base.length})</span>}
      </Titolo>

      <div className="mb-4 flex flex-wrap items-center gap-2">
        {PERIODI.map((p) => (
          <button key={p.v} onClick={() => imposta("periodo", p.v)}
            className={`chip border ${f.periodo === p.v ? "border-brand-600 bg-brand-600 text-white" : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"}`}>
            {p.label}
          </button>
        ))}
        <select className="input w-auto" value={f.fascia} onChange={(e) => imposta("fascia", e.target.value)}>
          <option value="">Tutte le metrature</option>
          {dataset.fasce.map((x) => <option key={x} value={x}>{x} mq</option>)}
        </select>
        <select className="input w-auto" value={f.stato} onChange={(e) => imposta("stato", e.target.value)}>
          <option value="">Qualsiasi stato</option>
          <option value="da_ristrutturare">Da ristrutturare</option>
          <option value="buono">Buono / abitabile</option>
          <option value="ristrutturato">Ristrutturato / nuovo</option>
        </select>
        <label className="inline-flex items-center gap-1.5 text-sm text-slate-600" title="Solo le case che il team ha segnato vendute con il pulsante Venduta">
          <input type="checkbox" checked={!!f.confermate} onChange={(e) => imposta("confermate", e.target.checked)} />Solo vendite confermate
        </label>
        <AzzeraFiltri attivi={attivi} onClick={azzera} />
      </div>

      {!righe ? (
        <div className="h-40 animate-pulse rounded-xl bg-slate-200" />
      ) : !righe.length ? (
        <Vuoto>
          Nessun immobile sparito dai portali per ora. Il bot li conta solo quando rilegge per intero una fonte:
          servono almeno due giri completi (per Immobiliare, Idealista e Casa: due aggiornamenti a pagamento).
        </Vuoto>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Kpi label="Spariti dai portali" valore={num(base.length)}
              sotto={<>{f.periodo ? `negli ultimi ${PERIODI.find((p) => p.v === f.periodo)?.label}` : "da quando il bot li segue"}
                {base.some((r) => r.confermata) && <> · <b className="text-slate-700">{base.filter((r) => r.confermata).length} confermate</b> da voi</>}
                {base.some((r) => r.venduto_foto) && <> · <b className="text-slate-700">{base.filter((r) => r.venduto_foto).length} con VENDUTO</b> sulla foto</>}</>} />
            <Kpi label="Giorni online" valore={num(mediana(base.map((r) => r.giorni_online ?? NaN)))}
              sotto="mediana, dalla pubblicazione all'ultima volta visto" />
            <Kpi label="Sconto sulla richiesta" valore={pct(mediana(base.map((r) => r.ribasso_pct ?? NaN)))}
              sotto="mediana, primo prezzo → ultimo prezzo" />
            <Kpi label="Con almeno un ribasso" valore={base.length ? `${Math.round((conRibasso / base.length) * 100)}%` : "–"}
              sotto={`${conRibasso} immobili`} />
          </div>

          {mesi.length > 1 && (
            <div className="card mt-4 p-4">
              <div className="flex items-baseline justify-between">
                <h2 className="text-sm font-semibold">Spariti per mese</h2>
                <span className="text-xs text-slate-500">
                  {hover != null ? `${meseLabel(mesi[hover].mese)}: ${mesi[hover].n} immobili` : "passa sopra una barra"}
                </span>
              </div>
              <div className="mt-3 flex h-32 items-end gap-1 border-b border-slate-200" onMouseLeave={() => setHover(null)}>
                {mesi.map((m, i) => (
                  <div key={m.mese} className="flex h-full max-w-[64px] flex-1 cursor-default items-end" onMouseEnter={() => setHover(i)}
                    title={`${meseLabel(m.mese)}: ${m.n}`}>
                    <div className={`w-full rounded-t ${hover === i ? "bg-brand-700" : "bg-brand-500"}`}
                      style={{ height: `${(m.n / maxMese) * 100}%`, minHeight: m.n ? 2 : 0 }} />
                  </div>
                ))}
              </div>
              <div className="mt-1 flex gap-1 text-[10px] text-slate-400">
                {mesi.map((m) => <div key={m.mese} className="max-w-[64px] flex-1 truncate text-center">{meseLabel(m.mese)}</div>)}
              </div>
              <p className="mt-2 text-xs text-slate-500">
                La data è quella del giro in cui il bot si è accorto che l'annuncio non c'era più: per i portali letti
                con l'aggiornamento a pagamento (ogni 2-3 settimane) gli spariti arrivano a gruppi.
              </p>
            </div>
          )}

          <div className="card mt-4 overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-100">
              <thead className="bg-slate-50">
                <tr>
                  <th className="th">Microzona</th>
                  <th className="th text-right">Spariti</th>
                  <th className="th text-right">Attivi ora</th>
                  <th className="th text-right">Giorni online</th>
                  <th className="th text-right">€/mq ultimo prezzo</th>
                  <th className="th text-right">Sconto</th>
                  <th className="th text-right" title="Annunci attivi ÷ immobili spariti al mese: in quanti mesi si esaurirebbe l'offerta di oggi. Basso = zona che vende in fretta.">
                    Mesi di offerta ⓘ
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {zone.map((z) => (
                  <tr key={z.zona} onClick={() => imposta("zona", f.zona === z.zona ? "" : z.zona)}
                    className={`cursor-pointer hover:bg-brand-50/50 ${f.zona === z.zona ? "bg-brand-50" : ""}`}>
                    <td className="td font-medium">{z.zona || <span className="italic text-slate-400">senza zona</span>}</td>
                    <td className="td text-right tabular-nums">{z.n}</td>
                    <td className="td text-right tabular-nums">{z.attivi}</td>
                    <td className="td text-right tabular-nums">{num(z.giorni)}</td>
                    <td className="td text-right tabular-nums">{num(z.mq)}</td>
                    <td className="td text-right tabular-nums">{pct(z.ribasso)}</td>
                    <td className="td text-right tabular-nums">{z.mesiOfferta == null ? "–" : z.mesiOfferta.toFixed(1).replace(".", ",")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="px-4 py-2 text-xs text-slate-500">Clicca una zona per vedere solo i suoi immobili qui sotto. Con pochi immobili (1-2) i numeri della zona sono indicativi.</p>
          </div>

          <h2 className="mt-6 mb-2 text-sm font-semibold">
            {f.zona ? <>Immobili spariti in {f.zona} <button className="ml-2 text-xs font-normal text-brand-700 hover:underline" onClick={() => imposta("zona", "")}>tutte le zone</button></> : "Immobili spariti"}
            <span className="ml-1 font-normal text-slate-400">({lista.length})</span>
          </h2>
          <div className="card overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-100 text-sm">
              <thead className="bg-slate-50">
                <tr>
                  <th className="th">Sparito</th>
                  <th className="th">Immobile</th>
                  <th className="th text-right">Prezzo iniziale → ultimo</th>
                  <th className="th text-right">€/mq</th>
                  <th className="th text-right">Giorni online</th>
                  <th className="th">Portali</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {lista.slice(0, 300).map((r) => {
                  const t = team.get(r.uid);
                  const fase = fasePipeline.get(r.uid);
                  return (
                    <tr key={r.uid} className="align-top">
                      <td className="td whitespace-nowrap" title={`Visto l'ultima volta il ${data(r.last_seen)}`}>
                        {data(r.removed_at)}
                        <div className="text-xs text-slate-400">ultima volta {data(r.last_seen)}</div>
                      </td>
                      <td className="td">
                        <div className="font-medium">
                          {r.url ? <a className="text-brand-700 hover:underline" href={r.url} target="_blank" rel="noreferrer">{r.indirizzo || r.titolo || r.uid}</a>
                            : (r.indirizzo || r.titolo || r.uid)}
                        </div>
                        <div className="text-xs text-slate-500">
                          {[r.microzona, r.comune && r.comune !== dataset.territorio ? r.comune : null, r.mq ? `${num(r.mq)} mq` : null,
                            r.locali ? `${r.locali} locali` : null, r.stato ? STATO[r.stato] ?? r.stato : null,
                            r.privato ? "privato" : r.agenzia].filter(Boolean).join(" · ")}
                        </div>
                        {r.venduto_foto && !r.confermata && (
                          <div className="mt-1">
                            <span className="chip bg-slate-700 text-white"
                              title="L'annuncio è ancora online ma l'agenzia ha messo la scritta VENDUTO sulla foto principale: data = giorno in cui il bot l'ha letta">
                              📷 VENDUTO sulla foto
                            </span>
                          </div>
                        )}
                        {r.confermata && (
                          <div className="mt-1 flex flex-wrap items-center gap-1">
                            <span className="chip bg-slate-700 text-white" title={dettaglioVenduta(r.confermata)}>
                              ✔ venduta{r.confermata.segnato_da ? ` · segnata da ${r.confermata.segnato_da.split("@")[0]}` : ""}
                            </span>
                            {r.confermata.prezzo_vendita != null && <span className="chip bg-emerald-100 text-emerald-800">venduta a {eur(r.confermata.prezzo_vendita)}</span>}
                            {r.confermata.nota && <span className="text-xs text-slate-500">{r.confermata.nota}</span>}
                          </div>
                        )}
                        {(t?.stato || fase) && (
                          <div className="mt-1 flex flex-wrap gap-1">
                            {t?.stato === "scartato" && <span className="chip bg-rose-100 text-rose-700">scartato da {t.autore}</span>}
                            {t?.stato && t.stato !== "scartato" && <span className="chip bg-slate-100 text-slate-600">valutato: {t.stato.replace("_", " ")}</span>}
                            {fase && <span className="chip bg-amber-100 text-amber-800">pipeline: {etichettaFase(fase)}</span>}
                          </div>
                        )}
                      </td>
                      <td className="td whitespace-nowrap text-right tabular-nums">
                        {r.prezzo_iniziale && r.prezzo_finale && Math.abs(r.prezzo_iniziale - r.prezzo_finale) > 1
                          ? <><span className="text-slate-400 line-through">{eur(r.prezzo_iniziale)}</span> {eur(r.prezzo_finale)}
                            <div className="text-xs text-rose-600">{pct(r.ribasso_pct)}{r.n_ribassi ? ` · ${r.n_ribassi} ribass${r.n_ribassi === 1 ? "o" : "i"}` : ""}</div></>
                          : eur(r.prezzo_finale)}
                      </td>
                      <td className="td text-right tabular-nums">{num(r.prezzo_mq_finale)}</td>
                      <td className="td text-right tabular-nums">{num(r.giorni_online)}</td>
                      <td className="td text-xs text-slate-500">{r.fonti.map((x) => FONTE[x] ?? x).join(", ")}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {lista.length > 300 && <p className="px-4 py-2 text-xs text-slate-500">Mostrati i 300 più recenti: restringi con i filtri.</p>}
            {!lista.length && <p className="px-4 py-6 text-center text-sm text-slate-500">Nessun immobile con questi filtri.</p>}
          </div>
        </>
      )}

      {controlli.length > 0 && (
        <div className="card mt-4 p-4 text-sm">
          <h2 className="font-semibold">Quando è stata riletta per intero ogni fonte</h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Un annuncio conta come sparito solo se il bot ha riletto tutta la sua fonte e non l'ha trovato. Se una fonte
            è bloccata o non viene letta da tempo, i suoi annunci restano "attivi" e qui non compaiono ancora.
          </p>
          <ul className="mt-2 grid gap-1 sm:grid-cols-2">
            {controlli.filter((c) => c.fonte !== "pvp").sort((a, b) => a.fonte.localeCompare(b.fonte)).map((c) => (
              <li key={c.fonte} className="flex justify-between gap-2">
                <span>{FONTE[c.fonte] ?? c.fonte}</span>
                <span className={`tabular-nums ${!c.ultimo_completo || c.ultimo_completo < vecchio ? "text-amber-700" : "text-slate-600"}`}>
                  {c.ultimo_completo ? data(c.ultimo_completo) : "mai completa"}
                  {c.ultimo_giro && c.ultimo_giro !== c.ultimo_completo && <span className="text-xs text-slate-400"> (ultimo tentativo {data(c.ultimo_giro)})</span>}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  );
}
