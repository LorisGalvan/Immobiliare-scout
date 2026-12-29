import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { Session } from "@supabase/supabase-js";
import { DEMO, supabase, TIPO_LINK } from "./supabase";
import {
  caricaDataset, notePipeline as caricaNote, pipeline as caricaPipeline, territori as listaTerritori,
  valutazioni as caricaValutazioni, venduteManuali as caricaVendute,
} from "./data";
import { conteggioComuni, filtraPerComune, nomeGruppo, type ConteggioComune } from "./comuni";
import type { Dataset, NotaPipeline, Valutazione, VendutaManuale, VocePipeline } from "./types";

// ------------------------------------------------------------------ Auth
interface Utente { id: string; email: string }
interface AuthCtx { utente: Utente | null; pronto: boolean; esci: () => Promise<void> }
const AuthContext = createContext<AuthCtx>({ utente: null, pronto: false, esci: async () => {} });

export function AuthProvider({ children }: { children: ReactNode }) {
  const [sessione, setSessione] = useState<Session | null>(null);
  const [pronto, setPronto] = useState(DEMO);
  useEffect(() => {
    if (DEMO) return;
    supabase!.auth.getSession().then(({ data }) => { setSessione(data.session); setPronto(true); });
    const { data } = supabase!.auth.onAuthStateChange((evento, s) => {
      setSessione(s);
      // invito o recupero password: porta l'utente a impostare la password
      if (s && (evento === "PASSWORD_RECOVERY" || (evento === "SIGNED_IN" && TIPO_LINK && ["invite", "recovery", "signup", "magiclink"].includes(TIPO_LINK)))) {
        window.location.replace(window.location.pathname + "#/password");
      }
    });
    return () => data.subscription.unsubscribe();
  }, []);
  const utente = DEMO
    ? { id: "demo", email: "demo@esempio.it" }
    : sessione ? { id: sessione.user.id, email: sessione.user.email ?? "" } : null;
  const esci = async () => { if (!DEMO) await supabase!.auth.signOut(); };
  return <AuthContext.Provider value={{ utente, pronto, esci }}>{children}</AuthContext.Provider>;
}
export const useAuth = () => useContext(AuthContext);

// ------------------------------------------------------------------ Dati
interface DataCtx {
  territori: string[];
  territorio: string | null;
  setTerritorio: (t: string) => void;
  /** dati del comune scelto nel menu in alto (tutti se nessuno è scelto) */
  dataset: Dataset | null;
  /** dati di tutti i comuni: per le pagine raggiunte da un link (scheda annuncio, microzona, pipeline) */
  tutto: Dataset | null;
  /** comuni presenti con il numero di annunci attivi; il principale per primo */
  comuni: ConteggioComune[];
  /** scelta del menu in alto: un comune, "Vicenza e hinterland", oppure "" = tutti */
  comune: string;
  setComune: (c: string) => void;
  errore: string | null;
  caricamento: boolean;
  soglia: number;
  setSoglia: (s: number) => void;
  valutazioni: Valutazione[];
  ricaricaValutazioni: () => void;
  /** immobili in pipeline (tutti i territori) e le loro note, la più recente per prima */
  pipeline: VocePipeline[];
  note: NotaPipeline[];
  /** messaggio se la pipeline non si carica (es. tabella non ancora creata) */
  errorePipeline: string | null;
  ricaricaPipeline: () => Promise<void>;
  /** case segnate "Venduta" a mano dal team (vuoto se la tabella non c'è ancora) */
  vendute: VendutaManuale[];
  /** uid → vendita segnata a mano */
  vendutaDi: Map<string, VendutaManuale>;
  /** false finché la tabella vendute_manuali non è sul database: i pulsanti restano nascosti */
  venduteOk: boolean;
  ricaricaVendute: () => Promise<void>;
}
const DataContext = createContext<DataCtx>(null as unknown as DataCtx);

const leggi = (k: string) => { try { return localStorage.getItem(k); } catch { return null; } };
const scrivi = (k: string, v: string) => { try { localStorage.setItem(k, v); } catch { /* ignora */ } };

export function DataProvider({ children }: { children: ReactNode }) {
  const [territori, setTerritori] = useState<string[]>([]);
  const [territorio, setTerritorioS] = useState<string | null>(leggi("scout-territorio"));
  const [tutto, setDataset] = useState<Dataset | null>(null);
  const [comuneScelto, setComuneS] = useState<string>(leggi("scout-comune") ?? "");
  const [errore, setErrore] = useState<string | null>(null);
  const [caricamento, setCaricamento] = useState(true);
  const [soglia, setSogliaS] = useState<number>(Number(leggi("scout-soglia")) || NaN);
  const [valutazioni, setValutazioni] = useState<Valutazione[]>([]);
  const [pipeline, setPipeline] = useState<VocePipeline[]>([]);
  const [note, setNote] = useState<NotaPipeline[]>([]);
  const [errorePipeline, setErrorePipeline] = useState<string | null>(null);
  const [vendute, setVendute] = useState<VendutaManuale[]>([]);
  const [venduteOk, setVenduteOk] = useState(false);

  useEffect(() => {
    listaTerritori()
      .then((t) => {
        setTerritori(t);
        if (!territorio || !t.includes(territorio)) setTerritorioS(t[0] ?? null);
        if (!t.length) setCaricamento(false);
      })
      .catch((e) => { setErrore(String(e.message ?? e)); setCaricamento(false); });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!territorio) return;
    setCaricamento(true);
    caricaDataset(territorio)
      .then((d) => { setDataset(d); setErrore(null); })
      .catch((e) => setErrore(String(e.message ?? e)))
      .finally(() => setCaricamento(false));
  }, [territorio]);

  const ricaricaValutazioni = useCallback(() => {
    caricaValutazioni().then(setValutazioni).catch(() => {});
  }, []);
  useEffect(ricaricaValutazioni, [ricaricaValutazioni]);

  const ricaricaPipeline = useCallback(async () => {
    try {
      const [p, n] = await Promise.all([caricaPipeline(), caricaNote()]);
      setPipeline(p); setNote(n); setErrorePipeline(null);
    } catch (e) {
      setErrorePipeline(String((e as { message?: string }).message ?? e));
    }
  }, []);
  useEffect(() => { ricaricaPipeline(); }, [ricaricaPipeline]);

  const ricaricaVendute = useCallback(async () => {
    try { setVendute(await caricaVendute()); setVenduteOk(true); }
    catch { setVenduteOk(false); } // tabella non ancora creata
  }, []);
  useEffect(() => { ricaricaVendute(); }, [ricaricaVendute]);
  const vendutaDi = useMemo(() => new Map(vendute.map((v) => [v.uid, v])), [vendute]);

  const comuni = useMemo(() => (tutto ? conteggioComuni(tutto) : []), [tutto]);
  // un comune salvato che non ha più annunci (o di un altro territorio) vale come "tutti"
  const comune = comuni.some((c) => c.nome === comuneScelto || nomeGruppo(c.citta) === comuneScelto) ? comuneScelto : "";
  const dataset = useMemo(() => (tutto && comune ? filtraPerComune(tutto, comune) : tutto), [tutto, comune]);

  const value = useMemo<DataCtx>(() => ({
    territori, territorio, dataset, tutto, comuni, comune, errore, caricamento, valutazioni, ricaricaValutazioni,
    pipeline, note, errorePipeline, ricaricaPipeline, vendute, vendutaDi, venduteOk, ricaricaVendute,
    setComune: (c) => { scrivi("scout-comune", c); setComuneS(c); },
    setTerritorio: (t) => { scrivi("scout-territorio", t); setTerritorioS(t); },
    soglia: isNaN(soglia) ? (dataset?.soglia ?? -15) : soglia,
    setSoglia: (s) => { scrivi("scout-soglia", String(s)); setSogliaS(s); },
  }), [territori, territorio, dataset, tutto, comuni, comune, errore, caricamento, soglia, valutazioni, ricaricaValutazioni, pipeline, note, errorePipeline, ricaricaPipeline, vendute, vendutaDi, venduteOk, ricaricaVendute]);
  return <DataContext.Provider value={value}>{children}</DataContext.Provider>;
}
export const useData = () => useContext(DataContext);
