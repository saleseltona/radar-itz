-- Feed de pautas em cascata geográfica (src/feed_cascata.py, src/geo_classificador.py).
-- Aditivo e idempotente: pode ser rodado mais de uma vez. Não altera a pontuação editorial.

ALTER TABLE public.pautas ADD COLUMN IF NOT EXISTS nivel_geografico TEXT DEFAULT '';
ALTER TABLE public.pautas ADD COLUMN IF NOT EXISTS municipio TEXT DEFAULT '';
ALTER TABLE public.pautas ADD COLUMN IF NOT EXISTS motivo_fallback TEXT DEFAULT '';
ALTER TABLE public.pautas ADD COLUMN IF NOT EXISTS por_que_importa_para_imperatriz TEXT DEFAULT '';

COMMENT ON COLUMN public.pautas.nivel_geografico IS 'N1 Imperatriz, N2a núcleo da Região Tocantina, N2b demais da região metropolitana, N3 Maranhão, N4 nacional, A_CONFIRMAR escopo a confirmar';
COMMENT ON COLUMN public.pautas.motivo_fallback IS 'Por que a pauta entrou no feed pelo fallback (vazio quando entrou por Imperatriz em 24 h)';

CREATE INDEX IF NOT EXISTS idx_pautas_nivel_geografico ON public.pautas (nivel_geografico);

ALTER TABLE public.execucoes ADD COLUMN IF NOT EXISTS nivel_geografico_usado TEXT DEFAULT '';
ALTER TABLE public.execucoes ADD COLUMN IF NOT EXISTS janela_horas_usada INTEGER DEFAULT 0;
ALTER TABLE public.execucoes ADD COLUMN IF NOT EXISTS pautas_validas_feed INTEGER DEFAULT 0;
