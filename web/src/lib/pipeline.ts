import type { Annuncio, FasePipeline, SchedaPipeline, StatoValutazione } from "./types";

export const FASI: { v: FasePipeline; label: string; cls: string; bordo: string }[] = [
  { v: "da_analizzare", label: "Da analizzare", cls: "bg-amber-100 text-amber-800", bordo: "border-t-amber-400" },
  { v: "da_visitare", label: "Da visitare", cls: "bg-sky-100 text-sky-800", bordo: "border-t-sky-400" },
  { v: "visitato", label: "Visitato", cls: "bg-indigo-100 text-indigo-800", bordo: "border-t-indigo-400" },
  { v: "offerta", label: "Offerta fatta", cls: "bg-emerald-100 text-emerald-800", bordo: "border-t-emerald-500" },
  { v: "comprato", label: "Comprato", cls: "bg-green-600 text-white", bordo: "border-t-green-700" },
  { v: "scartato", label: "Scartato", cls: "bg-rose-100 text-rose-700", bordo: "border-t-rose-400" },
];
export const etichettaFase = (f: FasePipeline | null | undefined) => FASI.find((x) => x.v === f)?.label ?? "–";

/** Stati del team che fanno entrare l'annuncio in pipeline, e la fase di partenza. */
export const FASE_DA_STATO: Partial<Record<StatoValutazione, FasePipeline>> = {
  interessante: "da_analizzare",
  visitato: "visitato",
  in_trattativa: "offerta",
};

export function schedaDa(a: Annuncio): SchedaPipeline {
  return {
    indirizzo: a.indirizzo, titolo: a.titolo, microzona: a.microzona, fascia: a.fascia,
    prezzo: a.prezzo, mq: a.mq, prezzo_mq: a.prezzo_mq, scostamento_pct: a.scostamento_pct,
    url: a.url, source: a.source, agenzia: a.agenzia, privato: a.privato, piano: a.piano,
  };
}
