-- Marca de alteração para o espelho local (src/espelho_tabelas.py).
-- Com ela o servidor baixa só as pautas e pendências que mudaram, em vez da tabela inteira
-- a cada leitura, o que estourou a cota de tráfego do plano grátis em dez/2026.
-- Aditivo e idempotente: as linhas existentes recebem a hora em que a migração rodar.

CREATE OR REPLACE FUNCTION public.radar_marcar_atualizado_em()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    NEW.atualizado_em := now();
    RETURN NEW;
END;
$$;

ALTER TABLE public.pautas ADD COLUMN IF NOT EXISTS atualizado_em TIMESTAMPTZ NOT NULL DEFAULT now();
CREATE INDEX IF NOT EXISTS idx_pautas_atualizado_em ON public.pautas (atualizado_em);
DROP TRIGGER IF EXISTS trg_pautas_atualizado_em ON public.pautas;
CREATE TRIGGER trg_pautas_atualizado_em
    BEFORE INSERT OR UPDATE ON public.pautas
    FOR EACH ROW EXECUTE FUNCTION public.radar_marcar_atualizado_em();

ALTER TABLE public.pendencias_apuracao ADD COLUMN IF NOT EXISTS atualizado_em TIMESTAMPTZ NOT NULL DEFAULT now();
CREATE INDEX IF NOT EXISTS idx_pendencias_apuracao_atualizado_em ON public.pendencias_apuracao (atualizado_em);
DROP TRIGGER IF EXISTS trg_pendencias_apuracao_atualizado_em ON public.pendencias_apuracao;
CREATE TRIGGER trg_pendencias_apuracao_atualizado_em
    BEFORE INSERT OR UPDATE ON public.pendencias_apuracao
    FOR EACH ROW EXECUTE FUNCTION public.radar_marcar_atualizado_em();

COMMENT ON COLUMN public.pautas.atualizado_em IS 'Hora da última gravação (gatilho). Usada pelo espelho local para baixar só o que mudou.';
COMMENT ON COLUMN public.pendencias_apuracao.atualizado_em IS 'Hora da última gravação (gatilho). Usada pelo espelho local para baixar só o que mudou.';
