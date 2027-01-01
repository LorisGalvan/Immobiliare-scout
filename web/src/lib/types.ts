export interface Zona {
  territorio: string;
  nome: string;
  geojson: GeoJSON.Polygon | GeoJSON.MultiPolygon;
  props?: Record<string, unknown>;
  ordine?: number;
}

export interface Annuncio {
  uid: string;
  territorio: string;
  /** comune dell'annuncio (migrazione 006); assente nei dati vecchi: si ricava dalla microzona */
  comune?: string | null;
  source: string;
  url: string;
  titolo: string | null;
  descrizione: string | null;
  prezzo: number;
  mq: number;
  prezzo_mq: number;
  piano: string | null;
  ascensore: boolean | null;
  bagni: number | null;
  locali: number | null;
  stato: string | null;
  agenzia: string | null;
  privato: boolean | null;
  data_pubblicazione: string | null;
  indirizzo: string | null;
  lat: number | null;
  lon: number | null;
  microzona: string | null;
  fascia: string;
  riferimento_mq: number | null;
  scostamento_pct: number | null;
  scostamento_grezzo_pct: number | null;
  base_confronto: string | null;
  coeff: number | null;
  occasione: boolean;
  giorni_online: number | null;
  ribasso_pct: number | null;
  /** quante volte il prezzo è sceso (migrazione 011); assente nei dati vecchi */
  n_ribassi?: number | null;
  prezzo_iniziale: number | null;
  first_seen: string | null;
  last_seen: string | null;
  attivo: boolean;
  removed_at: string | null;
  flags: string[];
  doppioni: string[];
  zona_omi: string | null;
  omi_min: number | null;
  omi_max: number | null;
  // aste (migrazione 003): assenti nei dati vecchi
  tipo_vendita?: "compravendita" | "asta" | "possibile_asta" | "commerciale" | null;
  indizi_vendita?: string[] | null;
  prezzo_base?: number | null;
  offerta_minima?: number | null;
  data_asta?: string | null;
  scostamento_minima_pct?: number | null;
  valore_mercato?: number | null;
  diritto?: string | null;
  occupazione?: string | null;
  // negozi/uffici da trasformare in casa (migrazione 008): assenti nei dati vecchi
  categoria?: string | null;
  /** "+ ..." a favore, "− ..." contro il cambio d'uso */
  indizi_conversione?: string[] | null;
  costo_conversione?: number | null;
  margine_stimato?: number | null;
  margine_pct?: number | null;
}

export interface Mediana {
  territorio: string;
  microzona: string;
  fascia: string;
  n: number;
  mediana_mq: number;
  media_mq: number;
  mediana_zona: number;
  n_zona: number;
}

export interface Frazionabile {
  uid: string;
  n_unita: number;
  mq_unita: number;
  mediana_piccole_mq: number;
  n_campione_piccole: number;
  valore_post: number;
  costo_lavori: number;
  costo_impianti_oneri: number;
  costi_transazione: number;
  costi_totali: number;
  margine: number;
  margine_pct: number;
  indizi: string;
  punteggio_indizi: number;
}

export interface Prezzo {
  uid: string;
  data: string;
  prezzo: number;
}

export type StatoValutazione = "da_vedere" | "interessante" | "visitato" | "in_trattativa" | "scartato";

export interface Valutazione {
  uid: string;
  user_id: string;
  user_email: string | null;
  stato: StatoValutazione | null;
  nota: string | null;
  aggiornato: string;
}

export interface Esecuzione {
  territorio: string;
  ts: string;
  annunci: number;
  occasioni: number;
  frazionabili: number;
  report_xlsx: string | null;
}

export interface Dataset {
  territorio: string;
  /** comune scelto nel menu in alto; assente = tutti i comuni del territorio */
  comune?: string;
  zone: Zona[];
  /** solo compravendite: entrano nella valutazione del territorio */
  annunci: Annuncio[];
  /** aste e possibili aste lette dal testo: tenute a parte */
  aste: Annuncio[];
  /** negozi, uffici, laboratori da trasformare in casa: tenuti a parte come le aste */
  commerciali: Annuncio[];
  mediane: Mediana[];
  frazionabili: Frazionabile[];
  ultimaEsecuzione: Esecuzione | null;
  soglia: number;
  fasce: string[];
}

// ---------------------------------------------------------------- Pipeline (migrazione 004)
export type FasePipeline = "da_analizzare" | "da_visitare" | "visitato" | "offerta" | "comprato" | "scartato";

/** "Foto" dell'annuncio presa quando entra in pipeline: resta anche se il portale lo toglie. */
export interface SchedaPipeline {
  indirizzo?: string | null;
  titolo?: string | null;
  microzona?: string | null;
  fascia?: string | null;
  prezzo?: number | null;
  mq?: number | null;
  prezzo_mq?: number | null;
  scostamento_pct?: number | null;
  url?: string | null;
  source?: string | null;
  agenzia?: string | null;
  privato?: boolean | null;
  piano?: string | null;
}

export interface VocePipeline {
  uid: string;
  territorio: string | null;
  fase: FasePipeline;
  scheda: SchedaPipeline;
  prossimo_passo: string | null;
  entrato: string;
  aggiornato: string;
  aggiornato_da: string | null;
}

export interface NotaPipeline {
  id: number;
  uid: string;
  user_id: string;
  user_email: string | null;
  testo: string;
  fase: FasePipeline | null;
  creato: string;
}

// ---------------------------------------------------------------- Trend vendite (migrazione 005)
/** Immobile sparito da tutti i portali (doppioni uniti): probabilmente venduto o ritirato. */
export interface Venduto {
  uid: string;
  territorio: string;
  comune: string | null;
  microzona: string | null;
  tipologia: string | null;
  fascia: string | null;
  mq: number | null;
  locali: number | null;
  piano: string | null;
  stato: string | null;
  privato: boolean | null;
  agenzia: string | null;
  titolo: string | null;
  indirizzo: string | null;
  url: string | null;
  source: string | null;
  fonti: string[];
  lat: number | null;
  lon: number | null;
  prezzo_iniziale: number | null;
  prezzo_finale: number | null;
  prezzo_mq_finale: number | null;
  ribasso_pct: number | null;
  n_ribassi: number | null;
  first_seen: string | null;
  last_seen: string | null;
  removed_at: string;
  giorni_online: number | null;
  doppioni: string[];
  /** ancora online, ma l'agenzia ha messo "VENDUTO" sulla foto principale (letto dal bot) */
  venduto_foto?: boolean | null;
}

export interface ControlloFonte {
  territorio: string;
  fonte: string;
  ultimo_giro: string | null;
  ultimo_completo: string | null;
  rimossi_totali: number | null;
}

// ---------------------------------------------------------------- Calcolo operazione (migrazione 007)
export interface Operazione {
  uid: string;
  territorio: string | null;
  /** valori scritti a mano: vedi lib/operazione.ts -> Parametri */
  parametri: Partial<import("./operazione").Parametri>;
  aggiornato: string;
  aggiornato_da: string | null;
}

// ---------------------------------------------------------------- Vendute segnate a mano (migrazione 009)
/** "Foto" dell'immobile quando qualcuno del team lo segna venduto: serve alla pagina Trend vendite. */
export interface SchedaVenduta {
  indirizzo?: string | null;
  titolo?: string | null;
  microzona?: string | null;
  fascia?: string | null;
  tipologia?: string | null;
  mq?: number | null;
  locali?: number | null;
  piano?: string | null;
  stato?: string | null;
  privato?: boolean | null;
  agenzia?: string | null;
  url?: string | null;
  source?: string | null;
  lat?: number | null;
  lon?: number | null;
  /** ultimo prezzo chiesto sul portale */
  prezzo?: number | null;
  prezzo_iniziale?: number | null;
  prezzo_mq?: number | null;
  ribasso_pct?: number | null;
  first_seen?: string | null;
  last_seen?: string | null;
}

export interface VendutaManuale {
  uid: string;
  territorio: string | null;
  comune: string | null;
  scheda: SchedaVenduta;
  /** AAAA-MM-GG */
  data_vendita: string;
  /** prezzo di vendita vero, se lo si sa */
  prezzo_vendita: number | null;
  nota: string | null;
  segnato: string;
  segnato_da: string | null;
}

/** Riga della pagina Trend vendite: quelle del bot più quelle segnate a mano (confermata). */
export type RigaVendita = Venduto & { confermata?: VendutaManuale };
