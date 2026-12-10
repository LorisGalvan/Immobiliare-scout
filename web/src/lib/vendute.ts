// Case segnate "Venduta" a mano dal team (tabella vendute_manuali, migrazione 009).
// Qui solo i conti, senza React né Supabase: così si provano con i test (tests/sito/vendute.test.ts).
import type { Annuncio, RigaVendita, SchedaPipeline, SchedaVenduta, VendutaManuale, Venduto } from "./types";

const oggi = () => new Date().toISOString().slice(0, 10);

export function schedaVendutaDa(a: Annuncio): SchedaVenduta {
  return {
    indirizzo: a.indirizzo, titolo: a.titolo, microzona: a.microzona, fascia: a.fascia, mq: a.mq, locali: a.locali,
    piano: a.piano, stato: a.stato, privato: a.privato, agenzia: a.agenzia, url: a.url, source: a.source,
    lat: a.lat, lon: a.lon, prezzo: a.prezzo, prezzo_iniziale: a.prezzo_iniziale ?? a.prezzo, prezzo_mq: a.prezzo_mq,
    ribasso_pct: a.ribasso_pct, first_seen: a.first_seen ?? a.data_pubblicazione, last_seen: a.last_seen,
  };
}

/** Per un immobile della Pipeline che non è più tra gli annunci: si usa la sua scheda. */
export function schedaVendutaDaPipeline(s: SchedaPipeline, entrato?: string | null): SchedaVenduta {
  return {
    indirizzo: s.indirizzo, titolo: s.titolo, microzona: s.microzona, fascia: s.fascia, mq: s.mq, piano: s.piano,
    privato: s.privato, agenzia: s.agenzia, url: s.url, source: s.source, prezzo: s.prezzo, prezzo_iniziale: s.prezzo,
    prezzo_mq: s.prezzo_mq, first_seen: entrato ? entrato.slice(0, 10) : null,
  };
}

const giorniTra = (da: string, a: string) =>
  Math.max(0, Math.round((new Date(a.slice(0, 10) + "T00:00:00").getTime() - new Date(da.slice(0, 10) + "T00:00:00").getTime()) / 86400000));

/** Una vendita segnata a mano come riga della pagina Trend vendite. */
export function rigaDaManuale(m: VendutaManuale, territorio: string): RigaVendita {
  const s = m.scheda ?? {};
  const finale = s.prezzo ?? null;
  const mqPrezzo = m.prezzo_vendita ?? finale;
  const iniziale = s.prezzo_iniziale ?? finale;
  const ribasso = iniziale && finale && iniziale !== finale ? ((finale - iniziale) / iniziale) * 100 : (s.ribasso_pct ?? null);
  return {
    uid: m.uid, territorio: m.territorio ?? territorio, comune: m.comune, microzona: s.microzona ?? null,
    tipologia: s.tipologia ?? null, fascia: s.fascia ?? null, mq: s.mq ?? null, locali: s.locali ?? null,
    piano: s.piano ?? null, stato: s.stato ?? null, privato: s.privato ?? null, agenzia: s.agenzia ?? null,
    titolo: s.titolo ?? null, indirizzo: s.indirizzo ?? null, url: s.url ?? null, source: s.source ?? null,
    fonti: s.source ? [s.source] : [], lat: s.lat ?? null, lon: s.lon ?? null,
    prezzo_iniziale: iniziale, prezzo_finale: finale,
    prezzo_mq_finale: mqPrezzo && s.mq ? Math.round(mqPrezzo / s.mq) : (s.prezzo_mq ?? null),
    ribasso_pct: ribasso, n_ribassi: ribasso != null && ribasso < 0 ? 1 : 0,
    first_seen: s.first_seen ?? null, last_seen: s.last_seen ?? null, removed_at: m.data_vendita,
    giorni_online: s.first_seen ? giorniTra(s.first_seen, m.data_vendita) : null, doppioni: [], confermata: m,
  };
}

/**
 * Le righe della pagina Trend vendite: quelle che il bot ha visto sparire dai portali più quelle
 * segnate a mano. Se il bot ha già la stessa casa, resta una riga sola, segnata come confermata
 * (con la data e, se c'è, il prezzo di vendita veri).
 */
export function unisciVendite(bot: Venduto[], manuali: VendutaManuale[], territorio: string): RigaVendita[] {
  const perUid = new Map(manuali.filter((m) => !m.territorio || m.territorio === territorio).map((m) => [m.uid, m]));
  const out: RigaVendita[] = bot.map((r) => {
    const m = perUid.get(r.uid);
    if (!m) return r;
    perUid.delete(r.uid);
    const mq = m.prezzo_vendita && r.mq ? Math.round(m.prezzo_vendita / r.mq) : r.prezzo_mq_finale;
    return { ...r, removed_at: m.data_vendita, prezzo_mq_finale: mq, confermata: m };
  });
  for (const m of perUid.values()) out.push(rigaDaManuale(m, territorio));
  return out.sort((a, b) => b.removed_at.localeCompare(a.removed_at));
}

/** uid delle case segnate vendute (per nasconderle dalle liste). */
export const uidVendute = (manuali: VendutaManuale[]) => new Set(manuali.map((m) => m.uid));

/** Data di oggi nel formato del campo data (AAAA-MM-GG). */
export const dataOggi = oggi;
