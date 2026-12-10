import { type MouseEvent, useState } from "react";
import { createPortal } from "react-dom";
import { annullaVenduta, segnaVenduta } from "../lib/data";
import { comuneDi, comuneZone } from "../lib/comuni";
import { data as fData, eur } from "../lib/format";
import { useAuth, useData } from "../lib/store";
import type { Annuncio, SchedaVenduta, VendutaManuale } from "../lib/types";
import { dataOggi, schedaVendutaDa } from "../lib/vendute";

const ferma = (e: MouseEvent) => e.stopPropagation();

/** Testo del passaggio del mouse: chi l'ha segnata, quando, a quanto. */
export const dettaglioVenduta = (v: VendutaManuale) =>
  [`Venduta il ${fData(v.data_vendita)}`, v.prezzo_vendita ? `a ${eur(v.prezzo_vendita)}` : null,
   v.segnato_da ? `segnata da ${v.segnato_da.split("@")[0]}` : null, v.nota?.trim() || null].filter(Boolean).join(" · ");

/** "✔ venduta": segno nelle liste per una casa segnata venduta dal team. */
export function ChipVenduta({ v }: { v: VendutaManuale }) {
  return <span className="chip mr-1 bg-slate-700 text-white" title={dettaglioVenduta(v)}>✔ venduta</span>;
}

/** Pulsante "Venduta" per un annuncio delle liste o della scheda. */
export function VendutaAnnuncio({ a, piccolo = false }: { a: Annuncio; piccolo?: boolean }) {
  const { tutto } = useData();
  const comune = tutto ? comuneDi(a, comuneZone(tutto), tutto.territorio) : a.comune ?? null;
  return <BottoneVenduta uid={a.uid} territorio={a.territorio} comune={comune} scheda={() => schedaVendutaDa(a)} piccolo={piccolo} />;
}

/**
 * Segna (o annulla) "Venduta". Apre una finestrella con data, prezzo di vendita (se lo si sa) e nota.
 * La vendita va nella tabella vendute_manuali: il bot non la tocca, e la pagina Trend vendite la conta.
 */
export function BottoneVenduta({ uid, territorio, comune, scheda, piccolo = false }:
  { uid: string; territorio: string | null; comune: string | null; scheda: () => SchedaVenduta; piccolo?: boolean }) {
  const { utente } = useAuth();
  const { vendutaDi, venduteOk, ricaricaVendute } = useData();
  const [aperto, setAperto] = useState(false);
  const [occupato, setOccupato] = useState(false);
  const [errore, setErrore] = useState<string | null>(null);
  const [quando, setQuando] = useState(dataOggi());
  const [prezzo, setPrezzo] = useState("");
  const [nota, setNota] = useState("");
  if (!venduteOk || !utente) return null;
  const v = vendutaDi.get(uid);

  const esegui = async (fn: () => Promise<void>) => {
    setOccupato(true); setErrore(null);
    try { await fn(); await ricaricaVendute(); setAperto(false); }
    catch (e) { setErrore(String((e as { message?: string }).message ?? e)); }
    finally { setOccupato(false); }
  };
  const conferma = () => esegui(() => {
    const p = Number(prezzo.replace(/[.\s€]/g, "").replace(",", "."));
    return segnaVenduta({
      uid, territorio, comune, scheda: scheda(), data_vendita: quando || dataOggi(),
      prezzo_vendita: prezzo.trim() && p > 0 ? p : null, nota: nota.trim() || null,
    }, utente.email);
  });
  const annulla = () => esegui(() => annullaVenduta(uid));
  const apri = (e: MouseEvent) => {
    e.stopPropagation();
    setQuando(dataOggi()); setPrezzo(""); setNota(""); setErrore(null); setAperto(true);
  };

  const pulsante = v ? (
    <button type="button" onClick={(e) => { e.stopPropagation(); setAperto(true); }} title={`${dettaglioVenduta(v)}. Clic per annullare.`}
      className={`chip border border-slate-700 bg-slate-700 text-white hover:bg-slate-600 ${piccolo ? "" : "px-2.5 py-1"}`}>
      ✔ Venduta{piccolo ? "" : ` il ${fData(v.data_vendita)}`}
    </button>
  ) : (
    <button type="button" onClick={apri} title="Segna che questa casa è stata venduta: esce dalle liste e conta nel Trend vendite"
      className={`chip border border-slate-300 bg-white text-slate-600 hover:border-slate-500 hover:bg-slate-50 ${piccolo ? "" : "px-2.5 py-1"}`}>
      {piccolo ? "Venduta?" : "Segna venduta"}
    </button>
  );

  return (
    <>
      {pulsante}
      {aperto && createPortal(
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" onClick={(e) => { ferma(e); setAperto(false); }}>
          <div className="card w-full max-w-sm p-4 text-left text-sm text-slate-800" onClick={ferma} role="dialog" aria-label="Casa venduta">
            {v ? (
              <>
                <h2 className="font-semibold">Casa segnata venduta</h2>
                <p className="mt-1 text-slate-600">{dettaglioVenduta(v)}.</p>
                <p className="mt-2 text-slate-600">Se l'hai segnata per sbaglio, annulla: torna nelle liste e esce dal Trend vendite (se è ancora sui portali).</p>
                {errore && <p className="mt-2 text-xs text-rose-600">Non salvato: {errore}</p>}
                <div className="mt-3 flex justify-end gap-2">
                  <button type="button" className="btn-ghost" onClick={() => setAperto(false)}>Chiudi</button>
                  <button type="button" className="btn border border-rose-300 bg-white text-rose-700 hover:bg-rose-50" disabled={occupato} onClick={annulla}>
                    Annulla "venduta"
                  </button>
                </div>
              </>
            ) : (
              <>
                <h2 className="font-semibold">Segna come venduta</h2>
                <p className="mt-1 text-xs text-slate-500">Esce da Occasioni e dalle altre liste e conta come vendita confermata nel Trend vendite. Si può annullare.</p>
                <label className="label mt-3">Data della vendita</label>
                <input type="date" className="input" value={quando} max={dataOggi()} onChange={(e) => setQuando(e.target.value)} />
                <label className="label mt-3">Prezzo di vendita (se lo sai)</label>
                <input className="input" inputMode="numeric" placeholder="es. 185000" value={prezzo} onChange={(e) => setPrezzo(e.target.value)} />
                <label className="label mt-3">Nota</label>
                <input className="input" placeholder="es. cartello venduto, detto dall'agenzia…" value={nota} onChange={(e) => setNota(e.target.value)} />
                {errore && <p className="mt-2 text-xs text-rose-600">Non salvato: {errore}</p>}
                <div className="mt-4 flex justify-end gap-2">
                  <button type="button" className="btn-ghost" onClick={() => setAperto(false)}>Annulla</button>
                  <button type="button" className="btn-primary" disabled={occupato} onClick={conferma}>Segna venduta</button>
                </div>
              </>
            )}
          </div>
        </div>,
        document.body,
      )}
    </>
  );
}
