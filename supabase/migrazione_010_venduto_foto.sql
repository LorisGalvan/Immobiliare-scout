-- Trend vendite: immobili con la scritta "VENDUTO" sulla foto principale (letta dal bot).
-- L'annuncio è ancora online ma l'agenzia l'ha venduto: conta come venduto dal giorno del controllo.
-- Si può eseguire più volte. La applica il workflow "Aggiorna database".
alter table public.vendite add column if not exists venduto_foto boolean default false;
