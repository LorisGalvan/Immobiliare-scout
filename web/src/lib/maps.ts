import type { Annuncio } from "./types";

/** Link a Google Maps per l'annuncio: le coordinate se affidabili, altrimenti l'indirizzo scritto.
 *  Se la posizione è quella dell'ufficio dell'agenzia si cerca l'indirizzo (anche lui può essere dell'agenzia). */
export function linkMaps(a: Pick<Annuncio, "lat" | "lon" | "indirizzo" | "comune">, territorio: string,
                         sedeAgenzia = false): string {
  const base = "https://www.google.com/maps/search/?api=1&query=";
  if (a.lat != null && a.lon != null && !sedeAgenzia) return base + `${a.lat},${a.lon}`;
  const comune = a.comune || territorio;
  const testo = [a.indirizzo, comune && !(a.indirizzo ?? "").toLowerCase().includes(comune.toLowerCase()) ? comune : null]
    .filter(Boolean).join(", ");
  if (testo) return base + encodeURIComponent(testo);
  return base + (a.lat != null && a.lon != null ? `${a.lat},${a.lon}` : encodeURIComponent(territorio));
}
