/* Aplica tema, tamanho do texto e contraste antes de a página ser desenhada (sem piscar). Quem grava é js/core/prefs.js. */
try {
  const attrs = JSON.parse(localStorage.getItem('tb_html') || '{}');
  for (const k in attrs) document.documentElement.setAttribute(k, attrs[k]);
} catch {
  /* sem armazenamento local: fica o visual padrão */
}
