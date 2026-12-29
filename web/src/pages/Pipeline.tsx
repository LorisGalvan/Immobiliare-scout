import { cittaComuni, comuneDi, comuneZone, nellaScelta } from "../lib/comuni";
import { useEffect, useMemo, useState } from "react";
import { useFiltri } from "../lib/filtri";
import { Link } from "react-router-dom";
import { aggiornaPipeline, aggiungiNota, cancellaNota, uidOperazioni } from "../lib/data";
import { data as fData, dataOra, eur, FONTE, num } from "../lib/format";
import { etichettaFase, FASI } from "../lib/pipeline";
import { useAuth, useData } from "../lib/store";
import type { Annuncio, FasePipeline, NotaPipeline, VocePipeline } from "../lib/types";
import { nomeUtente } from "../lib/valutazioni";
import { Scostamento, Titolo, Vuoto } from "../components/ui";
import { BottoneVenduta } from "../components/Venduta";
import { schedaVendutaDa, schedaVendutaDaPipeline } from "../lib/vendute";

type Filtro = "in_corso" | FasePipeline | "vendute";
const ORDINE = Object.fromEntries(FASI.map((f, i) => [f.v, i])) as Record<FasePipeline, number>;

export default function Pipeline() {
  const { pipeline: tutta, note, errorePipeline, tutto: dataset, comune, vendutaDi } = useData();
  const { f, imposta } = useFiltri("pipeline", { fase: "in_corso" });
  const [calcoli, setCalcoli] = useState<Set<string>>(new Set());
  useEffect(() => { uidOperazioni().then((u) => setCalcoli(new Set(u))).catch(() => {}); }, []);
  const filtro = (f.fase === "in_corso" || f.fase === "vendute" || FASI.some((x) => x.v === f.fase) ? f.fase : "in_corso") as Filtro;
  const setFiltro = (v: Filtro) => imposta("fase", v);

  const vivi = useMemo(() => {
    const m = new Map<string, Annuncio>();
    for (const a of [...(dataset?.annunci ?? []), ...(dataset?.aste ?? []), ...(dataset?.commerciali ?? [])]) m.set(a.uid, a);
    return m;
  }, [dataset]);
  // col comune scelto in alto restano gli immobili di quel comune (e quelli che non si sa più di dove sono)
  const pipeline = useMemo(() => {
    if (!comune || !dataset) return tutta;
    const zone = comuneZone(dataset);
    const citta = cittaComuni(dataset);
    return tutta.filter((p) => {
      const a = vivi.get(p.uid);
      return !a || nellaScelta(comuneDi(a, zone, dataset.territorio), comune, citta, dataset.territorio);
    });
  }, [tutta, comune, dataset, vivi]);
  const notePer = useMemo(() => {
    const m = new Map<string, NotaPipeline[]>();
    for (const n of note) { const l = m.get(n.uid); if (l) l.push(n); else m.set(n.uid, [n]); }
    return m;
  }, [note]);

  // una casa segnata venduta (a qualcun altro) non è più "in corso": la si ritrova in "Vendute"
  const inCorso = (p: VocePipeline) => p.fase !== "scartato" && p.fase !== "comprato" && !vendutaDi.has(p.uid);
  const passa = (p: VocePipeline, f: Filtro) => (f === "in_corso" ? inCorso(p) : f === "vendute" ? vendutaDi.has(p.uid) : p.fase === f);
  const conta = (f: Filtro) => pipeline.filter((p) => passa(p, f)).length;
  const lista = pipeline
    .filter((p) => passa(p, filtro))
    .sort((a, b) => ORDINE[a.fase] - ORDINE[b.fase] || b.aggiornato.localeCompare(a.aggiornato));

  if (errorePipeline) {
    return (
      <Vuoto>
        <b className="text-rose-600">La pipeline non è ancora pronta sul database.</b><br />
        Va eseguita una volta <code>supabase/migrazione_004_pipeline.sql</code> (lo fa da solo il workflow "Aggiorna database").
        <div className="mt-2 text-xs text-slate-400">{errorePipeline}</div>
      </Vuoto>
    );
  }

  const schede: [Filtro, string][] = [["in_corso", "In corso"], ...FASI.map((f) => [f.v, f.label] as [Filtro, string]),
    ...(conta("vendute") || filtro === "vendute" ? [["vendute", "✔ Vendute"] as [Filtro, string]] : [])];
  return (
    <>
      <Titolo sotto="Gli immobili segnati Interessante, con la fase di lavoro e le note del team. Restano qui anche se il portale toglie l'annuncio.">
        Pipeline <span className="text-slate-400">({conta("in_corso")})</span>
      </Titolo>
      <div className="mb-4 flex flex-wrap gap-1.5" role="group" aria-label="Fase">
        {schede.map(([k, label]) => (
          <button key={k} type="button" onClick={() => setFiltro(k)} aria-pressed={filtro === k}
            className={`chip border px-3 py-1 ${filtro === k ? "border-brand-600 bg-brand-600 text-white" : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"}`}>
            {label}<span className={`ml-1 ${filtro === k ? "text-white/70" : "text-slate-400"}`}>{conta(k)}</span>
          </button>
        ))}
      </div>
      {!lista.length ? (
        <Vuoto>
          {pipeline.length
            ? "Nessun immobile in questa fase."
            : <>La pipeline è vuota. Apri un annuncio da <Link className="text-brand-600 hover:underline" to="/occasioni">Occasioni</Link> e segnalo <b>Interessante</b>: finirà qui.</>}
        </Vuoto>
      ) : (
        <div className="grid gap-3 lg:grid-cols-2">
          {lista.map((p) => <Scheda key={p.uid} p={p} vivo={vivi.get(p.uid)} note={notePer.get(p.uid) ?? []} conCalcolo={calcoli.has(p.uid)} />)}
        </div>
      )}
    </>
  );
}

function Scheda({ p, vivo, note, conCalcolo }: { p: VocePipeline; vivo: Annuncio | undefined; note: NotaPipeline[]; conCalcolo: boolean }) {
  const { utente } = useAuth();
  const { ricaricaPipeline, territorio, vendutaDi, tutto } = useData();
  const comuneVivo = vivo && tutto ? comuneDi(vivo, comuneZone(tutto), tutto.territorio) : null;
  const venduta = vendutaDi.has(p.uid);
  const [testo, setTesto] = useState("");
  const [passo, setPasso] = useState(p.prossimo_passo ?? "");
  const [tutte, setTutte] = useState(false);
  const [occupato, setOccupato] = useState(false);
  const [errore, setErrore] = useState<string | null>(null);
  const s = p.scheda ?? {};
  const fase = FASI.find((f) => f.v === p.fase)!;
  const prezzoOra = vivo?.prezzo;
  const tolto = vivo ? !vivo.attivo : p.territorio === territorio;
  const url = vivo?.url ?? s.url;

  const esegui = async (fn: () => Promise<void>) => {
    if (!utente) return;
    setOccupato(true); setErrore(null);
    try { await fn(); await ricaricaPipeline(); }
    catch (e) { setErrore(String((e as { message?: string }).message ?? e)); }
    finally { setOccupato(false); }
  };
  const cambiaFase = (nuova: FasePipeline) => esegui(async () => {
    if (nuova === p.fase) return;
    await aggiornaPipeline(p.uid, { fase: nuova }, utente!.email);
    await aggiungiNota(p.uid, `Fase: ${etichettaFase(p.fase)} → ${etichettaFase(nuova)}`, nuova, utente!.id, utente!.email);
  });
  const salvaPasso = () => {
    if (passo.trim() === (p.prossimo_passo ?? "")) return;
    esegui(() => aggiornaPipeline(p.uid, { prossimo_passo: passo.trim() || null }, utente!.email));
  };
  const nuovaNota = () => {
    const t = testo.trim();
    if (!t) return;
    esegui(async () => { await aggiungiNota(p.uid, t, p.fase, utente!.id, utente!.email); setTesto(""); });
  };
  const visibili = tutte ? note : note.slice(0, 3);

  return (
    <div className={`card border-t-4 p-4 ${venduta ? "border-t-slate-700" : fase.bordo} ${p.fase === "scartato" || venduta ? "opacity-70 hover:opacity-100" : ""}`}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="font-semibold">
            {vivo ? <Link className="hover:text-brand-700 hover:underline" to={`/annuncio/${encodeURIComponent(p.uid)}`}>{s.indirizzo || s.titolo || p.uid}</Link>
              : (s.indirizzo || s.titolo || p.uid)}
          </div>
          <div className="text-xs text-slate-500">
            {[s.microzona, p.territorio, s.privato ? "Privato" : s.agenzia, FONTE[s.source ?? ""] ?? s.source].filter(Boolean).join(" · ")}
          </div>
        </div>
        <div className="flex shrink-0 flex-col items-end gap-1.5">
          <select className="input w-auto py-1 text-sm" value={p.fase} disabled={occupato} aria-label="Fase"
            onChange={(e) => cambiaFase(e.target.value as FasePipeline)}>
            {FASI.map((f) => <option key={f.v} value={f.v}>{f.label}</option>)}
          </select>
          <BottoneVenduta uid={p.uid} territorio={vivo?.territorio ?? p.territorio} comune={comuneVivo}
            scheda={() => (vivo ? schedaVendutaDa(vivo) : schedaVendutaDaPipeline(s, p.entrato))} />
        </div>
      </div>

      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm tabular-nums">
        <span className="font-semibold">{eur(prezzoOra ?? s.prezzo)}</span>
        {prezzoOra != null && s.prezzo != null && prezzoOra !== s.prezzo && (
          <span className={`text-xs ${prezzoOra < s.prezzo ? "text-emerald-700" : "text-rose-600"}`}>era {eur(s.prezzo)}</span>
        )}
        <span>{num(vivo?.mq ?? s.mq)} mq</span>
        <span className="text-slate-500">{num(vivo?.prezzo_mq ?? s.prezzo_mq)} €/mq</span>
        <Scostamento v={vivo?.scostamento_pct ?? s.scostamento_pct} />
        {tolto && <span className="chip bg-slate-200 text-slate-600" title="Non è più sui portali: restano la scheda e le note">tolto dal portale</span>}
        {url && <a className="text-xs text-brand-600 hover:underline" href={url} target="_blank" rel="noreferrer">annuncio ↗</a>}
        <Link className={`chip border ${conCalcolo ? "border-emerald-300 bg-emerald-50 text-emerald-800" : "border-slate-200 bg-white text-brand-700"} hover:underline`}
          to={`/operazione/${encodeURIComponent(p.uid)}`} title={conCalcolo ? "Calcolo salvato" : "Calcola costi e margine"}>🧮 {conCalcolo ? "calcolo salvato" : "calcolo operazione"}</Link>
      </div>
      <div className="mt-1 text-xs text-slate-400">In pipeline dal {fData(p.entrato)} · ultima modifica {dataOra(p.aggiornato)}{p.aggiornato_da ? ` (${p.aggiornato_da.split("@")[0]})` : ""}</div>

      <label className="label mt-3">Prossimo passo</label>
      <input className="input" placeholder="es. visita giovedì 4/12 ore 17, chiedere planimetria…" value={passo}
        onChange={(e) => setPasso(e.target.value)} onBlur={salvaPasso} onKeyDown={(e) => e.key === "Enter" && (e.currentTarget as HTMLInputElement).blur()} />

      <div className="mt-3">
        <label className="label">Note</label>
        <div className="flex gap-2">
          <textarea className="input min-h-[44px] flex-1" rows={2} placeholder="Cosa è successo (telefonata, visita, offerta, preventivo lavori…)"
            value={testo} onChange={(e) => setTesto(e.target.value)} />
          <button className="btn-primary self-start" disabled={occupato || !testo.trim()} onClick={nuovaNota}>Aggiungi</button>
        </div>
        {errore && <p className="mt-1 text-xs text-rose-600">Non salvato: {errore}</p>}
        {note.length > 0 && (
          <ul className="mt-2 space-y-1.5 text-sm">
            {visibili.map((n) => (
              <li key={n.id} className="rounded-lg bg-slate-50 px-2 py-1.5">
                <div className="flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
                  <span className="font-medium text-slate-700">{nomeUtente(n)}</span>
                  <span>{dataOra(n.creato)}</span>
                  {n.fase && <span className="chip bg-white text-slate-500">{etichettaFase(n.fase)}</span>}
                  {n.user_id === utente?.id && (
                    <button className="ml-auto text-slate-400 hover:text-rose-600" disabled={occupato} title="Cancella la nota"
                      onClick={() => esegui(() => cancellaNota(n.id))}>×</button>
                  )}
                </div>
                <p className="whitespace-pre-line text-slate-700">{n.testo}</p>
              </li>
            ))}
          </ul>
        )}
        {note.length > 3 && (
          <button className="mt-1 text-xs text-brand-600 hover:underline" onClick={() => setTutte(!tutte)}>
            {tutte ? "Mostra meno" : `Mostra tutte le note (${note.length})`}
          </button>
        )}
      </div>
    </div>
  );
}
