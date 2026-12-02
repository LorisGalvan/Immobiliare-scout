-- Comune di ogni annuncio (Verona, Villafranca di Verona, San Giovanni Lupatoto…):
-- serve al menu dei comuni in alto a destra nel sito.
-- Si può eseguire più volte. Viene applicata da sola dal workflow "Aggiorna database" a ogni push su main.
-- Finché manca, il bot pubblica senza questa colonna e il sito ricava il comune dalla microzona.
alter table public.annunci add column if not exists comune text;
