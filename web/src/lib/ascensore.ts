import type { Annuncio } from "./types";

/** Dal 3° piano in su, senza ascensore, un appartamento si rivende male. */
export const PIANO_MIN = 3;

const ORDINALI: Record<string, number> = {
  terzo: 3, quarto: 4, quinto: 5, sesto: 6, settimo: 7, ottavo: 8, nono: 9, decimo: 10,
};

/** Il piano come numero: dal campo "piano" o, se manca, dal testo ("3° piano", "terzo piano"). */
export function numeroPiano(a: Pick<Annuncio, "piano" | "titolo" | "descrizione">): number | null {
  if (a.piano && /^\d+$/.test(a.piano)) return Number(a.piano);
  if (a.piano) return null; // terra, rialzato, seminterrato, attico
  const t = `${a.titolo ?? ""} ${a.descrizione ?? ""}`.toLowerCase();
  const m = t.match(/\b(\d{1,2})\s*(?:°|º|o)\s*piano\b/) ?? t.match(/\bpiano\s+(\d{1,2})\b/);
  if (m) return Number(m[1]);
  const o = t.match(/\b(terzo|quarto|quinto|sesto|settimo|ottavo|nono|decimo)\s+piano\b/);
  return o ? ORDINALI[o[1]] : null;
}

const NO_ASCENSORE =
  /(?:senza|priv[oa] di|sprovvist[oa] di|non (?:è |e' )?(?:dotat[oa]|servit[oa]|provvist[oa]) d[ia]l?l?'?|\bno|mancante|manca l')\s*ascensore|ascensore\s*:?\s*(?:no\b|assente|non presente)/;

/** "senza ascensore", "ascensore non indicato" o null se va bene. */
export function pianoAltoSenzaAscensore(a: Pick<Annuncio, "piano" | "ascensore" | "titolo" | "descrizione">): string | null {
  const n = numeroPiano(a);
  if (n == null || n < PIANO_MIN) return null;
  if (a.ascensore === true) return null;
  if (a.ascensore === false) return `${n}° piano senza ascensore`;
  const t = `${a.titolo ?? ""} ${a.descrizione ?? ""}`.toLowerCase();
  if (NO_ASCENSORE.test(t)) return `${n}° piano senza ascensore`;
  if (/ascensor/.test(t)) return null; // citato nel testo: c'è
  return `${n}° piano, ascensore non indicato`;
}
