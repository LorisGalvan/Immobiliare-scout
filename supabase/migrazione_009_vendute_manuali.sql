-- Case segnate "Venduta" a mano dal team (pulsante nelle liste, nella scheda e nella Pipeline).
-- Si può eseguire più volte: crea solo ciò che manca. La applica il workflow "Aggiorna database".
--
-- Come pipeline e operazioni NON dipende dalla tabella annunci: l'aggiornamento giornaliero del bot
-- non la tocca. "Annulla" = cancellare la riga. Nella pagina Trend vendite queste case contano come
-- vendite confermate, anche se l'annuncio è ancora online.

create table if not exists public.vendute_manuali (
  uid            text primary key,
  territorio     text,
  comune         text,
  -- foto dell'annuncio quando è stato segnato (indirizzo, microzona, mq, prezzo chiesto, link...)
  scheda         jsonb not null default '{}'::jsonb,
  data_vendita   date not null default current_date,
  -- prezzo a cui è stata venduta davvero, se lo si sa (rogito, agenzia, vicini...)
  prezzo_vendita numeric,
  nota           text,
  segnato        timestamptz default now(),
  segnato_da     text default (auth.jwt() ->> 'email')
);

alter table public.vendute_manuali enable row level security;

-- Del team: tutti gli utenti invitati la leggono e la modificano.
drop policy if exists vendute_manuali_lettura on public.vendute_manuali;
create policy vendute_manuali_lettura on public.vendute_manuali for select to authenticated using (true);
drop policy if exists vendute_manuali_scrittura on public.vendute_manuali;
create policy vendute_manuali_scrittura on public.vendute_manuali for all to authenticated using (true) with check (true);

grant select, insert, update, delete on public.vendute_manuali to authenticated;
