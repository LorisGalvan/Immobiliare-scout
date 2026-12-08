import { useMemo } from "react";
import { useFiltri } from "../lib/filtri";
import { useNavigate } from "react-router-dom";
import { data, eur, FONTE, num } from "../lib/format";
import { useData } from "../lib/store";
import type { Annuncio } from "../lib/types";
import { AzzeraFiltri, Scostamento, Titolo, Vuoto } from "../components/ui";

type Ordine = "scostamento" | "minima" | "data" | "prezzo";

// diritti con cui l'immobile non diventa davvero nostro (regola di Loris: solo piena proprietà 1/1)
const NON_PIENA = /nuda|usufrutto|abitazione|superficie/i;
const nonPiena = (a: Annuncio) => NON_PIENA.test(a.diritto ?? "");
const quota = (a: Annuncio) => (a.diritto ?? "").startsWith("quota");
/** diritto: "no_nuda" (di base) nasconde nuda proprietà, usufrutto e simili; "no_quote" anche le quote
 *  parziali (1/2, 1/4...); "piena" lascia solo la piena proprietà certa; "" mostra tutto */
const passaDiritto = (a: Annuncio, d: string) =>
  d === "piena" ? a.diritto === "piena proprietà"
    : d === "no_quote" ? !nonPiena(a) && !quota(a)
      : d === "no_nuda" ? !nonPiena(a) : true;

const TIPO: Record<string, { label: string; cls: string }> = {
  asta: { label: "Asta", cls: "bg-rose-100 text-rose-800" },
  possibile_asta: { label: "Da verificare", cls: "bg-amber-100 text-amber-800" },
};

export default function Aste() {
  const { dataset } = useData();
  const nav = useNavigate();
  // restano salvati quando si cambia pagina o si ricarica
  const { f, imposta, azzera, attivi } = useFiltri("aste", {
    tipo: "", zona: "", soglia: 0, soloFuture: true, ordine: "scostamento", diritto: "no_nuda",
  });
  const { tipo, soglia, soloFuture, diritto } = f;
  const ordine = f.ordine as Ordine;
  const zona = dataset?.zone.some((z) => z.nome === f.zona) ? f.zona : "";
  const setTipo = (v: string) => imposta("tipo", v);
  const setZona = (v: string) => imposta("zona", v);
  const setSoglia = (v: number) => imposta("soglia", v);
  const setSoloFuture = (v: boolean) => imposta("soloFuture", v);
  const setOrdine = (v: Ordine) => imposta("ordine", v);
  const setDiritto = (v: string) => imposta("diritto", v);
  const oggi = new Date().toISOString().slice(0, 10);

  const lista = useMemo(() => {
    if (!dataset) return [];
    const l = dataset.aste.filter((a) =>
      a.attivo && (!tipo || a.tipo_vendita === tipo) && (!zona || a.microzona === zona) &&
      (soglia === 0 || (a.scostamento_pct != null && a.scostamento_pct <= soglia)) &&
      (!soloFuture || !a.data_asta || a.data_asta >= oggi) &&
      passaDiritto(a, diritto));
    const v = (x: number | null | undefined) => x ?? 1e9;
    const cmp: Record<Ordine, (a: Annuncio, b: Annuncio) => number> = {
      scostamento: (a, b) => v(a.scostamento_pct) - v(b.scostamento_pct),
      minima: (a, b) => v(a.scostamento_minima_pct ?? a.scostamento_pct) - v(b.scostamento_minima_pct ?? b.scostamento_pct),
      data: (a, b) => (a.data_asta ?? "9999").localeCompare(b.data_asta ?? "9999"),
      prezzo: (a, b) => a.prezzo - b.prezzo,
    };
    return l.sort(cmp[ordine] ?? cmp.scostamento);
  }, [dataset, tipo, zona, soglia, soloFuture, ordine, oggi, diritto]);
  const nascoste = useMemo(() => dataset && diritto
    ? dataset.aste.filter((a) => a.attivo && !passaDiritto(a, diritto) && (!soloFuture || !a.data_asta || a.data_asta >= oggi)).length : 0,
  [dataset, diritto, soloFuture, oggi]);

  if (!dataset) return null;
  return (
    <>
      <Titolo sotto="Dal Portale delle Vendite Pubbliche e dal testo degli annunci. Non entrano nelle mediane: sono confrontate con il mercato libero della loro microzona e fascia.">
        Aste <span className="text-slate-400">({lista.length})</span>
      </Titolo>
      <div className="card mb-4 grid grid-cols-2 gap-3 p-3 sm:grid-cols-3 lg:grid-cols-6">
        <div>
          <label className="label">Tipo</label>
          <select className="input" value={tipo} onChange={(e) => setTipo(e.target.value)}>
            <option value="">Tutte</option>
            <option value="asta">Asta certa</option>
            <option value="possibile_asta">Da verificare</option>
          </select>
        </div>
        <div>
          <label className="label">Microzona</label>
          <select className="input" value={zona} onChange={(e) => setZona(e.target.value)}>
            <option value="">Tutte</option>
            {dataset.zone.map((z) => <option key={z.nome}>{z.nome}</option>)}
          </select>
        </div>
        <div>
          <label className="label">Sotto mercato di almeno: <b className="text-slate-800">{soglia}%</b></label>
          <input type="range" min={-60} max={0} step={5} value={soglia} onChange={(e) => setSoglia(Number(e.target.value))} className="w-full accent-brand-600" />
        </div>
        <div>
          <label className="label">Ordina per</label>
          <select className="input" value={ordine} onChange={(e) => setOrdine(e.target.value as Ordine)}>
            <option value="scostamento">% vs mercato</option>
            <option value="minima">% offerta minima</option>
            <option value="data">Data asta</option>
            <option value="prezzo">Prezzo</option>
          </select>
        </div>
        <div>
          <label className="label">Diritto venduto</label>
          <select className="input" value={diritto} onChange={(e) => setDiritto(e.target.value)}>
            <option value="no_nuda">No nuda prop. / usufrutto</option>
            <option value="no_quote">No nuda prop. / usufrutto / quote</option>
            <option value="piena">Solo piena proprietà</option>
            <option value="">Tutte</option>
          </select>
          {nascoste > 0 && <div className="mt-1 text-xs text-slate-400">{nascoste} nascoste per il diritto</div>}
        </div>
        <label className="inline-flex items-center gap-2 self-end pb-2 text-sm">
          <input type="checkbox" checked={soloFuture} onChange={(e) => setSoloFuture(e.target.checked)} />Nascondi aste passate
        </label>
        <div className="col-span-2 sm:col-span-3 lg:col-span-6 empty:hidden"><AzzeraFiltri attivi={attivi} onClick={azzera} /></div>
      </div>
      {!lista.length ? <Vuoto>Nessuna asta con questi filtri.</Vuoto> : (
        <div className="grid gap-3 md:grid-cols-2">
          {lista.map((a) => (
            <button key={a.uid} onClick={() => nav(`/annuncio/${encodeURIComponent(a.uid)}`)}
              className="card p-4 text-left hover:border-brand-300">
              <div className="mb-1 flex items-center justify-between gap-2">
                <span className={`chip ${TIPO[a.tipo_vendita ?? ""]?.cls ?? "bg-slate-100"}`}>{TIPO[a.tipo_vendita ?? ""]?.label ?? "Asta"}</span>
                <Scostamento v={a.scostamento_pct} />
              </div>
              <div className="truncate font-medium">{a.indirizzo || a.titolo}</div>
              <div className="text-sm text-slate-500">
                {a.microzona ?? "fuori zona"} · {num(a.mq)} mq · {FONTE[a.source] ?? a.source}
              </div>
              <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-sm sm:grid-cols-3">
                <div><dt className="text-xs text-slate-400">Prezzo annuncio</dt><dd className="tabular-nums">{eur(a.prezzo)}</dd></div>
                <div><dt className="text-xs text-slate-400">Valore di mercato</dt><dd className="tabular-nums">{eur(a.valore_mercato)}</dd></div>
                <div><dt className="text-xs text-slate-400">Data asta</dt><dd>{data(a.data_asta)}</dd></div>
                <div><dt className="text-xs text-slate-400">Prezzo base</dt><dd className="tabular-nums">{eur(a.prezzo_base)}</dd></div>
                <div>
                  <dt className="text-xs text-slate-400">Offerta minima</dt>
                  <dd className="tabular-nums">{eur(a.offerta_minima)} {a.scostamento_minima_pct != null && <Scostamento v={a.scostamento_minima_pct} />}</dd>
                </div>
                <div><dt className="text-xs text-slate-400">Confronto</dt><dd className="truncate text-slate-600">{a.base_confronto ?? "–"}</dd></div>
              </dl>
              <div className="mt-2 flex flex-wrap gap-1">
                {a.diritto && <span className={`chip ${a.diritto === "piena proprietà" ? "bg-emerald-100 text-emerald-800" : "bg-rose-100 text-rose-800"}`}>{a.diritto}</span>}
                {a.occupazione && <span className={`chip ${a.occupazione === "libero" ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-800"}`}>{a.occupazione}</span>}
                {!!a.doppioni?.length && <span className="chip bg-sky-100 text-sky-800">stesso lotto in {a.doppioni.length + 1} annunci</span>}
              </div>
              {!!a.indizi_vendita?.length && (
                <div className="mt-2 flex flex-wrap gap-1">
                  {a.indizi_vendita.slice(0, 5).map((i) => <span key={i} className="chip bg-slate-100 text-slate-600">{i}</span>)}
                </div>
              )}
            </button>
          ))}
        </div>
      )}
    </>
  );
}
