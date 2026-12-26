/*
 * Radar de Pautas de Imperatriz: envia o token de administração nas chamadas à API.
 *
 * As rotas que gravam dados exigem o header X-Radar-Token quando o servidor
 * define RADAR_ADMIN_TOKEN. Quando o servidor recusa (401), abre a tela "Entrar no Radar".
 * O token digitado fica só no localStorage deste navegador.
 */
(function () {
  'use strict';
  var TOKEN_KEY = 'radar_admin_token';
  var nativeFetch = window.fetch.bind(window);

  function readToken() {
    try { return window.localStorage.getItem(TOKEN_KEY) || ''; } catch (e) { return ''; }
  }

  function saveToken(token) {
    try {
      if (token) { window.localStorage.setItem(TOKEN_KEY, token); }
      else { window.localStorage.removeItem(TOKEN_KEY); }
    } catch (e) { /* armazenamento indisponível: o token vale só nesta chamada */ }
  }

  function isSameOriginApi(url) {
    try {
      var parsed = new URL(url, window.location.href);
      return parsed.origin === window.location.origin && parsed.pathname.indexOf('/api/') === 0;
    } catch (e) {
      return false;
    }
  }

  function withToken(options, token) {
    var opts = Object.assign({}, options || {});
    var headers = new Headers(opts.headers || {});
    if (token) { headers.set('X-Radar-Token', token); }
    opts.headers = headers;
    return opts;
  }

  window.radarClearAdminToken = function () { saveToken(''); };
  window.radarHasAdminToken = function () { return !!readToken(); };
  window.radarSetAdminToken = function (token) { saveToken(String(token || '').trim()); };

  window.fetch = function (input, options) {
    var url = typeof input === 'string' ? input : (input && input.url) || '';
    if (!isSameOriginApi(url)) { return nativeFetch(input, options); }
    return nativeFetch(input, withToken(options, readToken())).then(function (res) {
      // 429: muitas tentativas erradas deste IP; não insiste nem abre a janela.
      if (res.status !== 401) { return res; }
      // Token salvo foi recusado: apaga para não reenviar um token errado a cada chamada.
      saveToken('');
      // Chamadas automáticas (ex.: atualização ao abrir o painel) nunca abrem a janela do token.
      if (options && options.radarSemPrompt) { return res; }
      return pedirToken(readToken() ? '' : 'Esta ação precisa do token de administração do Radar.').then(function (typed) {
        if (!typed) { return res; }
        saveToken(typed);
        return nativeFetch(input, withToken(options, typed));
      });
    });
  };

  // Tela de entrada (no lugar da caixa nativa de prompt): campo de senha, mostra o erro e não trava a página.
  // Várias chamadas recusadas ao mesmo tempo esperam a mesma janela.
  var pedidoAberto = null;
  function pedirToken(mensagem) {
    if (pedidoAberto) { return pedidoAberto; }
    pedidoAberto = new Promise(function (resolve) {
      var fundo = document.createElement('div');
      fundo.id = 'radar-login';
      fundo.setAttribute('role', 'dialog');
      fundo.setAttribute('aria-modal', 'true');
      fundo.setAttribute('aria-labelledby', 'radar-login-titulo');
      fundo.style.cssText = 'position:fixed;inset:0;z-index:2147483000;background:rgba(23,24,27,.55);display:flex;align-items:center;justify-content:center;padding:16px;';
      fundo.innerHTML =
        '<form style="width:100%;max-width:360px;background:#fff;color:#17181b;border-radius:16px;padding:20px;box-shadow:0 24px 60px -24px rgba(23,24,27,.45);font-family:Geist,system-ui,-apple-system,Segoe UI,sans-serif">' +
        '<h2 id="radar-login-titulo" style="margin:0 0 6px;font-size:18px;font-weight:600">Entrar no Radar</h2>' +
        '<p data-msg style="margin:0 0 14px;font-size:13px;line-height:18px;color:#55575e"></p>' +
        '<label style="display:block;font-size:12px;font-weight:600;margin-bottom:6px" for="radar-login-token">Token de administração</label>' +
        '<input id="radar-login-token" type="password" autocomplete="current-password" required style="width:100%;box-sizing:border-box;height:40px;border:1px solid #d6d0c3;border-radius:10px;padding:0 12px;font-size:15px">' +
        '<div style="display:flex;gap:8px;justify-content:flex-end;margin-top:16px">' +
        '<button type="button" data-cancelar style="height:36px;padding:0 14px;border-radius:999px;border:0;background:#e9e5dc;color:#17181b;font-weight:600;cursor:pointer">Cancelar</button>' +
        '<button type="submit" style="height:36px;padding:0 16px;border-radius:999px;border:0;background:#c43d10;color:#fff;font-weight:600;cursor:pointer">Entrar</button>' +
        '</div></form>';
      fundo.querySelector('[data-msg]').textContent = mensagem || 'O token salvo foi recusado. Digite o token de novo.';
      var campo = fundo.querySelector('input');
      function fechar(valor) {
        document.removeEventListener('keydown', aoTeclar, true);
        if (fundo.parentNode) { fundo.parentNode.removeChild(fundo); }
        pedidoAberto = null;
        resolve(valor);
      }
      function aoTeclar(e) { if (e.key === 'Escape') { e.preventDefault(); fechar(''); } }
      fundo.querySelector('form').addEventListener('submit', function (e) {
        e.preventDefault();
        fechar(String(campo.value || '').trim());
      });
      fundo.querySelector('[data-cancelar]').addEventListener('click', function () { fechar(''); });
      fundo.addEventListener('click', function (e) { if (e.target === fundo) { fechar(''); } });
      document.addEventListener('keydown', aoTeclar, true);
      // Diálogo aberto cobre a página: a janela da senha precisa ficar dentro dele.
      (document.querySelector('dialog[open]') || document.body).appendChild(fundo);
      setTimeout(function () { campo.focus(); }, 0);
    });
    return pedidoAberto;
  }
  window.radarPedirToken = pedirToken;
})();
