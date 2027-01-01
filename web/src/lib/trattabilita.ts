// Chi è più disposto a trattare: privati, annunci fermi da mesi, ribassi ripetuti, testo che lo dice.
// Funzioni pure, senza React né database: le usano il sito (ordine delle Occasioni, scheda) e
// scripts/affari.ts (i 3 affari del mattino), così la classifica è la stessa. Test: tests/sito/trattabilita.test.ts.
//
// Ogni segnale vale dei "punti", che nell'ordine contano come punti di sconto in più: una casa a -20% di
// un privato con due ribassi (3 + 5) sta accanto a una a -28% senza segnali. I pesi sono una scelta, non una
// misura: si cambiano qui. Lo scostamento mostrato resta quello vero.
import type { Annuncio } from "./types";

export const PESI = {
  privato: 3,
  fermo_90: 3,        // online da 3 mesi
  fermo_180: 6,       // online da 6 mesi (al posto di 3)
  un_ribasso: 2,
  piu_ribassi: 5,     // due o più ribassi (al posto di 2)
  testo: 3,           // "trattabile", "vendita urgente"...
  massimo: 12,
};

type Dati = Pick<Annuncio, "privato" | "giorni_online" | "ribasso_pct" | "titolo" | "descrizione" | "data_pubblicazione" | "n_ribassi">;
export interface Segnale { testo: string; punti: number }

/** Giorni online: il bot segue gli annunci da novembre 2026, la data di pubblicazione può essere più vecchia. */
export function giorniOnline(a: Pick<Annuncio, "giorni_online" | "data_pubblicazione">, oggi = new Date()): number | null {
  const t = a.data_pubblicazione ? new Date(a.data_pubblicazione.slice(0, 10) + "T00:00:00Z").getTime() : NaN;
  const daData = Number.isFinite(t) ? Math.floor((oggi.getTime() - t) / 86_400_000) : null;
  if (daData == null || daData < 0) return a.giorni_online ?? null;
  return Math.max(daData, a.giorni_online ?? 0);
}

const NON_TRATTA = /non\s+(?:è\s+|e'\s+)?trattabil|(?:no|non\s+si\s+accettano)\s+trattativ|prezzo\s+fisso/i;
const TRATTA = /\btrattabil[ei]\b|(?:vendita|vendesi|vendo)\s+urgente|urgente\s+vendita|vend\w*\s+(?:per\s+)?(?:realizzo|urgenza)|si\s+valutano\s+(?:proposte|offerte)|prezzo\s+ribassato/i;

export function segnali(a: Dati, oggi = new Date()): Segnale[] {
  const out: Segnale[] = [];
  if (a.privato) out.push({ testo: "privato", punti: PESI.privato });
  const g = giorniOnline(a, oggi);
  if (g != null && g >= 90) {
    out.push({ testo: `online da ${Math.floor(g / 30)} mesi`, punti: g >= 180 ? PESI.fermo_180 : PESI.fermo_90 });
  }
  const ribasso = a.ribasso_pct ?? 0;
  if (ribasso < 0) {
    const n = Math.max(1, a.n_ribassi ?? 1);
    const quanto = `−${Math.max(1, Math.round(-ribasso))}%`;
    out.push(n >= 2 ? { testo: `${n} ribassi (${quanto})`, punti: PESI.piu_ribassi } : { testo: `ribassato ${quanto}`, punti: PESI.un_ribasso });
  }
  const t = `${a.titolo ?? ""} ${a.descrizione ?? ""}`;
  if (TRATTA.test(t) && !NON_TRATTA.test(t)) out.push({ testo: "l'annuncio apre alla trattativa", punti: PESI.testo });
  return out;
}

export const punti = (s: Segnale[]) => Math.min(PESI.massimo, s.reduce((t, x) => t + x.punti, 0));

/** Valore per ordinare: più è basso, migliore è l'affare (scostamento meno i punti di trattabilità). */
export function ordineAffare(a: Dati & Pick<Annuncio, "scostamento_pct">, oggi = new Date()): number {
  return (a.scostamento_pct ?? 0) - punti(segnali(a, oggi));
}
