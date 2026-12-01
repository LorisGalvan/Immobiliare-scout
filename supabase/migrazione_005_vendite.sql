-- Trend vendite: immobili spariti da tutti i portali (pagina "Trend vendite" del sito).
-- Si può eseguire più volte: crea solo ciò che manca.
-- Viene applicata da sola dal workflow "Aggiorna database" a ogni push su main.
--
-- La fonte vera è l'archivio del bot (non cancella mai nulla): a ogni giro il bot
-- ripubblica qui tutti gli immobili spariti, quindi lo storico non si perde con l'aggiornamento
-- giornaliero. Un immobile che torna online (stesso annuncio o ripubblicato) esce da solo.

create table if not exists public.vendite (
  uid              text primary key,
  territorio       text not null,
  comune           text,
  microzona        text,
  tipologia        text,
  fascia           text,
  mq               numeric,
  locali           int,
  piano            text,
  stato            text,
  privato          boolean,
  agenzia          text,
  titolo           text,
  indirizzo        text,
  url              text,
  source           text,
  fonti            jsonb default '[]'::jsonb,   -- portali su cui era pubblicato
  lat              double precision,
  lon              double precision,
  prezzo_iniziale  numeric,                     -- prima richiesta vista
  prezzo_finale    numeric,                     -- ultima richiesta prima di sparire
  prezzo_mq_finale numeric,
  ribasso_pct      numeric,                     -- da iniziale a finale
  n_ribassi        int,
  first_seen       date,                        -- pubblicato / visto la prima volta
  last_seen        date,                        -- ultimo giro in cui c'era
  removed_at       date,                        -- primo giro completo in cui non c'era più
  giorni_online    int,
  doppioni         jsonb default '[]'::jsonb,
  run_id           text,
  aggiornato       timestamptz default now()
);
create index if not exists vendite_terr_idx on public.vendite (territorio, removed_at desc);

-- Quando ogni fonte è stata letta per intero l'ultima volta (solo i giri completi segnano i rimossi)
create table if not exists public.controlli_fonti (
  territorio      text not null,
  fonte           text not null,
  ultimo_giro     date,
  ultimo_completo date,
  rimossi_totali  int,
  run_id          text,
  primary key (territorio, fonte)
);

alter table public.vendite         enable row level security;
alter table public.controlli_fonti enable row level security;
drop policy if exists vendite_lettura on public.vendite;
create policy vendite_lettura on public.vendite for select to authenticated using (true);
drop policy if exists controlli_fonti_lettura on public.controlli_fonti;
create policy controlli_fonti_lettura on public.controlli_fonti for select to authenticated using (true);
grant select on public.vendite to authenticated;
grant select on public.controlli_fonti to authenticated;
