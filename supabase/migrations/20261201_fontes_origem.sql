-- Origem da fonte: 'csv' (fontes.csv do repositório) ou 'painel' (cadastrada pelo painel/CLI).
-- O fontes.csv do Render é apagado a cada deploy; com esta coluna a coleta lê do banco as fontes
-- cadastradas pelo painel. Aditivo e idempotente.

ALTER TABLE public.fontes ADD COLUMN IF NOT EXISTS origem TEXT DEFAULT 'csv';

COMMENT ON COLUMN public.fontes.origem IS 'csv = veio do fontes.csv; painel = cadastrada pelo painel/CLI e lida do banco a cada coleta';
