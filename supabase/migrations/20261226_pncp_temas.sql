-- Tema do contrato corrigido pela redação (POST /api/pncp/tema). Tabela própria para a sincronização
-- do PNCP não apagar. Aditivo e idempotente; acesso só pelo backend (RLS sem policy).

CREATE TABLE IF NOT EXISTS public.pncp_temas (
    numero_controle_pncp TEXT PRIMARY KEY,
    categoria TEXT NOT NULL,
    atualizado_em TEXT NOT NULL
);

ALTER TABLE public.pncp_temas ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.pncp_temas FROM anon, authenticated;
