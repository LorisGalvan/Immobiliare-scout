-- Negozi, uffici e laboratori da trasformare in casa (pagina "Negozi da convertire" del sito).
-- Stanno nella tabella annunci con tipo_vendita = 'commerciale' e non entrano nelle mediane delle case.
-- Si può eseguire più volte. Viene applicata da sola dal workflow "Aggiorna database" a ogni push su main.
-- Finché manca, il bot li pubblica senza la stima del cambio d'uso.
alter table public.annunci add column if not exists categoria text;
alter table public.annunci add column if not exists indizi_conversione jsonb default '[]'::jsonb;
alter table public.annunci add column if not exists costo_conversione numeric;
alter table public.annunci add column if not exists margine_stimato numeric;
alter table public.annunci add column if not exists margine_pct numeric;
