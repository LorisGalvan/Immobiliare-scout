// Calcolo operazione (compra, ristruttura, rivendi): funzioni pure, senza React né database,
// così si provano con i test (tests/sito/operazione.test.ts).
//
// Due scenari sullo stesso immobile:
//   - intero:     ristrutturo e rivendo come unità unica
//   - frazionato: ricavo N unità, con i costi in più (impianti separati, bagni e cucine, pratiche, opere)
// Per ognuno: ricavo, costi, investimento, margine netto, ROI e prezzo massimo d'offerta.
//
// I default dei costi sono quelli di config.yaml -> frazionamento (lavori 650 €/mq, tecnico 8%,
// provvigioni vendita 3%, perdita superficie 8%): se cambiano lì, aggiornali qui.
// Notaio, imposta di registro e home staging sono tarati sull'operazione reale di via Tombetta
// (2022, 100 mq: lavori 29.783 € = 298 €/mq, notaio 4.200 + tasse fisse 580, registro 5.000, staging 3.500),
// con i prezzi aggiornati di circa +20/25%.

export interface VoceExtra { voce: string; importo: number }

export interface Unita { mq: number | null; eur_mq: number | null }

export interface Parametri {
  // acquisto
  prezzo: number | null;            // prezzo d'acquisto (offerta)
  mq: number | null;                // superficie commerciale
  rendita_catastale: number | null; // se nota, l'imposta di registro si calcola da qui (come fa il notaio)
  prima_casa: boolean;              // 2% invece del 9% sul valore catastale
  imposte_pct: number;              // imposta di registro in % sul prezzo, se non sai la rendita
  notaio: number;                   // notaio + tasse fisse (ipotecaria, catastale, bolli), a corpo
  agenzia_acquisto_pct: number;     // provvigione in acquisto (0 se privato)
  // ristrutturazione
  lavori_mq: number;                // €/mq su tutta la superficie
  extra: VoceExtra[];               // lavori a corpo (tetto, serramenti, ascensore...)
  tecnico_pct: number;              // progettista / direzione lavori, sul totale lavori
  imprevisti_pct: number;           // riserva sui lavori
  home_staging: number;             // per ogni unità messa in vendita
  // rivendita
  eur_mq_intero: number | null;     // €/mq di vendita da ristrutturato, immobile intero
  vendita_pct: number;              // provvigioni in vendita
  // tempi e denaro
  mesi: number;                     // dall'acquisto alla vendita
  tasso_pct: number;                // costo annuo del denaro (mutuo o capitale fermo)
  gestione_mese: number;            // IMU, condominio, utenze mentre è vuoto
  tasse_pct: number;                // tasse sul guadagno (privato che rivende entro 5 anni: 26%)
  margine_obiettivo_pct: number;    // per il prezzo massimo d'offerta
  // frazionamento
  n_unita: number;
  perdita_superficie_pct: number;   // muri, ingressi, disimpegni persi dividendo
  unita: Unita[];                   // mq ed €/mq di ogni unità (null = automatico)
  impianti_unita: number;           // contatori luce/gas/acqua, caldaia, allacci, per ogni unità IN PIÙ
  bagno_unita: number;              // bagno in più, per ogni unità in più
  cucina_unita: number;             // angolo cottura / predisposizioni, per ogni unità in più
  pratiche_unita: number;           // SCIA, accatastamento, oneri comunali, per OGNI unità
  opere_frazionamento: number;      // tramezzi, nuovi ingressi, a corpo
}

export const DEFAULT = {
  imposte_pct: 6,
  notaio: 5000,
  agenzia_acquisto_pct: 3,
  lavori_mq: 650,
  tecnico_pct: 8,
  imprevisti_pct: 10,
  home_staging: 4000,
  vendita_pct: 3,
  mesi: 12,
  tasso_pct: 5,
  gestione_mese: 150,
  tasse_pct: 0,
  margine_obiettivo_pct: 20,
  perdita_superficie_pct: 8,
  mq_unita_target: 45,
  impianti_unita: 9000,
  bagno_unita: 9000,
  cucina_unita: 5000,
  pratiche_unita: 3500,
  opere_frazionamento: 6000,
};

/** Valori di partenza per un annuncio; quelli salvati dall'utente li sovrascrivono. */
export function parametriIniziali(a: {
  prezzo?: number | null; mq?: number | null; privato?: boolean | null;
  eur_mq_intero?: number | null; n_unita?: number | null;
}): Parametri {
  const mq = a.mq ?? null;
  const n = a.n_unita && a.n_unita >= 2 ? a.n_unita : unitaSuggerite(mq);
  return {
    prezzo: a.prezzo ?? null, mq,
    rendita_catastale: null, prima_casa: false, imposte_pct: DEFAULT.imposte_pct, notaio: DEFAULT.notaio,
    agenzia_acquisto_pct: a.privato ? 0 : DEFAULT.agenzia_acquisto_pct,
    lavori_mq: DEFAULT.lavori_mq, extra: [], tecnico_pct: DEFAULT.tecnico_pct, imprevisti_pct: DEFAULT.imprevisti_pct,
    home_staging: DEFAULT.home_staging,
    eur_mq_intero: a.eur_mq_intero ?? null, vendita_pct: DEFAULT.vendita_pct,
    mesi: DEFAULT.mesi, tasso_pct: DEFAULT.tasso_pct, gestione_mese: DEFAULT.gestione_mese,
    tasse_pct: DEFAULT.tasse_pct, margine_obiettivo_pct: DEFAULT.margine_obiettivo_pct,
    n_unita: n, perdita_superficie_pct: DEFAULT.perdita_superficie_pct,
    unita: Array.from({ length: n }, () => ({ mq: null, eur_mq: null })),
    impianti_unita: DEFAULT.impianti_unita, bagno_unita: DEFAULT.bagno_unita, cucina_unita: DEFAULT.cucina_unita,
    pratiche_unita: DEFAULT.pratiche_unita, opere_frazionamento: DEFAULT.opere_frazionamento,
  };
}

/** Unione dei parametri salvati con quelli di partenza (campi nuovi o mancanti = default). */
export function unisci(base: Parametri, salvati: Partial<Parametri> | null | undefined): Parametri {
  const p = { ...base } as Record<string, unknown>;
  for (const [k, v] of Object.entries(salvati ?? {})) if (k in base && v !== undefined) p[k] = v;
  const out = p as unknown as Parametri;
  return { ...out, unita: allinea(out.unita ?? [], out.n_unita) };
}

/** Porta la lista delle unità a n elementi, tenendo quelle già scritte. */
export function allinea(unita: Unita[], n: number): Unita[] {
  const m = Math.max(2, Math.min(8, Math.round(n) || 2));
  return Array.from({ length: m }, (_, i) => unita[i] ?? { mq: null, eur_mq: null });
}

export function unitaSuggerite(mq: number | null): number {
  if (!mq || mq <= 0) return 2;
  return Math.max(2, Math.min(6, Math.floor((mq * (1 - DEFAULT.perdita_superficie_pct / 100)) / DEFAULT.mq_unita_target)));
}

/** mq di ogni unità: quelli scritti, il resto della superficie utile diviso tra le unità senza mq. */
export function mqUnita(p: Pick<Parametri, "mq" | "perdita_superficie_pct" | "unita">): (number | null)[] {
  const utile = p.mq != null && p.mq > 0 ? p.mq * (1 - p.perdita_superficie_pct / 100) : null;
  const scritti = p.unita.reduce((s, u) => s + (u.mq != null && u.mq > 0 ? u.mq : 0), 0);
  const vuote = p.unita.filter((u) => !(u.mq != null && u.mq > 0)).length;
  const resto = utile != null && vuote ? Math.max(0, utile - scritti) / vuote : null;
  return p.unita.map((u) => (u.mq != null && u.mq > 0 ? u.mq : resto));
}

// ------------------------------------------------------------------ mediane di rivendita

export const FASCE: Array<[number, number, string]> = [
  [30, 50, "30/50"], [50, 70, "50/70"], [70, 100, "70/100"], [100, 1e9, "100+"],
];
export const MIN_CAMPIONE = 3;
const STORICO_GIORNI = 180;

export function fasciaDi(mq: number | null | undefined): string | null {
  if (mq == null || !Number.isFinite(mq)) return null;
  if (mq < 30) return "30/50"; // monolocali piccoli: si confrontano con la fascia più piccola
  for (const [min, max, nome] of FASCE) if (mq >= min && mq < max) return nome;
  return null;
}

export function mediana(valori: number[]): number | null {
  const v = valori.filter((x) => Number.isFinite(x)).sort((a, b) => a - b);
  if (!v.length) return null;
  const pos = (v.length - 1) / 2;
  const lo = Math.floor(pos), hi = Math.ceil(pos);
  return v[lo] + (v[hi] - v[lo]) * (pos - lo);
}

export interface RigaMercato {
  microzona: string | null; fascia: string | null; stato: string | null; prezzo_mq: number | null;
  attivo?: boolean | null; removed_at?: string | null; base_confronto?: string | null; tipo_vendita?: string | null;
}
export interface Riferimento { eur_mq: number | null; n: number; base: string }

function nelCampione(r: RigaMercato, oggi: Date): boolean {
  if (r.prezzo_mq == null || !(r.prezzo_mq > 0)) return false;
  if (r.tipo_vendita === "asta" || r.tipo_vendita === "possibile_asta") return false;
  if ((r.base_confronto ?? "").startsWith("posizione non attendibile")) return false;
  if (r.attivo !== false) return true;
  return !!r.removed_at && (oggi.getTime() - new Date(r.removed_at).getTime()) / 86_400_000 <= STORICO_GIORNI;
}

/**
 * €/mq di rivendita da ristrutturato: mediana degli annunci "nuovo" o "ottimo" della microzona,
 * nella fascia di superficie dell'unità; se sono meno di 3, tutta la microzona nuovo/ottimo;
 * se ancora pochi, tutti gli stati della fascia (dichiarato nella base).
 */
export function riferimentoRivendita(righe: RigaMercato[], microzona: string | null, mq: number | null, oggi = new Date()): Riferimento {
  if (!microzona) return { eur_mq: null, n: 0, base: "annuncio fuori microzona: scrivi tu il prezzo di vendita" };
  const fascia = fasciaDi(mq);
  const zona = righe.filter((r) => r.microzona === microzona && nelCampione(r, oggi));
  const top = zona.filter((r) => r.stato === "nuovo" || r.stato === "ottimo");
  const prova: [RigaMercato[], string][] = [
    [top.filter((r) => r.fascia === fascia), `nuovo/ottimo, fascia ${fascia}`],
    [top, "nuovo/ottimo, tutte le metrature"],
    [zona.filter((r) => r.fascia === fascia), `tutti gli stati, fascia ${fascia} (pochi ristrutturati: prudente)`],
  ];
  for (const [l, base] of prova) {
    if (l.length >= MIN_CAMPIONE) return { eur_mq: Math.round(mediana(l.map((r) => r.prezzo_mq!))!), n: l.length, base: `${microzona}, ${base}` };
  }
  return { eur_mq: null, n: top.length, base: `${microzona}: troppo pochi annunci (${top.length} nuovo/ottimo), scrivi tu il prezzo` };
}

// ------------------------------------------------------------------ conto

export interface Voce { voce: string; importo: number }
export interface Scenario {
  nome: "intero" | "frazionato";
  ricavo: number | null;
  dettaglio_ricavo: { mq: number | null; eur_mq: number | null; valore: number | null }[];
  costi: Voce[];            // senza il prezzo d'acquisto
  costi_totali: number | null;
  investimento: number | null;  // prezzo + costi (tasse escluse)
  tasse: number | null;
  margine: number | null;       // netto, dopo le tasse
  roi_pct: number | null;       // margine / investimento
  roi_annuo_pct: number | null;
  prezzo_max: number | null;    // prezzo d'acquisto che lascia il margine obiettivo
  mancano: string[];            // dati che servono per chiudere il conto
}

const somma = (v: Voce[]) => v.reduce((s, x) => s + x.importo, 0);

/**
 * Imposta di registro: con la rendita catastale è il 9% (prima casa 2%) del valore catastale
 * (rendita × 126, prima casa × 115,5), minimo 1.000 €, più 100 € di ipotecaria e catastale fisse;
 * senza rendita, una percentuale del prezzo.
 */
export function impostaRegistro(p: Pick<Parametri, "rendita_catastale" | "prima_casa" | "imposte_pct">, prezzo: number): number {
  if (p.rendita_catastale != null && p.rendita_catastale > 0) {
    const valore = p.rendita_catastale * (p.prima_casa ? 115.5 : 126);
    return Math.max(1000, valore * (p.prima_casa ? 0.02 : 0.09)) + 100;
  }
  return prezzo * p.imposte_pct / 100;
}

/** Costi che dipendono dal prezzo d'acquisto P (e dal ricavo R per provvigioni). */
function conto(p: Parametri, P: number, R: number, lavoriBase: number, extraFraz: Voce[], nUnita: number) {
  const extra = p.extra.filter((e) => e.importo).reduce((s, e) => s + e.importo, 0);
  const lavori = lavoriBase + extra + somma(extraFraz.filter((v) => v.voce !== "Pratiche, SCIA, accatastamento, oneri"));
  const pratiche = somma(extraFraz.filter((v) => v.voce === "Pratiche, SCIA, accatastamento, oneri"));
  const tecnico = lavori * p.tecnico_pct / 100;
  const imprevisti = lavori * p.imprevisti_pct / 100;
  const imposte = impostaRegistro(p, P);
  const notaio = p.notaio;
  const staging = nUnita * p.home_staging;
  const agenziaA = P * p.agenzia_acquisto_pct / 100;
  const agenziaV = R * p.vendita_pct / 100;
  const gestione = p.mesi * p.gestione_mese;
  // capitale fermo: acquisto per tutto il periodo, lavori in media per metà
  const capitale = P + imposte + notaio + agenziaA + (lavori + tecnico + imprevisti + pratiche) / 2;
  const denaro = capitale * (p.tasso_pct / 100) * (p.mesi / 12);
  const costi: Voce[] = [
    { voce: "Imposta di registro", importo: imposte },
    { voce: "Notaio e tasse fisse", importo: notaio },
    { voce: "Agenzia in acquisto", importo: agenziaA },
    { voce: `Ristrutturazione (${Math.round(p.lavori_mq)} €/mq)`, importo: lavoriBase },
    ...p.extra.filter((e) => e.importo).map((e) => ({ voce: e.voce || "Extra", importo: e.importo })),
    ...extraFraz,
    { voce: "Tecnico / direzione lavori", importo: tecnico },
    { voce: "Imprevisti", importo: imprevisti },
    { voce: nUnita > 1 ? `Home staging (${nUnita} unità)` : "Home staging", importo: staging },
    { voce: "Agenzia in vendita", importo: agenziaV },
    { voce: `Gestione per ${p.mesi} mesi (IMU, utenze...)`, importo: gestione },
    { voce: "Costo del denaro", importo: denaro },
  ].filter((v) => Math.round(v.importo) !== 0);
  const tot = somma(costi);
  const investimento = P + tot;
  const tasse = Math.max(0, R - investimento) * p.tasse_pct / 100;
  const margine = R - investimento - tasse;
  return { costi, tot, investimento, tasse, margine };
}

function prezzoMassimo(p: Parametri, R: number, lavoriBase: number, extraFraz: Voce[], nU: number): number | null {
  const obiettivo = p.margine_obiettivo_pct / 100;
  const ok = (P: number) => { const c = conto(p, P, R, lavoriBase, extraFraz, nU); return c.margine >= obiettivo * c.investimento; };
  if (!ok(0)) return 0;
  let lo = 0, hi = R;
  for (let i = 0; i < 60; i++) { const m = (lo + hi) / 2; if (ok(m)) lo = m; else hi = m; }
  return Math.floor(lo / 1000) * 1000;
}

function chiudi(p: Parametri, nome: Scenario["nome"], dettaglio: Scenario["dettaglio_ricavo"], extraFraz: Voce[], mancano: string[]): Scenario {
  const ricavo = dettaglio.every((d) => d.valore != null) ? dettaglio.reduce((s, d) => s + d.valore!, 0) : null;
  if (!(p.mq != null && p.mq > 0)) mancano.push("superficie");
  const nU = dettaglio.length;
  const vuoto: Scenario = { nome, ricavo, dettaglio_ricavo: dettaglio, costi: [], costi_totali: null, investimento: null, tasse: null,
    margine: null, roi_pct: null, roi_annuo_pct: null, prezzo_max: null, mancano };
  if (!(p.mq != null && p.mq > 0)) return vuoto;
  const lavoriBase = p.mq * p.lavori_mq;
  const P = p.prezzo != null && p.prezzo > 0 ? p.prezzo : null;
  if (P == null) mancano.push("prezzo d'acquisto");
  if (ricavo == null) return { ...vuoto, costi: P != null ? conto(p, P, 0, lavoriBase, extraFraz, nU).costi.filter((v) => v.voce !== "Agenzia in vendita") : [] };
  const prezzo_max = prezzoMassimo(p, ricavo, lavoriBase, extraFraz, nU);
  if (P == null) return { ...vuoto, prezzo_max };
  const c = conto(p, P, ricavo, lavoriBase, extraFraz, nU);
  const roi = c.investimento > 0 ? (c.margine / c.investimento) * 100 : null;
  const anni = Math.max(p.mesi, 1) / 12;
  const roiAnnuo = roi != null && c.margine > -c.investimento ? (Math.pow(1 + roi / 100, 1 / anni) - 1) * 100 : null;
  return { nome, ricavo, dettaglio_ricavo: dettaglio, costi: c.costi, costi_totali: c.tot, investimento: c.investimento,
    tasse: c.tasse, margine: c.margine, roi_pct: roi, roi_annuo_pct: roiAnnuo, prezzo_max, mancano };
}

/**
 * eurMqAuto: €/mq di rivendita proposti dal sito (mediane), uno per l'intero e uno per ogni unità;
 * valgono dove l'utente non ha scritto un valore suo.
 */
export function calcola(p: Parametri, eurMqAuto: { intero: number | null; unita: (number | null)[] }): { intero: Scenario; frazionato: Scenario } {
  // --- intero
  const eurIntero = p.eur_mq_intero ?? eurMqAuto.intero;
  const mancaI: string[] = eurIntero == null ? ["prezzo di vendita €/mq"] : [];
  const intero = chiudi(p, "intero",
    [{ mq: p.mq, eur_mq: eurIntero, valore: p.mq != null && eurIntero != null ? p.mq * eurIntero : null }], [], mancaI);

  // --- frazionato
  const mqs = mqUnita(p);
  const dett = p.unita.map((u, i) => {
    const e = u.eur_mq ?? eurMqAuto.unita[i] ?? null;
    const m = mqs[i];
    return { mq: m, eur_mq: e, valore: m != null && e != null ? m * e : null };
  });
  const mancaF: string[] = dett.some((d) => d.eur_mq == null) ? ["prezzo di vendita di qualche unità"] : [];
  const piu = p.unita.length - 1;
  const extraFraz: Voce[] = [
    { voce: `Impianti e contatori separati (${piu} unità in più)`, importo: piu * p.impianti_unita },
    { voce: `Bagni in più (${piu})`, importo: piu * p.bagno_unita },
    { voce: `Cucine in più (${piu})`, importo: piu * p.cucina_unita },
    { voce: "Tramezzi e nuovi ingressi", importo: p.opere_frazionamento },
    { voce: "Pratiche, SCIA, accatastamento, oneri", importo: p.unita.length * p.pratiche_unita },
  ].filter((v) => v.importo);
  const frazionato = chiudi(p, "frazionato", dett, extraFraz, mancaF);
  return { intero, frazionato };
}
