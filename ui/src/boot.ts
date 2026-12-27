/* Aplica tema, tamanho do texto e contraste antes de a página ser desenhada (sem piscar). Quem grava é js/core/prefs.js. */
try {
  const attrs = JSON.parse(localStorage.getItem('tb_html') || '{}');
  for (const k in attrs) document.documentElement.setAttribute(k, attrs[k]);
} catch {
  /* sem armazenamento local: fica o visual padrão */
}

/* A rede caiu no meio da abertura: sem isto, a página ficaria em branco até alguém recarregar. */
addEventListener(
  'error',
  e => {
    const el = e.target,
      app = document.getElementById('app');
    if (!(el instanceof HTMLScriptElement || el instanceof HTMLLinkElement) || app?.childElementCount) return;
    const tries = Number(new URLSearchParams(location.search).get('tentativa') || 0) + 1;
    if (tries <= 3) {
      setTimeout(() => location.replace(`${location.pathname}?tentativa=${tries}${location.hash}`), tries * 1000);
    } else if (app) {
      app.textContent = 'Não foi possível abrir o painel. Confira a conexão com o servidor e recarregue a página.';
    }
  },
  true,
);
