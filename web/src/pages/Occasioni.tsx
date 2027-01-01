import { useMemo, useState } from "react";
import { useFiltri } from "../lib/filtri";
import { Link } from "react-router-dom";
import { FONTE, eur, num } from "../lib/format";
import { useData } from "../lib/store";
import ListaAnnunci from "../components/ListaAnnunci";
import { pianoAltoSenzaAscensore } from "../lib/ascensore";
import { ordineAffare, segnali } from "../lib/trattabilita";
import { useNascondiScartati } from "../lib/scartati";
import { AzzeraFiltri, Legenda, Titolo } from "../components/ui";

type Ordine = "affari" | "scostamento" | "prezzo" | "recenti" | "giorni";

export default function Occasioni() {
  const { dataset, soglia, setSoglia, pipeline } = useData();
  // restano salvati quando si cambia pagina o si ricarica (prezzi: solo cifre, es. "150000")
  const { f, imposta, azzera, attivi } = useFiltri("occasioni", {
    zona: "", fascia: "", fonte: "", nascondiPipeline: true, nascondiNoAscensore: false, soloTrattabili: false,
    ordina: "affari", testo: "", prezzoMin: "", prezzoMax: "", inserzionista: "tutti",
  });
  const { fascia, fonte, nascondiPipeline, nascondiNoAscensore, soloTrattabili, testo, prezzoMin, prezzoMax } = f;
  const ordine = f.ordina as Ordine;
  // una microzona salvata che non c'è più (es. cambiato territorio) non deve svuotare la lista
  const zona = dataset?.zone.some((z) => z.nome === f.zona) ? f.zona : "";
  const setZona = (v: string) => imposta("zona", v);
  const setFascia = (v: string) => imposta("fascia", v);
  const setFonte = (v: string) => imposta("fonte", v);
  const setNascondiPipeline = (v: boolean) => imposta("nascondiPipeline", v);
  const setNascondiNoAscensore = (v: boolean) => imposta("nascondiNoAscensore", v);
  const setOrdine = (v: Ordine) => imposta("ordina", v);
  const setTesto = (v: string) => imposta("testo", v);
  const setPrezzoMin = (v: string) => imposta("prezzoMin", v);
  const setPrezzoMax = (v: string) => imposta("prezzoMax", v);
  const [filtriAperti, setFiltriAperti] = useState(() => window.innerWidth >= 768);

  // gli scartati li toglie la lista sotto, con l'interruttore "Nascondi scartati" (uguale in tutto il sito)
  const { filtra } = useNascondiScartati();
  // gli immobili già in pipeline si seguono nella loro pagina: qui darebbero solo fastidio
  const inPipeline = useMemo(() => new Set(pipeline.map((p) => p.uid)), [pipeline]);
  const lista = useMemo(() => {
    if (!dataset) return [];
    const t = testo.trim().toLowerCase();
    const min = Number(prezzoMin) || 0;
    const max = Number(prezzoMax) || Infinity;
    const l = dataset.annunci.filter((a) =>
      a.attivo && a.scostamento_pct != null && a.scostamento_pct <= soglia &&
      (!zona || a.microzona === zona) && (!fascia || a.fascia === fascia) && (!fonte || a.source === fonte) &&
      a.prezzo >= min && a.prezzo <= max &&
      (!nascondiPipeline || !inPipeline.has(a.uid)) &&
      (!nascondiNoAscensore || pianoAltoSenzaAscensore(a) == null) &&
      (!soloTrattabili || segnali(a).length > 0) &&
      (!t || `${a.indirizzo} ${a.titolo} ${a.agenzia}`.toLowerCase().includes(t)));
    const cmp: Record<Exclude<Ordine, "affari">, (a: typeof l[0], b: typeof l[0]) => number> = {
      scostamento: (a, b) => a.scostamento_pct! - b.scostamento_pct!,
      prezzo: (a, b) => a.prezzo - b.prezzo,
      recenti: (a, b) => (b.first_seen ?? "").localeCompare(a.first_seen ?? ""),
      giorni: (a, b) => (b.giorni_online ?? 0) - (a.giorni_online ?? 0),
    };
    if (ordine in cmp) return l.sort(cmp[ordine as keyof typeof cmp]);
    // sconto più i punti di chi è più disposto a trattare (privato, fermo da mesi, ribassi ripetuti)
    const valore = new Map(l.map((a) => [a.uid, ordineAffare(a)]));
    return l.sort((a, b) => valore.get(a.uid)! - valore.get(b.uid)!);
  }, [dataset, soglia, zona, fascia, fonte, ordine, testo, prezzoMin, prezzoMax, nascondiNoAscensore, soloTrattabili, nascondiPipeline, inPipeline]);

  if (!dataset) return null;
  const fonti = [...new Set(dataset.annunci.map((a) => a.source))];
  // Mostra le cifre con i punti delle migliaia (250.000) ma tiene in memoria solo i numeri.
  const cifre = (v: string) => v.replace(/\D/g, "").replace(/^0+/, "");
  const mostra = (v: string) => (v ? num(Number(v)) : "");
  const filtroPrezzo = prezzoMin || prezzoMax
    ? ` · ${prezzoMin ? `da ${eur(Number(prezzoMin))}` : ""}${prezzoMin && prezzoMax ? " " : ""}${prezzoMax ? `fino a ${eur(Number(prezzoMax))}` : ""}`
    : "";
  return (
    <>
      <Titolo sotto="Annunci attivi con €/mq sotto la mediana della loro microzona e fascia" azioni={<Legenda />}>
        Occasioni <span className="text-slate-400">({filtra(lista).length})</span>
      </Titolo>
      <button className="btn-ghost mb-2 w-full border border-slate-200 bg-white md:hidden" onClick={() => setFiltriAperti(!filtriAperti)}>
        {filtriAperti ? "Nascondi filtri" : `Filtri · soglia ${soglia}%${filtroPrezzo}${attivi ? ` · ${attivi} attivi` : ""}`}
      </button>
      <div className={`card mb-4 grid-cols-2 gap-3 p-3 sm:grid-cols-3 lg:grid-cols-9 ${filtriAperti ? "grid" : "hidden md:grid"}`}>
        <div className="col-span-2 sm:col-span-3 lg:col-span-2">
          <label className="label">Soglia scostamento: <b className="text-slate-800">{soglia}%</b></label>
          <input type="range" min={-40} max={0} step={1} value={soglia} onChange={(e) => setSoglia(Number(e.target.value))} className="w-full accent-brand-600" />
        </div>
        <div>
          <label className="label">Microzona</label>
          <select className="input" value={zona} onChange={(e) => setZona(e.target.value)}>
            <option value="">Tutte</option>
            {dataset.zone.map((z) => <option key={z.nome}>{z.nome}</option>)}
          </select>
        </div>
        <div>
          <label className="label">Fascia mq</label>
          <select className="input" value={fascia} onChange={(e) => setFascia(e.target.value)}>
            <option value="">Tutte</option>
            {dataset.fasce.map((f) => <option key={f}>{f}</option>)}
          </select>
        </div>
        <div>
          <label className="label">Fonte</label>
          <select className="input" value={fonte} onChange={(e) => setFonte(e.target.value)}>
            <option value="">Tutte</option>
            {fonti.map((f) => <option key={f} value={f}>{FONTE[f] ?? f}</option>)}
          </select>
        </div>
        <div className="col-span-2 sm:col-span-1 lg:col-span-2">
          <label className="label">Prezzo €</label>
          <div className="flex items-center gap-1">
            <input className="input min-w-0" inputMode="numeric" placeholder="da" aria-label="Prezzo minimo"
              value={mostra(prezzoMin)} onChange={(e) => setPrezzoMin(cifre(e.target.value))} />
            <span className="text-slate-400">–</span>
            <input className="input min-w-0" inputMode="numeric" placeholder="a" aria-label="Prezzo massimo"
              value={mostra(prezzoMax)} onChange={(e) => setPrezzoMax(cifre(e.target.value))} />
          </div>
        </div>
        <div>
          <label className="label">Ordina per</label>
          <select className="input" value={ordine} onChange={(e) => setOrdine(e.target.value as Ordine)}>
            <option value="affari">Sconto e trattabilità</option>
            <option value="scostamento">Solo scostamento</option>
            <option value="prezzo">Prezzo</option>
            <option value="recenti">Più recenti</option>
            <option value="giorni">Più giorni online</option>
          </select>
        </div>
        <div>
          <label className="label">Cerca</label>
          <input className="input" placeholder="via, agenzia…" value={testo} onChange={(e) => setTesto(e.target.value)} />
        </div>
        <div className="col-span-2 flex flex-wrap items-center gap-4 text-sm sm:col-span-3 lg:col-span-9">
          {[[0, 100000], [100000, 200000], [200000, 300000], [300000, 0]].map(([da, a]) => {
            const attivo = prezzoMin === (da ? String(da) : "") && prezzoMax === (a ? String(a) : "");
            return (
              <button key={`${da}-${a}`} type="button"
                className={`chip border ${attivo ? "border-brand-600 bg-brand-600 text-white" : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"}`}
                onClick={() => { setPrezzoMin(attivo || !da ? "" : String(da)); setPrezzoMax(attivo || !a ? "" : String(a)); }}>
                {!da ? `fino a ${num(a / 1000)}k` : !a ? `oltre ${num(da / 1000)}k` : `${num(da / 1000)}–${num(a / 1000)}k`}
              </button>
            );
          })}
          {(prezzoMin || prezzoMax) && (
            <button type="button" className="text-brand-600 hover:underline" onClick={() => { setPrezzoMin(""); setPrezzoMax(""); }}>Togli filtro prezzo</button>
          )}
          <label className="inline-flex items-center gap-2" title="Gli immobili segnati Interessante si seguono nella pagina Pipeline">
            <input type="checkbox" checked={nascondiPipeline} onChange={(e) => setNascondiPipeline(e.target.checked)} />Nascondi quelli in Pipeline
            {pipeline.length > 0 && <Link className="text-brand-600 hover:underline" to="/pipeline">({pipeline.length})</Link>}
          </label>
          <label className="inline-flex items-center gap-2" title="Dal 3° piano in su senza ascensore, o con ascensore non indicato">
            <input type="checkbox" checked={nascondiNoAscensore} onChange={(e) => setNascondiNoAscensore(e.target.checked)} />Nascondi piani alti senza ascensore
          </label>
          <label className="inline-flex items-center gap-2" title="Privati, annunci online da almeno 3 mesi, ribassati, o che aprono alla trattativa nel testo">
            <input type="checkbox" checked={soloTrattabili} onChange={(e) => imposta("soloTrattabili", e.target.checked)} />Solo chi può trattare
          </label>
          <AzzeraFiltri attivi={attivi} onClick={azzera} className="ml-auto" />
        </div>
      </div>
      <ListaAnnunci annunci={lista} vuoto="Nessun annuncio con questi filtri."
        inserzionista={f.inserzionista} onInserzionista={(v) => imposta("inserzionista", v)} />
    </>
  );
}
