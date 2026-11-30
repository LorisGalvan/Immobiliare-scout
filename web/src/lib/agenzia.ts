import type { Annuncio } from "./types";

/** Segnalazione del bot: l'annuncio è posizionato all'indirizzo dell'agenzia, non dell'immobile. */
export const FLAG_AGENZIA = "indirizzo dell'agenzia";

/** Il motivo della segnalazione, o null se l'annuncio è a posto. */
export function indirizzoAgenzia(a: Pick<Annuncio, "flags">): string | null {
  const f = a.flags?.find((x) => x.startsWith(FLAG_AGENZIA));
  return f ? f.slice(FLAG_AGENZIA.length).replace(/^:\s*/, "") : null;
}

/** Segnalazione del bot: la zona sulla mappa non torna con l'annuncio (es. il testo dice San Michele
 * Extra ma il punto è in Centro storico, o il punto è quello generico del comune). */
export const FLAG_ZONA = "zona da verificare";

/** Il motivo per cui la zona è da verificare, o null se è a posto. */
export function zonaDaVerificare(a: Pick<Annuncio, "flags">): string | null {
  const f = a.flags?.find((x) => x.startsWith(FLAG_ZONA));
  return f ? f.slice(FLAG_ZONA.length).replace(/^:\s*/, "") : null;
}
