import { useCallback, useMemo, useSyncExternalStore } from "react";
import { useData } from "./store";
import { uidScartati } from "./valutazioni";

/**
 * "Nascondi scartati": una sola scelta per tutte le liste del sito (Occasioni, Privati, Ribassi,
 * Zona, Aste, Negozi, Frazionabili…), ricordata nel browser come lo zoom. Di partenza è accesa.
 */
const CHIAVE = "scout-nascondi-scartati";
const EVENTO = "scout-scartati";

let memoria = true; // se il browser non salva, vale finché resti sul sito
function leggi(): boolean {
  try {
    const v = localStorage.getItem(CHIAVE);
    return v == null ? memoria : v !== "0";
  } catch { return memoria; }
}

function iscriviti(cb: () => void) {
  window.addEventListener(EVENTO, cb);
  window.addEventListener("storage", cb);
  return () => { window.removeEventListener(EVENTO, cb); window.removeEventListener("storage", cb); };
}

export function useNascondiScartati() {
  const { valutazioni } = useData();
  const nascondi = useSyncExternalStore(iscriviti, leggi, () => true);
  const setNascondi = useCallback((v: boolean) => {
    memoria = v;
    try { localStorage.setItem(CHIAVE, v ? "1" : "0"); } catch { /* browser senza memoria: pazienza */ }
    window.dispatchEvent(new Event(EVENTO));
  }, []);
  const scartati = useMemo(() => uidScartati(valutazioni), [valutazioni]);
  /** toglie dalla lista gli scartati, se l'interruttore è acceso */
  const filtra = useCallback(<T extends { uid: string }>(l: T[]) => (nascondi ? l.filter((a) => !scartati.has(a.uid)) : l),
    [nascondi, scartati]);
  const quanti = useCallback((l: { uid: string }[]) => l.filter((a) => scartati.has(a.uid)).length, [scartati]);
  return { nascondi, setNascondi, scartati, filtra, quanti };
}
