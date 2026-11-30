import { useCallback, useSyncExternalStore } from "react";

/**
 * Zoom delle liste di annunci (Occasioni, Privati, Ribassi, Zona, Panoramica).
 * Rimpicciolendo, nella tabella entrano tutte le colonne e più righe.
 * Una sola scelta per tutto il sito, ricordata nel browser come i filtri.
 */
export const LIVELLI = [60, 70, 80, 90, 100, 110, 125] as const;
const CHIAVE = "scout-zoom-liste";
const EVENTO = "scout-zoom";

let memoria = 100; // se il browser non salva, vale finché resti sul sito
function leggi(): number {
  try {
    const salvato = localStorage.getItem(CHIAVE);
    if (salvato == null) return memoria;
    const v = Number(salvato);
    return (LIVELLI as readonly number[]).includes(v) ? v : 100;
  } catch { return memoria; }
}

function iscriviti(cb: () => void) {
  window.addEventListener(EVENTO, cb);
  window.addEventListener("storage", cb);
  return () => { window.removeEventListener(EVENTO, cb); window.removeEventListener("storage", cb); };
}

export function useZoom() {
  const zoom = useSyncExternalStore(iscriviti, leggi, () => 100);
  const imposta = useCallback((v: number) => {
    memoria = v;
    try { localStorage.setItem(CHIAVE, String(v)); } catch { /* browser senza memoria: pazienza */ }
    window.dispatchEvent(new Event(EVENTO));
  }, []);
  const i = LIVELLI.indexOf(zoom as (typeof LIVELLI)[number]);
  return {
    zoom,
    meno: i > 0 ? () => imposta(LIVELLI[i - 1]) : undefined,
    piu: i < LIVELLI.length - 1 ? () => imposta(LIVELLI[i + 1]) : undefined,
    normale: zoom !== 100 ? () => imposta(100) : undefined,
  };
}
