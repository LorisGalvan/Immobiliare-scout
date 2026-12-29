import { useMemo } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useFiltri } from "../lib/filtri";
import { eur, FONTE, num, pct, piano } from "../lib/format";
import { useData } from "../lib/store";
import type { Annuncio } from "../lib/types";
import { alPianoTerra, CATEGORIE, DEFAULT_CONVERSIONE, REQUISITI, separaIndizi, zonaIndustriale } from "../lib/conversione";
import { useNascondiScartati } from "../lib/scartati";
import { BottoneScartati } from "../components/Scartati";
import { AzzeraFiltri, Scostamento, Titolo, Vuoto } from "../components/ui";

type Ordine = "margine" | "scostamento" | "prezzo" | "prezzo_mq" | "recenti";

export default function Commerciali() {
  const { dataset } = useData();
  const nav = useNavigate();
  const { f, imposta, azzera, attivi } = useFiltri("commerciali", {
    categoria: "", zona: "", soglia: 0, prezzoMax: 0, soloCambioUso: false, nascondiPiccoli: true, soloTerra: true, noIndustriale: true, ordine: "margine",
  });
  const ordine = f.ordine as Ordine;
  const zona = dataset?.zone.some((z) => z.nome === f.zona) ? f.zona : "";
  const tutti = useMemo(() => (dataset?.commerciali ?? []).filter((a) => a.attivo), [dataset]);
  const categorie = useMemo(() => [...new Set(tutti.map((a) => a.categoria).filter(Boolean) as string[])].sort(), [tutti]);

  const fuoriCriterio = useMemo(() => tutti.filter((a) => (f.soloTerra && !alPianoTerra(a)) ||
    (f.noIndustriale && zonaIndustriale(a.indizi_conversione))).length, [tutti, f.soloTerra, f.noIndustriale]);
  const { filtra, quanti } = useNascondiScartati();
  const conFiltri = useMemo(() => {
    const l = tutti.filter((a) => {
      const { pro } = separaIndizi(a.indizi_conversione);
      return (!f.categoria || a.categoria === f.categoria) && (!zona || a.microzona === zona) &&
        (f.soglia === 0 || (a.scostamento_pct != null && a.scostamento_pct <= f.soglia)) &&
        (!f.prezzoMax || a.prezzo <= f.prezzoMax) &&
        (!f.soloCambioUso || pro.some((p) => p.startsWith("cambio d'uso"))) &&
        (!f.soloTerra || alPianoTerra(a)) && (!f.noIndustriale || !zonaIndustriale(a.indizi_conversione)) &&
        (!f.nascondiPiccoli || !(a.mq < DEFAULT_CONVERSIONE.mq_min_casa));
    });
    const v = (x: number | null | undefined, vuoto = 1e9) => x ?? vuoto;
    const cmp: Record<Ordine, (a: Annuncio, b: Annuncio) => number> = {
      margine: (a, b) => v(b.margine_pct, -1e9) - v(a.margine_pct, -1e9),
      scostamento: (a, b) => v(a.scostamento_pct) - v(b.scostamento_pct),
      prezzo: (a, b) => a.prezzo - b.prezzo,
      prezzo_mq: (a, b) => a.prezzo_mq - b.prezzo_mq,
      recenti: (a, b) => (b.first_seen ?? "").localeCompare(a.first_seen ?? ""),
    };
    return l.sort(cmp[ordine] ?? cmp.margine);
  }, [tutti, f, zona, ordine]);
  // gli scartati dal team escono con l'interruttore "Nascondi scartati" (uguale in tutto il sito)
  const lista = filtra(conFiltri);

  if (!dataset) return null;
  return (
    <>
      <Titolo sotto="Negozi, uffici e laboratori in vendita che si possono trasformare in casa. Non entrano nelle mediane: il loro €/mq è confrontato con le case nuove o ristrutturate della stessa microzona.">
        Negozi da convertire <span className="text-slate-400">({lista.length})</span>
      </Titolo>

      <details className="card mb-4 p-3 text-sm">
        <summary className="cursor-pointer font-medium text-slate-700">Cosa controllare prima di un cambio d'uso</summary>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-slate-600">
          {REQUISITI.map((r) => <li key={r}>{r}</li>)}
        </ul>
        <p className="mt-2 text-xs text-slate-500">
          Il margine stimato usa i lavori del frazionamento (650 €/mq), più {DEFAULT_CONVERSIONE.oneri_mq} €/mq di oneri,
          {" "}{eur(DEFAULT_CONVERSIONE.pratiche)} di pratiche e {eur(DEFAULT_CONVERSIONE.adeguamenti)} di adeguamenti: è solo un primo filtro.
          Il conto vero si fa con il Calcolo operazione 🧮 di ogni immobile.
        </p>
      </details>

      <div className="card mb-4 grid grid-cols-2 gap-3 p-3 sm:grid-cols-3 lg:grid-cols-6">
        <div>
          <label className="label">Tipo</label>
          <select className="input" value={f.categoria} onChange={(e) => imposta("categoria", e.target.value)}>
            <option value="">Tutti</option>
            {categorie.map((c) => <option key={c} value={c}>{CATEGORIE[c] ?? c}</option>)}
          </select>
        </div>
        <div>
          <label className="label">Microzona</label>
          <select className="input" value={zona} onChange={(e) => imposta("zona", e.target.value)}>
            <option value="">Tutte</option>
            {dataset.zone.map((z) => <option key={z.nome}>{z.nome}</option>)}
          </select>
        </div>
        <div>
          <label className="label">Prezzo massimo</label>
          <select className="input" value={f.prezzoMax} onChange={(e) => imposta("prezzoMax", Number(e.target.value))}>
            <option value={0}>Qualsiasi</option>
            {[50000, 80000, 100000, 150000, 200000, 300000].map((p) => <option key={p} value={p}>{eur(p)}</option>)}
          </select>
        </div>
        <div>
          <label className="label">Sotto le case nuove di almeno: <b className="text-slate-800">{f.soglia}%</b></label>
          <input type="range" min={-70} max={0} step={5} value={f.soglia} onChange={(e) => imposta("soglia", Number(e.target.value))} className="w-full accent-brand-600" />
        </div>
        <div>
          <label className="label">Ordina per</label>
          <select className="input" value={ordine} onChange={(e) => imposta("ordine", e.target.value)}>
            <option value="margine">Margine stimato</option>
            <option value="scostamento">% sotto le case nuove</option>
            <option value="prezzo">Prezzo</option>
            <option value="prezzo_mq">€/mq</option>
            <option value="recenti">Più recenti</option>
          </select>
        </div>
        <div className="flex flex-col justify-end gap-1 pb-1 text-sm">
          <label className="inline-flex items-center gap-2" title="Piano terra o rialzato. I negozi senza piano scritto restano, gli uffici senza piano no"><input type="checkbox" checked={f.soloTerra} onChange={(e) => imposta("soloTerra", e.target.checked)} />Solo piano terra</label>
          <label className="inline-flex items-center gap-2" title="Dal testo dell'annuncio e dalle aree industriali della mappa"><input type="checkbox" checked={f.noIndustriale} onChange={(e) => imposta("noIndustriale", e.target.checked)} />Fuori dalle zone industriali</label>
          <label className="inline-flex items-center gap-2"><input type="checkbox" checked={f.soloCambioUso} onChange={(e) => imposta("soloCambioUso", e.target.checked)} />Cambio d'uso citato</label>
          <label className="inline-flex items-center gap-2"><input type="checkbox" checked={f.nascondiPiccoli} onChange={(e) => imposta("nascondiPiccoli", e.target.checked)} />Nascondi sotto {DEFAULT_CONVERSIONE.mq_min_casa} mq</label>
        </div>
        <div className="col-span-2 flex flex-wrap items-center gap-2 empty:hidden sm:col-span-3 lg:col-span-6">
          {fuoriCriterio > 0 && <span className="text-xs text-slate-500">{num(fuoriCriterio)} nascosti: non al piano terra o in zona industriale</span>}
          <BottoneScartati n={quanti(conFiltri)} /><AzzeraFiltri attivi={attivi} onClick={azzera} />
        </div>
      </div>

      {!tutti.length ? (
        <Vuoto>
          Nessun negozio o ufficio ancora. Arrivano dal prossimo aggiornamento del bot: ogni mattina da Subito e dalle aste del PVP;
          Idealista e Casa.it si aggiungono con i giri a pagamento.
        </Vuoto>
      ) : !lista.length ? <Vuoto>Nessun immobile con questi filtri.</Vuoto> : (
        <div className="grid gap-3 md:grid-cols-2">
          {lista.map((a) => {
            const { pro, contro } = separaIndizi(a.indizi_conversione);
            return (
              <div key={a.uid} role="button" tabIndex={0} onClick={() => nav(`/annuncio/${encodeURIComponent(a.uid)}`)}
                onKeyDown={(e) => e.key === "Enter" && nav(`/annuncio/${encodeURIComponent(a.uid)}`)}
                className="card cursor-pointer p-4 text-left hover:border-brand-300">
                <div className="mb-1 flex items-center justify-between gap-2">
                  <span className="flex flex-wrap items-center gap-1">
                    <span className="chip bg-violet-100 text-violet-800">{CATEGORIE[a.categoria ?? ""] ?? a.categoria ?? "Commerciale"}</span>
                    {a.flags?.includes("all'asta") && <span className="chip bg-rose-100 text-rose-800">all'asta</span>}
                    {a.privato && <span className="chip bg-emerald-100 text-emerald-800">privato</span>}
                  </span>
                  <span title="€/mq rispetto alle case nuove o ristrutturate della microzona"><Scostamento v={a.scostamento_pct} /></span>
                </div>
                <div className="truncate font-medium">{a.indirizzo || a.titolo}</div>
                <div className="text-sm text-slate-500">
                  {a.microzona ?? "fuori zona"} · {num(a.mq)} mq · piano {piano(a.piano)} · {FONTE[a.source] ?? a.source}
                </div>
                <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-sm sm:grid-cols-3">
                  <div><dt className="text-xs text-slate-400">Prezzo</dt><dd className="tabular-nums">{eur(a.prezzo)}</dd></div>
                  <div><dt className="text-xs text-slate-400">€/mq</dt><dd className="tabular-nums">{num(a.prezzo_mq)}</dd></div>
                  <div><dt className="text-xs text-slate-400">Case nuove €/mq</dt><dd className="tabular-nums">{num(a.riferimento_mq)}</dd></div>
                  <div><dt className="text-xs text-slate-400">Valore da casa finita</dt><dd className="tabular-nums">{eur(a.valore_mercato)}</dd></div>
                  <div><dt className="text-xs text-slate-400">Trasformazione (stima)</dt><dd className="tabular-nums">{eur(a.costo_conversione)}</dd></div>
                  <div>
                    <dt className="text-xs text-slate-400">Margine stimato</dt>
                    <dd className={`tabular-nums font-medium ${a.margine_stimato == null ? "" : a.margine_stimato >= 0 ? "text-emerald-700" : "text-rose-600"}`}>
                      {eur(a.margine_stimato)} {a.margine_pct != null && <span className="text-xs">({pct(a.margine_pct, 0)})</span>}
                    </dd>
                  </div>
                </dl>
                {(pro.length > 0 || contro.length > 0) && (
                  <div className="mt-2 flex flex-wrap gap-1">
                    {pro.map((i) => <span key={i} className="chip bg-emerald-50 text-emerald-800">✓ {i}</span>)}
                    {contro.map((i) => <span key={i} className="chip bg-amber-50 text-amber-800">⚠ {i}</span>)}
                  </div>
                )}
                <div className="mt-2 flex items-center justify-between text-xs text-slate-500">
                  <span className="truncate">{a.base_confronto ?? ""}</span>
                  <Link to={`/operazione/${encodeURIComponent(a.uid)}`} onClick={(e) => e.stopPropagation()}
                    className="shrink-0 text-brand-600 hover:underline">🧮 Calcolo operazione</Link>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </>
  );
}
