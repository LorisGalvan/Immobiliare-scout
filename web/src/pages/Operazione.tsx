import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { cancellaOperazione, operazione as caricaOperazione, salvaOperazione } from "../lib/data";
import { dataOra, eur, num } from "../lib/format";
import {
  allinea, calcola, DEFAULT, impostaRegistro, mqUnita, parametriIniziali, riferimentoRivendita, unisci,
  type Parametri, type Riferimento, type Scenario,
} from "../lib/operazione";
import { useAuth, useData } from "../lib/store";
import { ICONE, Icona, Vuoto } from "../components/ui";
import { conVociCambioUso, DEFAULT_CONVERSIONE, PREFISSO_VOCI, REQUISITI, vociCambioUso, type CostiConversione } from "../lib/conversione";

/** Campo numerico: vuoto = valore automatico (mostrato in grigio). */
function Num({ label, value, onChange, auto, suffisso, aiuto, step = 1, min = 0 }: {
  label: string; value: number | null; onChange: (v: number | null) => void; auto?: number | null;
  suffisso?: string; aiuto?: React.ReactNode; step?: number; min?: number;
}) {
  return (
    <label className="block">
      <span className="label">{label}</span>
      <div className="relative">
        <input type="number" inputMode="decimal" step={step} min={min} className="input pr-12 tabular-nums"
          value={value ?? ""} placeholder={auto != null ? num(auto) : "–"}
          onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))} />
        {suffisso && <span className="pointer-events-none absolute inset-y-0 right-3 flex items-center text-xs text-slate-400">{suffisso}</span>}
      </div>
      {aiuto && <span className="mt-0.5 block text-xs text-slate-500">{aiuto}</span>}
    </label>
  );
}

function Sezione({ titolo, sotto, children, className = "" }: { titolo: string; sotto?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <div className={`card p-4 ${className}`}>
      <h2 className="font-semibold">{titolo}</h2>
      {sotto && <p className="mb-3 mt-0.5 text-xs text-slate-500">{sotto}</p>}
      <div className={sotto ? "" : "mt-3"}>{children}</div>
    </div>
  );
}

/** Negozio/ufficio da trasformare in casa: costi del cambio d'uso (finiscono negli "Extra a corpo") e requisiti. */
function CambioUso({ mq, extra, onExtra }: { mq: number | null; extra: { voce: string; importo: number }[]; onExtra: (e: { voce: string; importo: number }[]) => void }) {
  const [c, setC] = useState<CostiConversione>(DEFAULT_CONVERSIONE);
  const dentro = extra.filter((e) => e.voce.startsWith(PREFISSO_VOCI));
  const totale = dentro.reduce((s, e) => s + e.importo, 0);
  const nuove = vociCambioUso(mq, c);
  return (
    <Sezione titolo="Cambio di destinazione d'uso" sotto="Costi in più per trasformare il locale commerciale in casa. Vanno negli Extra a corpo, dove puoi correggerli.">
      <div className="grid grid-cols-3 gap-3">
        <Num label="Oneri comunali" suffisso="€/mq" step={5} value={c.oneri_mq} onChange={(v) => setC({ ...c, oneri_mq: v ?? 0 })} aiuto="chiedi in Comune" />
        <Num label="Progetto e pratiche" suffisso="€" step={500} value={c.pratiche} onChange={(v) => setC({ ...c, pratiche: v ?? 0 })} aiuto="permesso, agibilità, catasto" />
        <Num label="Adeguamenti" suffisso="€" step={500} value={c.adeguamenti} onChange={(v) => setC({ ...c, adeguamenti: v ?? 0 })} aiuto="finestre, altezze" />
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2 text-sm">
        <button type="button" className="btn border border-brand-600 bg-white px-3 py-1 text-brand-700 hover:bg-brand-50"
          onClick={() => onExtra(conVociCambioUso(extra, nuove))}>
          {dentro.length ? "Aggiorna i costi" : "Aggiungi ai costi"} ({eur(nuove.reduce((s, v) => s + v.importo, 0))})
        </button>
        {dentro.length > 0 && <>
          <span className="text-slate-500">nel conto ora: {eur(totale)}</span>
          <button type="button" className="text-xs text-rose-600 hover:underline" onClick={() => onExtra(conVociCambioUso(extra, []))}>togli</button>
        </>}
      </div>
      <details className="mt-3 text-sm">
        <summary className="cursor-pointer text-slate-700">Requisiti da controllare</summary>
        <ul className="mt-1 list-disc space-y-1 pl-5 text-xs text-slate-600">{REQUISITI.map((r) => <li key={r}>{r}</li>)}</ul>
      </details>
    </Sezione>
  );
}

const colore = (v: number | null) => (v == null ? "text-slate-400" : v >= 0 ? "text-emerald-700" : "text-rose-600");
const perc = (v: number | null) => (v == null ? "–" : `${v.toFixed(1).replace(".", ",")}%`);

function Risultato({ s, titolo, vince, obiettivo, prezzo }: { s: Scenario; titolo: string; vince: boolean; obiettivo: number; prezzo: number | null }) {
  const sotto = s.roi_pct != null && s.roi_pct < obiettivo;
  return (
    <div className={`card relative p-4 ${vince ? "border-2 border-emerald-400 bg-emerald-50/40" : ""}`}>
      {vince && <span className="chip absolute right-3 top-3 bg-emerald-600 text-white">conviene</span>}
      <div className="text-xs font-medium uppercase tracking-wide text-slate-500">{titolo}</div>
      <div className={`mt-1 text-3xl font-semibold tabular-nums ${colore(s.margine)}`}>{eur(s.margine)}</div>
      <div className="text-xs text-slate-500">margine netto</div>
      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
        <div><dt className="text-xs text-slate-500">ROI</dt><dd className={`font-semibold tabular-nums ${sotto ? "text-amber-700" : ""}`}>{perc(s.roi_pct)}</dd></div>
        <div><dt className="text-xs text-slate-500">ROI annuo</dt><dd className="font-semibold tabular-nums">{perc(s.roi_annuo_pct)}</dd></div>
        <div><dt className="text-xs text-slate-500">Ricavo vendita</dt><dd className="font-medium tabular-nums">{eur(s.ricavo)}</dd></div>
        <div><dt className="text-xs text-slate-500">Investimento</dt><dd className="font-medium tabular-nums">{eur(s.investimento)}</dd></div>
      </dl>
      <div className="mt-3 rounded-lg bg-white/80 px-3 py-2 text-sm ring-1 ring-slate-200">
        <span className="text-slate-500">Offerta massima per il {obiettivo}%: </span>
        <b className="tabular-nums">{eur(s.prezzo_max)}</b>
        {s.prezzo_max != null && prezzo != null && (
          <span className={`ml-1 text-xs ${s.prezzo_max >= prezzo ? "text-emerald-700" : "text-rose-600"}`}>
            ({s.prezzo_max >= prezzo ? "sopra" : "sotto"} il prezzo di {Math.abs(Math.round((s.prezzo_max / prezzo - 1) * 100))}%)
          </span>
        )}
      </div>
      {s.mancano.length > 0 && <p className="mt-2 text-xs text-amber-700">Manca: {s.mancano.join(", ")}.</p>}
    </div>
  );
}

export default function Operazione() {
  const { uid = "" } = useParams();
  const nav = useNavigate();
  const { tutto: dataset, pipeline } = useData();
  const { utente } = useAuth();
  const a = dataset?.annunci.find((x) => x.uid === uid) ?? dataset?.aste.find((x) => x.uid === uid) ??
    dataset?.commerciali?.find((x) => x.uid === uid);
  const voce = pipeline.find((p) => p.uid === uid);
  const fr = dataset?.frazionabili.find((x) => x.uid === uid);
  const info = {
    indirizzo: a?.indirizzo ?? voce?.scheda.indirizzo ?? a?.titolo ?? voce?.scheda.titolo ?? uid,
    microzona: a?.microzona ?? voce?.scheda.microzona ?? null,
    prezzo: a?.prezzo ?? voce?.scheda.prezzo ?? null,
    mq: a?.mq ?? voce?.scheda.mq ?? null,
    privato: a?.privato ?? voce?.scheda.privato ?? null,
    territorio: a?.territorio ?? voce?.territorio ?? null,
  };

  const commerciale = a?.tipo_vendita === "commerciale";
  const base = useMemo(
    () => {
      const b = parametriIniziali({ prezzo: info.prezzo, mq: info.mq, privato: info.privato, n_unita: fr?.n_unita });
      // negozio/ufficio: i costi del cambio d'uso sono già nel conto (si possono togliere)
      return commerciale ? { ...b, extra: vociCambioUso(info.mq) } : b;
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [uid, info.prezzo, info.mq, info.privato, fr?.n_unita, commerciale],
  );
  const [p, setP] = useState<Parametri>(base);
  const [caricato, setCaricato] = useState(false);
  const [stato, setStato] = useState<{ msg: string; errore?: boolean } | null>(null);
  const modificato = useRef(false);

  useEffect(() => {
    let vivo = true;
    setCaricato(false); modificato.current = false;
    caricaOperazione(uid)
      .then((o) => {
        if (!vivo) return;
        setP(unisci(base, o?.parametri));
        setStato(o ? { msg: `Salvato ${dataOra(o.aggiornato)}${o.aggiornato_da ? ` da ${o.aggiornato_da.split("@")[0]}` : ""}` } : null);
      })
      .catch((e) => {
        if (!vivo) return;
        setP(base);
        setStato({ msg: `I calcoli non si possono salvare finché non c'è la tabella "operazioni" (migrazione 007): ${String(e.message ?? e)}`, errore: true });
      })
      .finally(() => vivo && setCaricato(true));
    return () => { vivo = false; };
  }, [uid, base]);

  // salvataggio automatico, un attimo dopo l'ultima modifica
  useEffect(() => {
    if (!caricato || !modificato.current || !utente) return;
    const t = setTimeout(() => {
      salvaOperazione(uid, info.territorio, p, utente.email)
        .then(() => setStato({ msg: `Salvato ${dataOra(new Date().toISOString())}` }))
        .catch((e) => setStato({ msg: `Non salvato: ${String(e.message ?? e)}`, errore: true }));
    }, 800);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p]);

  const set = <K extends keyof Parametri>(k: K, v: Parametri[K]) => { modificato.current = true; setP((x) => ({ ...x, [k]: v })); };
  const setN = (k: keyof Parametri, fallback: number) => (v: number | null) => set(k, (v ?? fallback) as never);

  const righe = useMemo(() => dataset?.annunci ?? [], [dataset]);
  const mqs = mqUnita(p);
  const rifIntero: Riferimento = useMemo(() => riferimentoRivendita(righe, info.microzona, p.mq), [righe, info.microzona, p.mq]);
  const rifUnita: Riferimento[] = useMemo(
    () => mqs.map((m) => riferimentoRivendita(righe, info.microzona, m)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [righe, info.microzona, mqs.join("|")],
  );
  const r = calcola(p, { intero: rifIntero.eur_mq, unita: rifUnita.map((x) => x.eur_mq) });
  const vince = r.intero.margine != null && r.frazionato.margine != null
    ? (r.frazionato.margine > r.intero.margine ? "frazionato" : "intero") : null;
  const diff = vince ? r.frazionato.margine! - r.intero.margine! : null;
  const costiFraz = r.frazionato.costi_totali != null && r.intero.costi_totali != null ? r.frazionato.costi_totali - r.intero.costi_totali : null;

  if (!dataset) return null;
  if (!a && !voce) return <Vuoto>Immobile non trovato: apri il calcolo da un annuncio o dalla Pipeline.</Vuoto>;

  const voci = [...new Set([...r.frazionato.costi, ...r.intero.costi].map((c) => c.voce))];
  const importo = (s: Scenario, v: string) => s.costi.find((c) => c.voce === v)?.importo;

  return (
    <>
      <button onClick={() => nav(-1)} className="mb-2 inline-flex items-center text-sm text-slate-500 hover:text-slate-800"><Icona d={ICONE.indietro} className="h-4 w-4" />Indietro</button>
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold sm:text-2xl">Calcolo operazione</h1>
          <p className="text-sm text-slate-500">
            {a ? <Link className="text-brand-600 hover:underline" to={`/annuncio/${encodeURIComponent(uid)}`}>{info.indirizzo}</Link> : info.indirizzo}
            {" · "}{info.microzona ?? "fuori zona"} · {num(info.mq)} mq · {eur(info.prezzo)}
          </p>
        </div>
        <div className="flex items-center gap-2 text-xs">
          {stato && <span className={stato.errore ? "max-w-md text-rose-600" : "text-slate-500"}>{stato.msg}</span>}
          <button className="btn-ghost border border-slate-200 px-2 py-1 text-xs" title="Torna ai valori di partenza e cancella quelli salvati"
            onClick={() => { if (!window.confirm("Rimettere tutti i valori di partenza?")) return; modificato.current = false; setP(base); setStato(null); cancellaOperazione(uid).catch(() => {}); }}>
            Valori di partenza
          </button>
        </div>
      </div>

      <div className="grid gap-3 md:grid-cols-2">
        <Risultato s={r.intero} titolo="Vendo intero" vince={vince === "intero"} obiettivo={p.margine_obiettivo_pct} prezzo={p.prezzo} />
        <Risultato s={r.frazionato} titolo={`Frazionato in ${p.unita.length} unità`} vince={vince === "frazionato"} obiettivo={p.margine_obiettivo_pct} prezzo={p.prezzo} />
      </div>
      {diff != null && (
        <p className="mt-2 text-sm text-slate-600">
          Il frazionamento costa <b>{eur(costiFraz)}</b> in più e rende <b className={colore(diff)}>{eur(Math.abs(diff))} {diff >= 0 ? "in più" : "in meno"}</b> di margine
          rispetto a vendere intero.
        </p>
      )}

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <div className="grid gap-4 md:grid-cols-2">
            <Sezione titolo="Acquisto">
              <div className="grid grid-cols-2 gap-3">
                <Num label="Prezzo d'offerta" suffisso="€" step={1000} value={p.prezzo} onChange={(v) => set("prezzo", v)} auto={info.prezzo}
                  aiuto={info.prezzo != null && p.prezzo != null && p.prezzo !== info.prezzo ? `richiesto ${eur(info.prezzo)} (${Math.round((p.prezzo / info.prezzo - 1) * 100)}%)` : "richiesto dal portale"} />
                <Num label="Superficie" suffisso="mq" value={p.mq} onChange={(v) => set("mq", v)} auto={info.mq} />
                <Num label="Rendita catastale" suffisso="€" value={p.rendita_catastale} onChange={(v) => set("rendita_catastale", v)}
                  aiuto={<label className="inline-flex items-center gap-1"><input type="checkbox" checked={p.prima_casa} onChange={(e) => set("prima_casa", e.target.checked)} />prima casa</label>} />
                {p.rendita_catastale ? (
                  <div><span className="label">Imposta di registro</span><div className="py-2 text-sm font-medium tabular-nums">{eur(impostaRegistro(p, p.prezzo ?? 0))}</div>
                    <span className="block text-xs text-slate-500">{p.prima_casa ? "2% di rendita × 115,5" : "9% di rendita × 126"}, + 100 € fisse</span></div>
                ) : (
                  <Num label="Imposta di registro" suffisso="%" step={0.5} value={p.imposte_pct} onChange={setN("imposte_pct", DEFAULT.imposte_pct)} aiuto="sul prezzo, se non sai la rendita" />
                )}
                <Num label="Notaio e tasse fisse" suffisso="€" step={100} value={p.notaio} onChange={setN("notaio", 0)} aiuto="Tombetta 2022: 4.780" />
                <Num label="Agenzia acquisto" suffisso="%" step={0.5} value={p.agenzia_acquisto_pct} onChange={setN("agenzia_acquisto_pct", 0)} aiuto={info.privato ? "privato: 0" : undefined} />
              </div>
            </Sezione>

            <Sezione titolo="Ristrutturazione" sotto="Sulla superficie intera, vale per entrambi gli scenari.">
              <Num label="Lavori" suffisso="€/mq" step={10} value={p.lavori_mq} onChange={setN("lavori_mq", DEFAULT.lavori_mq)}
                aiuto={<>{num((p.mq ?? 0) * p.lavori_mq)} € in tutto · {[370, 500, 650].map((v) => (
                  <button key={v} type="button" className={`chip mr-1 border ${p.lavori_mq === v ? "border-brand-600 bg-brand-600 text-white" : "border-slate-200 bg-white text-slate-600"}`}
                    onClick={() => set("lavori_mq", v)} title={v === 650 ? "valore usato dal bot" : v === 370 ? "via Tombetta 2022: 298 €/mq, + circa 25% di aumento prezzi" : undefined}>{v}</button>
                ))}</>} />
              <div className="mt-3 grid grid-cols-2 gap-3">
                <Num label="Tecnico / DL" suffisso="%" value={p.tecnico_pct} onChange={setN("tecnico_pct", 0)} aiuto="sul totale lavori" />
                <Num label="Imprevisti" suffisso="%" value={p.imprevisti_pct} onChange={setN("imprevisti_pct", 0)} aiuto="sul totale lavori" />
                <Num label="Home staging" suffisso="€/u" step={500} value={p.home_staging} onChange={setN("home_staging", 0)} aiuto="per unità in vendita" />
              </div>
              <div className="mt-3">
                <span className="label">Extra a corpo</span>
                {p.extra.map((e, i) => (
                  <div key={i} className="mb-1.5 flex gap-1.5">
                    <input className="input flex-1" placeholder="es. serramenti, tetto, caldaia…" value={e.voce}
                      onChange={(ev) => set("extra", p.extra.map((x, j) => (j === i ? { ...x, voce: ev.target.value } : x)))} />
                    <input type="number" step={500} className="input w-28 tabular-nums" placeholder="€" value={e.importo || ""}
                      onChange={(ev) => set("extra", p.extra.map((x, j) => (j === i ? { ...x, importo: Number(ev.target.value) || 0 } : x)))} />
                    <button className="btn-ghost px-2" title="Togli" onClick={() => set("extra", p.extra.filter((_, j) => j !== i))}>×</button>
                  </div>
                ))}
                <button className="text-xs text-brand-600 hover:underline" onClick={() => set("extra", [...p.extra, { voce: "", importo: 0 }])}>+ aggiungi voce</button>
              </div>
            </Sezione>
          </div>

          {commerciale && <CambioUso mq={p.mq} extra={p.extra} onExtra={(e) => set("extra", e)} />}

          <Sezione titolo="Frazionamento" sotto="Costi in più rispetto a vendere intero. Impianti, bagni e cucine contano solo le unità in più (la prima c'è già); le pratiche valgono per ogni unità.">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Num label="Unità" value={p.unita.length} min={2} onChange={(v) => { modificato.current = true; setP((x) => ({ ...x, n_unita: v ?? 2, unita: allinea(x.unita, v ?? 2) })); }}
                aiuto={fr ? `il bot ne vede ${fr.n_unita}` : "da 2 a 8"} />
              <Num label="Superficie persa" suffisso="%" value={p.perdita_superficie_pct} onChange={setN("perdita_superficie_pct", 0)} aiuto="muri, ingressi" />
              <Num label="Impianti e contatori" suffisso="€/u" step={500} value={p.impianti_unita} onChange={setN("impianti_unita", 0)} aiuto="luce, gas, acqua, caldaia" />
              <Num label="Bagno in più" suffisso="€/u" step={500} value={p.bagno_unita} onChange={setN("bagno_unita", 0)} />
              <Num label="Cucina in più" suffisso="€/u" step={500} value={p.cucina_unita} onChange={setN("cucina_unita", 0)} />
              <Num label="Pratiche e oneri" suffisso="€/u" step={500} value={p.pratiche_unita} onChange={setN("pratiche_unita", 0)} aiuto="SCIA, catasto, oneri" />
              <Num label="Tramezzi, ingressi" suffisso="€" step={500} value={p.opere_frazionamento} onChange={setN("opere_frazionamento", 0)} aiuto="a corpo" />
            </div>
            <div className="mt-4 overflow-x-auto">
              <table className="w-full">
                <thead><tr className="border-b border-slate-200"><th className="th">Unità</th><th className="th">mq</th><th className="th">Vendita €/mq</th><th className="th text-right">Valore</th><th className="th">Mediana usata</th></tr></thead>
                <tbody>
                  {p.unita.map((u, i) => (
                    <tr key={i} className="border-b border-slate-100">
                      <td className="td font-medium">{i + 1}</td>
                      <td className="td w-28"><input type="number" className="input py-1 tabular-nums" placeholder={num(mqs[i])} value={u.mq ?? ""}
                        onChange={(e) => set("unita", p.unita.map((x, j) => (j === i ? { ...x, mq: e.target.value === "" ? null : Number(e.target.value) } : x)))} /></td>
                      <td className="td w-32"><input type="number" step={50} className="input py-1 tabular-nums" placeholder={num(rifUnita[i]?.eur_mq)} value={u.eur_mq ?? ""}
                        onChange={(e) => set("unita", p.unita.map((x, j) => (j === i ? { ...x, eur_mq: e.target.value === "" ? null : Number(e.target.value) } : x)))} /></td>
                      <td className="td text-right tabular-nums">{eur(r.frazionato.dettaglio_ricavo[i]?.valore)}</td>
                      <td className="td whitespace-normal text-xs text-slate-500">{u.eur_mq != null ? "scritto da te" : `${rifUnita[i]?.base}${rifUnita[i]?.n ? ` (${rifUnita[i].n} annunci)` : ""}`}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="mt-1 text-xs text-slate-500">Campi vuoti = automatico (in grigio): mq divisi in parti uguali, €/mq dalla mediana degli annunci nuovo/ottimo della microzona.</p>
            </div>
          </Sezione>

          <div className="grid gap-4 md:grid-cols-2">
            <Sezione titolo="Rivendita intero">
              <Num label="Vendita da ristrutturato" suffisso="€/mq" step={50} value={p.eur_mq_intero} onChange={(v) => set("eur_mq_intero", v)} auto={rifIntero.eur_mq}
                aiuto={p.eur_mq_intero != null ? "scritto da te" : `${rifIntero.base}${rifIntero.n ? ` (${rifIntero.n} annunci)` : ""}`} />
              <div className="mt-3"><Num label="Agenzia in vendita" suffisso="%" step={0.5} value={p.vendita_pct} onChange={setN("vendita_pct", 0)} aiuto="anche per le unità" /></div>
            </Sezione>
            <Sezione titolo="Tempi, denaro e tasse">
              <div className="grid grid-cols-2 gap-3">
                <Num label="Durata" suffisso="mesi" value={p.mesi} min={1} onChange={setN("mesi", DEFAULT.mesi)} aiuto="acquisto → vendita" />
                <Num label="Costo del denaro" suffisso="%/anno" step={0.5} value={p.tasso_pct} onChange={setN("tasso_pct", 0)} aiuto="mutuo o capitale fermo" />
                <Num label="Gestione" suffisso="€/mese" step={10} value={p.gestione_mese} onChange={setN("gestione_mese", 0)} aiuto="IMU, condominio, utenze" />
                <Num label="Tasse sul guadagno" suffisso="%" value={p.tasse_pct} onChange={setN("tasse_pct", 0)} aiuto="privato entro 5 anni: 26" />
                <Num label="Margine obiettivo" suffisso="%" value={p.margine_obiettivo_pct} onChange={setN("margine_obiettivo_pct", DEFAULT.margine_obiettivo_pct)} aiuto="per l'offerta massima" />
              </div>
            </Sezione>
          </div>
        </div>

        <div className="lg:sticky lg:top-20 lg:self-start">
          <Sezione titolo="Dettaglio costi" sotto="Prezzo d'acquisto escluso.">
            <table className="w-full text-sm">
              <thead><tr className="border-b border-slate-200 text-xs text-slate-500"><th className="py-1 text-left font-medium">Voce</th><th className="py-1 text-right font-medium">Intero</th><th className="py-1 text-right font-medium">Frazionato</th></tr></thead>
              <tbody>
                {voci.map((v) => (
                  <tr key={v} className="border-b border-slate-100">
                    <td className="py-1 pr-2 text-slate-600">{v}</td>
                    <td className="py-1 text-right tabular-nums">{num(importo(r.intero, v)) === "–" ? "" : num(importo(r.intero, v))}</td>
                    <td className="py-1 text-right tabular-nums">{num(importo(r.frazionato, v)) === "–" ? "" : num(importo(r.frazionato, v))}</td>
                  </tr>
                ))}
                <tr className="font-semibold"><td className="py-1.5">Costi totali</td><td className="py-1.5 text-right tabular-nums">{num(r.intero.costi_totali)}</td><td className="py-1.5 text-right tabular-nums">{num(r.frazionato.costi_totali)}</td></tr>
                <tr><td className="py-1 text-slate-600">+ prezzo d'acquisto</td><td className="py-1 text-right tabular-nums">{num(p.prezzo)}</td><td className="py-1 text-right tabular-nums">{num(p.prezzo)}</td></tr>
                <tr className="font-semibold"><td className="py-1">Investimento</td><td className="py-1 text-right tabular-nums">{num(r.intero.investimento)}</td><td className="py-1 text-right tabular-nums">{num(r.frazionato.investimento)}</td></tr>
                <tr><td className="py-1 text-slate-600">Ricavo vendita</td><td className="py-1 text-right tabular-nums">{num(r.intero.ricavo)}</td><td className="py-1 text-right tabular-nums">{num(r.frazionato.ricavo)}</td></tr>
                {(r.intero.tasse || r.frazionato.tasse) ? <tr><td className="py-1 text-slate-600">− tasse</td><td className="py-1 text-right tabular-nums">{num(r.intero.tasse)}</td><td className="py-1 text-right tabular-nums">{num(r.frazionato.tasse)}</td></tr> : null}
                <tr className="font-semibold"><td className="py-1.5">Margine netto</td><td className={`py-1.5 text-right tabular-nums ${colore(r.intero.margine)}`}>{num(r.intero.margine)}</td><td className={`py-1.5 text-right tabular-nums ${colore(r.frazionato.margine)}`}>{num(r.frazionato.margine)}</td></tr>
              </tbody>
            </table>
            <p className="mt-2 text-xs text-slate-500">Costo del denaro: tasso × mesi sul prezzo con le spese d'acquisto, più metà dei lavori (si pagano strada facendo).</p>
          </Sezione>
        </div>
      </div>
    </>
  );
}
