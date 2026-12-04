/*
 * Feed guardado no aparelho (painel_guardado.js).
 *
 * O último feed que chegou do servidor (pautas ativas, estatísticas e cascata) fica no Cache
 * Storage do navegador/app instalado. Ao abrir, painel_nucleo.js mostra esse feed na hora e
 * depois troca pelo do servidor. Arquivar ou restaurar atualiza a cópia guardada na mesma hora.
 * O service worker (sw.js) também renova esta cópia quando chega a notificação de pautas novas,
 * então ao tocar na notificação o feed já abre com elas.
 *
 * Mesma chave e formato usados em sw.js: { pautas, stats, cascata, salvo_em }.
 */
const FEED_GUARDADO_CACHE = 'radar-feed-v1';
const FEED_GUARDADO_CHAVE = '/__radar/feed-guardado';

function feedGuardadoDisponivel() {
  return typeof caches !== 'undefined' && window.isSecureContext !== false;
}

async function feedGuardadoLer() {
  if (!feedGuardadoDisponivel()) return null;
  try {
    const cache = await caches.open(FEED_GUARDADO_CACHE);
    const res = await cache.match(FEED_GUARDADO_CHAVE);
    if (!res) return null;
    const dados = await res.json();
    return dados && Array.isArray(dados.pautas) ? dados : null;
  } catch (err) {
    console.warn('Feed guardado indisponível.', err);
    return null;
  }
}

let feedGuardadoUltimo = null;

async function feedGuardadoSalvar(parte) {
  if (!feedGuardadoDisponivel()) return;
  try {
    const base = feedGuardadoUltimo || (await feedGuardadoLer()) || {};
    const dados = Object.assign({}, base, parte, { salvo_em: new Date().toISOString() });
    feedGuardadoUltimo = dados;
    const cache = await caches.open(FEED_GUARDADO_CACHE);
    await cache.put(FEED_GUARDADO_CHAVE, new Response(JSON.stringify(dados), {
      headers: { 'Content-Type': 'application/json; charset=utf-8' },
    }));
  } catch (err) {
    console.warn('Não foi possível guardar o feed no aparelho.', err);
  }
}

/* Chamado ao arquivar/restaurar: a cópia guardada passa a ter só as pautas ativas da tela. */
function feedGuardadoAtualizarPautas(pautas) {
  if (!Array.isArray(pautas)) return;
  feedGuardadoSalvar({ pautas: pautas.slice() });
}
