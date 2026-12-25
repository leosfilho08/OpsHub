/* Criação de elementos. Tudo que vem do servidor entra como TEXTO (h() cria nós de texto), nunca como HTML. */

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === 'class') el.className = v;
    // o retorno é descartado: num onclick, devolver `false` cancela o clique (`e => aberto && fechar()` travava caixas de marcar e links)
    else if (k.startsWith('on')) el[k] = e => void v.call(el, e);
    else if (k in el && k !== 'list') el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const c of kids.flat(9)) if (c != null && c !== false) el.append(c.nodeType ? c : document.createTextNode(String(c)));
  return el;
}

const svg = (tag, attrs, ...kids) => {
  const e = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v);
  kids.forEach(k => e.append(k));
  return e;
};

const fill = (el, ...kids) => {
  el.replaceChildren();
  return add(el, ...kids);
};

const add = (el, ...kids) => {
  kids.flat(9).forEach(c => c != null && c !== false && el.append(c.nodeType ? c : document.createTextNode(String(c))));
  return el;
};

const loadScript = src =>
  new Promise((res, rej) => {
    if (document.querySelector(`script[src="${src}"]`)) return res();
    const s = document.createElement('script');
    s.src = src;
    s.async = true;
    s.onload = res;
    s.onerror = () => rej(new Error('não consegui carregar o captcha'));
    document.head.append(s);
  });

export { add, fill, h, loadScript, svg };
