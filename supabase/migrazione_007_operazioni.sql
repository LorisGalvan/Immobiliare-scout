-- Calcolo operazione (scheda "Calcolo operazione" del sito): i numeri scritti a mano per ogni immobile
-- (prezzo d'offerta, €/mq lavori, extra, costi del frazionamento, prezzi di vendita...).
-- Si può eseguire più volte: crea solo ciò che manca. La applica il workflow "Aggiorna database".
--
-- Come la pipeline, NON dipende dalla tabella annunci: l'aggiornamento giornaliero del bot non la tocca.

create table if not exists public.operazioni (
  uid           text primary key,
  territorio    text,
  -- tutti i valori della scheda (vedi web/src/lib/operazione.ts -> Parametri); i mancanti restano di default
  parametri     jsonb not null default '{}'::jsonb,
  aggiornato    timestamptz default now(),
  aggiornato_da text default (auth.jwt() ->> 'email')
);

alter table public.operazioni enable row level security;

-- Del team: tutti gli utenti invitati la leggono e la modificano.
drop policy if exists operazioni_lettura on public.operazioni;
create policy operazioni_lettura on public.operazioni for select to authenticated using (true);
drop policy if exists operazioni_scrittura on public.operazioni;
create policy operazioni_scrittura on public.operazioni for all to authenticated using (true) with check (true);

grant select, insert, update, delete on public.operazioni to authenticated;
