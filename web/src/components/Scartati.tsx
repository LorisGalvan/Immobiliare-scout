import { useNascondiScartati } from "../lib/scartati";

/**
 * Interruttore "Nascondi scartati" sopra ogni lista: vale per tutto il sito.
 * `n` = quanti scartati ci sono nella lista di questa pagina (se 0 non compare).
 */
export function BottoneScartati({ n }: { n: number }) {
  const { nascondi, setNascondi } = useNascondiScartati();
  if (!n) return null;
  return (
    <button type="button" onClick={() => setNascondi(!nascondi)} aria-pressed={nascondi}
      className={`chip border px-3 py-1 ${nascondi ? "border-rose-300 bg-rose-50 text-rose-700" : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"}`}
      title={nascondi ? "Gli immobili segnati Scartato dal team sono nascosti: clicca per rivederli"
        : "Clicca per nascondere gli immobili segnati Scartato dal team (vale per tutte le liste)"}>
      {nascondi ? `${n} scartati nascosti · Mostra` : `Nascondi scartati`}
      {!nascondi && <span className="ml-1 text-slate-400">{n}</span>}
    </button>
  );
}
