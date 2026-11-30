// Calcoli della chat "Chiedi ai dati": funzioni pure, senza database né rete,
// così si possono provare con i test (tests/chat/calcoli.test.ts) e Claude non deve fare i conti a mente.
//
// I valori di default sono gli stessi di config.yaml (sezioni analisi e frazionamento):
// se li cambi lì, aggiornali anche qui.

/** Fasce di superficie [min, max) come in config.yaml -> analisi.fasce_mq. */
export const FASCE: Array<[number, number, string]> = [
  [30, 50, "30/50"],
  [50, 70, "50/70"],
  [70, 100, "70/100"],
  [100, 10000, "100+"],
];

/** Sotto questo numero di annunci la mediana della fascia non è affidabile (analisi.min_campione). */
export const MIN_CAMPIONE = 3;

/** Gli annunci tolti dai portali negli ultimi N giorni entrano ancora nelle mediane (analisi.includi_storico_giorni). */
export const STORICO_GIORNI = 180;

/** Costi del frazionamento, come config.yaml -> frazionamento. */
export const COSTI = {
  perdita_superficie_pct: 8, // muri, ingressi, disimpegni persi dividendo l'immobile
  lavori_mq: 650, // ristrutturazione su tutta la superficie
  spese_tecniche_pct: 8, // progettista / direzione lavori, sul totale lavori
  impianti_per_unita: 9000, // contatori, caldaie, allacci
  oneri_per_unita: 3500, // oneri comunali, SCIA, accatastamento
  acquisto_pct: 4, // notaio e imposte sul prezzo d'acquisto
  vendita_pct: 3, // provvigioni sul ricavato
};

export const STATI = ["nuovo", "ottimo", "buono", "da_ristrutturare"] as const;
export type FiltroStato = "tutti" | "nuovo_ottimo" | (typeof STATI)[number];

export function statiDi(filtro: FiltroStato): string[] | null {
  if (filtro === "tutti") return null;
  if (filtro === "nuovo_ottimo") return ["nuovo", "ottimo"];
  return [filtro];
}

export function fasciaDi(mq: number | null | undefined): string | null {
  if (mq == null || !Number.isFinite(mq)) return null;
  for (const [min, max, nome] of FASCE) if (mq >= min && mq < max) return nome;
  return null;
}

export function limitiFascia(nome: string): [number, number] | null {
  const f = FASCE.find((x) => x[2] === nome);
  return f ? [f[0], f[1]] : null;
}

/** Quantile con interpolazione lineare (come pandas): q=0.5 è la mediana. */
export function quantile(valori: number[], q: number): number | null {
  const v = valori.filter((x) => Number.isFinite(x)).sort((a, b) => a - b);
  if (!v.length) return null;
  const pos = (v.length - 1) * q;
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  return v[lo] + (v[hi] - v[lo]) * (pos - lo);
}

export const mediana = (valori: number[]) => quantile(valori, 0.5);

export function statistiche(valori: number[]) {
  const v = valori.filter((x) => Number.isFinite(x));
  return {
    n: v.length,
    mediana: tonda(quantile(v, 0.5)),
    p25: tonda(quantile(v, 0.25)),
    p75: tonda(quantile(v, 0.75)),
    min: v.length ? Math.round(Math.min(...v)) : null,
    max: v.length ? Math.round(Math.max(...v)) : null,
  };
}

const tonda = (x: number | null) => (x == null ? null : Math.round(x));

/**
 * Cosa ha scritto l'utente per indicare un annuncio: un codice ("idealista:35188972"),
 * un link, un numero, oppure un pezzo di indirizzo.
 */
export function interpretaRicerca(testo: string): { uid: string | null; numeri: string[]; testo: string | null } {
  const t = String(testo ?? "").trim();
  const uid = t.match(/^([a-z_.]+):([\w-]+)$/i);
  if (uid) return { uid: `${uid[1].toLowerCase()}:${uid[2]}`, numeri: [uid[2]], testo: null };
  // numeri lunghi (codici annuncio) dentro link o testo; le date e i civici sono più corti
  const numeri = [...new Set(t.match(/\d{6,}/g) ?? [])];
  if (numeri.length) return { uid: null, numeri, testo: null };
  // niente codice: si cerca nell'indirizzo/titolo (tolti i caratteri che confondono il filtro)
  const pulito = t.replace(/https?:\/\/\S+/g, " ").replace(/[,()*%\\"]/g, " ").replace(/\s+/g, " ").trim();
  return { uid: null, numeri: [], testo: pulito.length >= 3 ? pulito.slice(0, 80) : null };
}

/** Trova la microzona a partire da un nome anche parziale ("Borgo Trento m3", "cittadella m1"). */
export function scegliMicrozona(nome: string, zone: string[]): { nome: string } | { errore: string; candidate?: string[] } {
  const norm = (s: string) => s.toLowerCase().replace(/\s+/g, " ").trim();
  const cerca = norm(nome ?? "");
  if (!cerca) return { errore: "manca il nome della microzona" };
  const esatta = zone.find((z) => norm(z) === cerca);
  if (esatta) return { nome: esatta };
  const parole = cerca.split(" ");
  const trovate = zone.filter((z) => {
    const n = norm(z);
    return parole.every((p) => n.includes(p));
  });
  if (trovate.length === 1) return { nome: trovate[0] };
  if (!trovate.length) return { errore: `nessuna microzona corrisponde a "${nome}"` };
  return { errore: `"${nome}" corrisponde a più microzone: indica quale`, candidate: trovate.slice(0, 20) };
}

export type RigaCampione = {
  prezzo_mq?: number | null;
  attivo?: boolean | null;
  removed_at?: string | null;
  base_confronto?: string | null;
};

/**
 * Un annuncio entra in una mediana calcolata dalla chat se entrerebbe in quella del bot:
 * attivo o tolto da poco, con €/mq, e con una posizione attendibile
 * (non all'indirizzo dell'agenzia, zona non da verificare).
 */
export function entraNelCampione(r: RigaCampione, oggi: Date = new Date()): boolean {
  if (r.prezzo_mq == null || !Number.isFinite(Number(r.prezzo_mq)) || Number(r.prezzo_mq) <= 0) return false;
  if ((r.base_confronto ?? "").startsWith("posizione non attendibile")) return false;
  if (r.attivo !== false) return true;
  if (!r.removed_at) return false;
  const giorni = (oggi.getTime() - new Date(r.removed_at).getTime()) / 86_400_000;
  return giorni <= STORICO_GIORNI;
}

export type Riferimento = { mediana_mq: number | null; n: number; base: string };

/**
 * Mediana da usare per una fascia: quella della fascia se ha almeno MIN_CAMPIONE annunci,
 * altrimenti quella della microzona intera (tutte le metrature), dichiarandolo.
 */
export function riferimento(
  fascia: { mediana: number | null; n: number },
  zona: { mediana: number | null; n: number },
  descr: { fascia: string; microzona: string },
): Riferimento {
  if (fascia.mediana != null && fascia.n >= MIN_CAMPIONE) {
    return { mediana_mq: fascia.mediana, n: fascia.n, base: `fascia ${descr.fascia} di ${descr.microzona} (n=${fascia.n})` };
  }
  if (zona.mediana != null && zona.n >= MIN_CAMPIONE) {
    return {
      mediana_mq: zona.mediana,
      n: zona.n,
      base: `microzona ${descr.microzona} intera (n=${zona.n}): la fascia ${descr.fascia} ha solo ${fascia.n} annunci. ` +
        "Le unità piccole di solito valgono un po' di più al mq, quindi la stima è prudente.",
    };
  }
  return {
    mediana_mq: null,
    n: Math.max(fascia.n, zona.n),
    base: `dati insufficienti: fascia ${descr.fascia} n=${fascia.n}, microzona intera n=${zona.n} (servono almeno ${MIN_CAMPIONE} annunci)`,
  };
}

export type ParametriConto = {
  mq: number | null; // superficie commerciale dell'immobile da frazionare
  prezzo: number | null; // prezzo d'acquisto (richiesto o offerta)
  n_unita: number;
  mq_unita: number; // superficie di ogni unità ricavata
  mediana_mq: number; // €/mq di vendita delle unità
  lavori_mq?: number | null;
  margine_obiettivo_pct?: number | null;
};

/**
 * Conto del frazionamento:
 *   valore dopo = n unità × mq unità × mediana €/mq
 *   margine lordo = valore dopo − prezzo d'acquisto
 *   margine netto = valore dopo − (prezzo + lavori + spese tecniche + impianti + oneri + notaio + provvigioni)
 * più il prezzo massimo d'acquisto che lascia il margine netto obiettivo (in % sull'investimento).
 */
export function contoFrazionamento(p: ParametriConto) {
  const c = COSTI;
  const valoreUnita = p.mq_unita * p.mediana_mq;
  const valore = p.n_unita * valoreUnita;
  const out: Record<string, unknown> = {
    n_unita: p.n_unita,
    mq_unita: arr(p.mq_unita, 1),
    mediana_mq_usata: Math.round(p.mediana_mq),
    valore_unita: Math.round(valoreUnita),
    valore_dopo: Math.round(valore),
  };
  if (p.prezzo != null && p.prezzo > 0) {
    out.prezzo_acquisto = Math.round(p.prezzo);
    out.margine_lordo = Math.round(valore - p.prezzo);
    out.margine_lordo_pct = arr((valore / p.prezzo - 1) * 100, 1);
  }
  if (p.mq == null || p.mq <= 0) {
    out.nota_costi = "senza la superficie dell'immobile non posso stimare i lavori";
    return out;
  }
  const lavoriMq = p.lavori_mq ?? c.lavori_mq;
  const lavori = p.mq * lavoriMq;
  const tecniche = lavori * c.spese_tecniche_pct / 100;
  const impianti = p.n_unita * c.impianti_per_unita;
  const oneri = p.n_unita * c.oneri_per_unita;
  const vendita = valore * c.vendita_pct / 100;
  // costi che non dipendono dal prezzo d'acquisto
  const fissi = lavori + tecniche + impianti + oneri + vendita;
  out.costi = {
    lavori: Math.round(lavori),
    lavori_mq: lavoriMq,
    spese_tecniche: Math.round(tecniche),
    impianti: Math.round(impianti),
    oneri_comunali_e_pratiche: Math.round(oneri),
    provvigioni_vendita: Math.round(vendita),
  };
  if (p.prezzo != null && p.prezzo > 0) {
    const acquisto = p.prezzo * c.acquisto_pct / 100;
    const investimento = p.prezzo + acquisto + fissi;
    (out.costi as Record<string, number>).notaio_e_imposte_acquisto = Math.round(acquisto);
    out.costi_totali = Math.round(acquisto + fissi);
    out.investimento_totale = Math.round(investimento);
    out.margine_netto = Math.round(valore - investimento);
    out.margine_netto_pct_su_investimento = arr((valore / investimento - 1) * 100, 1);
  } else {
    out.costi_esclusi_acquisto = Math.round(fissi);
  }
  const m = (p.margine_obiettivo_pct ?? 20) / 100;
  // valore − fissi − P·(1+acq) = m·(P·(1+acq) + fissi)  =>  P = (valore − fissi·(1+m)) / ((1+acq)·(1+m))
  const prezzoMax = (valore - fissi * (1 + m)) / ((1 + c.acquisto_pct / 100) * (1 + m));
  out.margine_obiettivo_pct = Math.round(m * 1000) / 10;
  out.prezzo_massimo_acquisto = prezzoMax > 0 ? Math.round(prezzoMax / 1000) * 1000 : 0;
  return out;
}

const arr = (x: number, cifre: number) => Math.round(x * 10 ** cifre) / 10 ** cifre;

/** Superficie di ogni unità: data dall'utente, oppure la superficie meno la perdita per muri/ingressi, divisa per n. */
export function mqUnita(mq: number | null, n: number, mqUnitaDato: number | null): number | null {
  if (mqUnitaDato != null && mqUnitaDato > 0) return mqUnitaDato;
  if (mq == null || mq <= 0 || n < 1) return null;
  return (mq * (1 - COSTI.perdita_superficie_pct / 100)) / n;
}

// ---------------------------------------------------------------- geografia (coordinate lon/lat come GeoJSON)
type Anello = number[][];
export type Geometria = { type: string; coordinates: unknown };

function poligoni(g: Geometria): Anello[][] {
  if (g?.type === "Polygon") return [g.coordinates as Anello[]];
  if (g?.type === "MultiPolygon") return g.coordinates as Anello[][];
  return [];
}

function dentroAnello(x: number, y: number, anello: Anello): boolean {
  let dentro = false;
  for (let i = 0, j = anello.length - 1; i < anello.length; j = i++) {
    const [xi, yi] = anello[i], [xj, yj] = anello[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) dentro = !dentro;
  }
  return dentro;
}

/** Il punto (lon, lat) è dentro il poligono? (i buchi contano: un punto nel buco è fuori) */
export function puntoDentro(lon: number, lat: number, g: Geometria): boolean {
  return poligoni(g).some(([esterno, ...buchi]) =>
    !!esterno && dentroAnello(lon, lat, esterno) && !buchi.some((b) => dentroAnello(lon, lat, b))
  );
}

/** Distanza approssimata in metri tra due punti vicini (lon, lat). */
export function distanzaM(lon1: number, lat1: number, lon2: number, lat2: number): number {
  const kx = 111_320 * Math.cos(((lat1 + lat2) / 2) * Math.PI / 180);
  return Math.hypot((lon2 - lon1) * kx, (lat2 - lat1) * 110_540);
}

/** Distanza in metri dal punto al bordo del poligono (0 se è dentro). */
export function distanzaDaZona(lon: number, lat: number, g: Geometria): number {
  if (puntoDentro(lon, lat, g)) return 0;
  const kx = 111_320 * Math.cos(lat * Math.PI / 180), ky = 110_540;
  let min = Infinity;
  for (const poli of poligoni(g)) {
    for (const anello of poli) {
      for (let i = 1; i < anello.length; i++) {
        const ax = (anello[i - 1][0] - lon) * kx, ay = (anello[i - 1][1] - lat) * ky;
        const bx = (anello[i][0] - lon) * kx, by = (anello[i][1] - lat) * ky;
        const dx = bx - ax, dy = by - ay;
        const l2 = dx * dx + dy * dy;
        const t = l2 ? Math.max(0, Math.min(1, -(ax * dx + ay * dy) / l2)) : 0;
        min = Math.min(min, Math.hypot(ax + t * dx, ay + t * dy));
      }
    }
  }
  return min;
}

/** Stesso comune? ("San Giovanni Lupatoto" = "san giovanni lupatoto", "Verona" = "Comune di Verona") */
export function stessoComune(a: string | undefined | null, b: string | undefined | null): boolean {
  const n = (s: string) => s.toLowerCase().replace(/^comune di\s+/, "").replace(/[^a-zà-ù]/g, "");
  return !!a && !!b && n(a) === n(b);
}

/**
 * Un link è sicuro da leggere? Solo http(s) verso un nome di dominio pubblico:
 * niente indirizzi IP, porte particolari, localhost o nomi interni.
 */
export function linkLeggibile(testo: string): URL | null {
  let u: URL;
  try {
    u = new URL(String(testo ?? "").trim());
  } catch {
    return null;
  }
  if (u.protocol !== "https:" && u.protocol !== "http:") return null;
  if (u.username || u.password || u.port) return null;
  const h = u.hostname.toLowerCase();
  if (!h.includes(".") || /^[\d.]+$/.test(h) || h.includes(":") || h.startsWith("[")) return null;
  if (/(^|\.)(localhost|local|internal|lan|home|corp|supabase\.co|supabase\.in)$/.test(h)) return null;
  return u;
}

/** Testo leggibile di una pagina HTML: titolo, descrizione, dati strutturati (JSON-LD) e testo visibile. */
export function testoDaHtml(html: string, max = 9000): { titolo: string; descrizione: string; dati: string; testo: string } {
  const meta = (nome: string) =>
    html.match(new RegExp(`<meta[^>]+(?:name|property)=["']${nome}["'][^>]*content=["']([^"']*)["']`, "i"))?.[1] ?? "";
  const titolo = decodifica(html.match(/<title[^>]*>([\s\S]*?)<\/title>/i)?.[1] ?? meta("og:title")).trim();
  const descrizione = decodifica(meta("description") || meta("og:description")).trim();
  const dati = [...html.matchAll(/<script[^>]+application\/ld\+json[^>]*>([\s\S]*?)<\/script>/gi)]
    .map((m) => m[1].trim()).join("\n").slice(0, 4000);
  const testo = decodifica(
    html.replace(/<(script|style|noscript|svg|head)[\s\S]*?<\/\1>/gi, " ")
      .replace(/<br\s*\/?>|<\/(p|div|li|h\d|tr|section)>/gi, "\n")
      .replace(/<[^>]+>/g, " "),
  ).replace(/[ \t ]+/g, " ").replace(/\s*\n\s*/g, "\n").replace(/\n{2,}/g, "\n").trim().slice(0, max);
  return { titolo, descrizione, dati, testo };
}

function decodifica(s: string): string {
  const nomi: Record<string, string> = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " ", egrave: "è", agrave: "à", ograve: "ò", ugrave: "ù", igrave: "ì", eacute: "é", euro: "€", sup2: "²", ndash: "–", mdash: "—", deg: "°", rsquo: "’", laquo: "«", raquo: "»" };
  return s.replace(/&(#x[\da-f]+|#\d+|\w+);/gi, (m, c: string) => {
    if (c[0] === "#") {
      const n = c[1] === "x" || c[1] === "X" ? parseInt(c.slice(2), 16) : parseInt(c.slice(1), 10);
      return Number.isFinite(n) && n > 0 && n < 0x110000 ? String.fromCodePoint(n) : m;
    }
    return nomi[c.toLowerCase()] ?? m;
  });
}
