-- Pipeline degli immobili interessanti (pagina "Pipeline" del sito).
-- Si può eseguire più volte: non cancella nulla, crea solo ciò che manca.
-- Viene applicata da sola dal workflow "Aggiorna database" a ogni push su main.
--
-- Le righe NON dipendono dalla tabella annunci: il bot ogni giorno toglie gli annunci
-- spariti dai portali, ma fase, note e "foto" dell'annuncio (scheda) restano qui.

create table if not exists public.pipeline (
  uid            text primary key,
  territorio     text,
  fase           text not null default 'da_analizzare'
                 check (fase in ('da_analizzare','da_visitare','visitato','offerta','comprato','scartato')),
  -- foto dell'annuncio quando è entrato (indirizzo, prezzo, mq, link...): resta anche se l'annuncio sparisce
  scheda         jsonb not null default '{}'::jsonb,
  prossimo_passo text,
  entrato        timestamptz default now(),
  aggiornato     timestamptz default now(),
  aggiornato_da  text default (auth.jwt() ->> 'email')
);

create table if not exists public.pipeline_note (
  id         bigserial primary key,
  uid        text not null,
  user_id    uuid not null default auth.uid() references auth.users(id) on delete cascade,
  user_email text default (auth.jwt() ->> 'email'),
  testo      text not null,
  -- fase in cui era l'immobile quando è stata scritta la nota
  fase       text,
  creato     timestamptz default now()
);
create index if not exists pipeline_note_uid_idx on public.pipeline_note (uid, creato desc);

alter table public.pipeline      enable row level security;
alter table public.pipeline_note enable row level security;

-- La pipeline è del team: tutti gli utenti invitati la leggono e la modificano.
drop policy if exists pipeline_lettura on public.pipeline;
create policy pipeline_lettura on public.pipeline for select to authenticated using (true);
drop policy if exists pipeline_scrittura on public.pipeline;
create policy pipeline_scrittura on public.pipeline for all to authenticated using (true) with check (true);

-- Note: tutti leggono, ognuno scrive e cancella solo le proprie.
drop policy if exists pipeline_note_lettura on public.pipeline_note;
create policy pipeline_note_lettura on public.pipeline_note for select to authenticated using (true);
drop policy if exists pipeline_note_scrittura on public.pipeline_note;
create policy pipeline_note_scrittura on public.pipeline_note for insert to authenticated with check (user_id = auth.uid());
drop policy if exists pipeline_note_cancella on public.pipeline_note;
create policy pipeline_note_cancella on public.pipeline_note for delete to authenticated using (user_id = auth.uid());

grant select, insert, update, delete on public.pipeline to authenticated;
grant select, insert, delete on public.pipeline_note to authenticated;
grant usage, select on sequence public.pipeline_note_id_seq to authenticated;

-- Primo avvio: porta nella pipeline gli annunci già segnati Interessante / Visitato / In trattativa,
-- con la loro nota. Le volte successive non fa nulla (on conflict / not exists).
insert into public.pipeline (uid, territorio, fase, scheda, entrato, aggiornato, aggiornato_da)
select distinct on (v.uid)
  v.uid, a.territorio,
  case v.stato when 'visitato' then 'visitato' when 'in_trattativa' then 'offerta' else 'da_analizzare' end,
  coalesce(jsonb_build_object(
    'indirizzo', a.indirizzo, 'titolo', a.titolo, 'microzona', a.microzona, 'fascia', a.fascia,
    'prezzo', a.prezzo, 'mq', a.mq, 'prezzo_mq', a.prezzo_mq, 'scostamento_pct', a.scostamento_pct,
    'url', a.url, 'source', a.source, 'agenzia', a.agenzia, 'privato', a.privato, 'piano', a.piano
  ), '{}'::jsonb),
  v.aggiornato, v.aggiornato, v.user_email
from public.valutazioni v
left join public.annunci a on a.uid = v.uid
where v.stato in ('interessante','visitato','in_trattativa')
order by v.uid, v.aggiornato desc
on conflict (uid) do nothing;

insert into public.pipeline_note (uid, user_id, user_email, testo, fase, creato)
select v.uid, v.user_id, v.user_email, trim(v.nota), p.fase, v.aggiornato
from public.valutazioni v
join public.pipeline p on p.uid = v.uid
where coalesce(trim(v.nota), '') <> ''
  and not exists (select 1 from public.pipeline_note n
                  where n.uid = v.uid and n.user_id = v.user_id and n.testo = trim(v.nota));
