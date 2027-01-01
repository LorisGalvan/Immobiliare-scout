-- Quante volte il prezzo di un annuncio è sceso (ordine "Sconto e trattabilità" delle Occasioni).
-- Si può eseguire più volte. Viene applicata da sola dal workflow "Aggiorna database" a ogni push su main.
-- Finché manca, il bot pubblica senza e il sito conta un ribasso solo.
alter table public.annunci add column if not exists n_ribassi int;
