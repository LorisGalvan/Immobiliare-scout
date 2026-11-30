import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Filtri di una pagina che restano uguali quando si cambia pagina e si torna,
 * e anche dopo aver ricaricato il sito (salvati nel browser, localStorage).
 * `iniziali` sono i valori "puliti": `azzera()` li rimette tutti.
 */
type Valore = string | number | boolean;
/** true/false/"x" scritti nei valori iniziali valgono come boolean/string qualsiasi */
type Largo<T> = { [K in keyof T]: T[K] extends boolean ? boolean : T[K] extends string ? string : number };

export function useFiltri<I extends Record<string, Valore>>(pagina: string, iniziali: I) {
  type T = Largo<I>;
  const chiave = `scout-filtri-${pagina}`;
  const base = useRef(iniziali as unknown as T).current;
  const [f, setF] = useState<T>(() => {
    try {
      const salvati = JSON.parse(localStorage.getItem(chiave) ?? "null");
      if (!salvati || typeof salvati !== "object") return base;
      const out = { ...base };
      // tiene solo le voci che esistono ancora e hanno il tipo giusto
      for (const k of Object.keys(base) as (keyof T)[]) {
        if (typeof salvati[k] === typeof base[k]) out[k] = salvati[k];
      }
      return out;
    } catch { return base; }
  });
  useEffect(() => {
    try { localStorage.setItem(chiave, JSON.stringify(f)); } catch { /* browser senza memoria: pazienza */ }
  }, [chiave, f]);
  const imposta = useCallback(<K extends keyof T>(k: K, v: T[K]) => setF((p) => ({ ...p, [k]: v })), []);
  const azzera = useCallback(() => setF(base), [base]);
  const attivi = (Object.keys(base) as (keyof T)[]).filter((k) => f[k] !== base[k]).length;
  return { f, imposta, azzera, attivi };
}
