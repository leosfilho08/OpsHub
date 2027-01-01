/* Acessibilidade comum a todas as telas (WCAG 2.1 AA), sem mexer no código de cada tela. */
import { isTyping } from './dom';

// Observa a página e completa o que falta: link "pular para o conteúdo", foco no título ao trocar de tela,
// título da aba, item do menu marcado para leitor de tela, avisos lidos em voz alta, modais acessíveis
// (Esc fecha, Tab não escapa, foco volta para onde estava) e elementos clicáveis que também funcionam pelo teclado.
(() => {
  'use strict';
  let lastHash: string | null = null,
    pending = false;

  function skipLink() {
    if (document.querySelector('.skip')) return;
    const a = document.createElement('a');
    a.className = 'skip';
    a.href = '#main';
    a.textContent = 'Pular para o conteúdo';
    a.addEventListener('click', e => {
      e.preventDefault();
      const m = document.getElementById('main');
      if (m) {
        m.focus();
        m.scrollIntoView();
      }
    });
    document.body.prepend(a);
  }

  function landmarks() {
    const t = document.getElementById('toasts');
    if (t && !t.hasAttribute('role')) {
      t.setAttribute('role', 'status');
      t.setAttribute('aria-live', 'polite');
    }
    const m = document.getElementById('main');
    if (m && !m.hasAttribute('tabindex')) m.setAttribute('tabindex', '-1');
    const nav = document.getElementById('nav');
    if (nav && !nav.hasAttribute('aria-label')) nav.setAttribute('aria-label', 'Menu principal');
    if (nav)
      nav.querySelectorAll('a').forEach(a => {
        if (a.classList.contains('on')) a.setAttribute('aria-current', 'page');
        else a.removeAttribute('aria-current');
      });
    document
      .querySelectorAll('.seg button:not([role=tab])')
      .forEach(b => b.setAttribute('aria-pressed', String(b.classList.contains('on'))));
    document.querySelectorAll('.tabs a').forEach(a => {
      if (a.classList.contains('on')) a.setAttribute('aria-current', 'page');
      else a.removeAttribute('aria-current');
    });
  }

  // botões só com ícone ou símbolo: o "title" vira o nome lido pelo leitor de tela
  function names() {
    document.querySelectorAll('button[title]:not([aria-label]),a.btn[title]:not([aria-label])').forEach(b => {
      if ((b.textContent || '').trim().length <= 2) b.setAttribute('aria-label', b.getAttribute('title')!);
    });
    document
      .querySelectorAll<HTMLInputElement>(
        'input:not([aria-label]):not([id]),select:not([aria-label]):not([id]),textarea:not([aria-label]):not([id])',
      )
      .forEach(i => {
        if (i.type === 'hidden' || i.closest('label')) return;
        const prev = i.previousElementSibling,
          ph = i.getAttribute('placeholder');
        if (prev && prev.tagName === 'LABEL') i.setAttribute('aria-label', prev.textContent.trim());
        else if (ph) i.setAttribute('aria-label', ph);
      });
  }

  // blocos de código e tabelas largas com rolagem: precisam receber foco para rolar com as setas
  function scrollables() {
    document.querySelectorAll('pre:not([tabindex]),.card:has(> table, > div > table):not([tabindex])').forEach(p => {
      if (p.scrollWidth > p.clientWidth + 1 || p.scrollHeight > p.clientHeight + 1) p.setAttribute('tabindex', '0');
    });
  }

  // elementos clicáveis que não são botões nem links (linhas de commit, nós do pipeline...)
  function keyboardClickables() {
    document.querySelectorAll('.node,.hs-au,.ix-click,.opt-card').forEach(el => {
      if (el.hasAttribute('tabindex') || el.closest('a,button')) return;
      el.setAttribute('tabindex', '0');
      if (!el.hasAttribute('role')) el.setAttribute('role', 'button');
    });
  }
  document.addEventListener('keydown', e => {
    const el = e.target;
    if (
      (e.key === 'Enter' || e.key === ' ') &&
      el &&
      (el as HTMLElement).getAttribute &&
      (el as HTMLElement).getAttribute('role') === 'button' &&
      !/^(BUTTON|A|INPUT|TEXTAREA|SELECT)$/.test((el as HTMLElement).tagName)
    ) {
      e.preventDefault();
      (el as HTMLElement).click();
    }
  });

  // modais: diálogo com nome, Esc fecha, Tab fica dentro, foco volta ao botão que abriu
  const opener = new WeakMap();
  // com uma janela aberta, a página atrás não rola nem mostra a barra; o espaço dela fica reservado para nada sair do lugar
  function lockPage() {
    const root = document.documentElement,
      open = !!document.querySelector('.modal');
    if (open === root.classList.contains('locked')) return;
    if (open) root.style.setProperty('--sbw', innerWidth - root.clientWidth + 'px');
    root.classList.toggle('locked', open);
  }
  function dialogs() {
    lockPage();
    document.querySelectorAll<HTMLElement>('.modal').forEach(m => {
      if (m.dataset.a11y) return;
      m.dataset.a11y = '1';
      const card = m.querySelector('.card') || m;
      card.setAttribute('role', 'dialog');
      card.setAttribute('aria-modal', 'true');
      const t = card.querySelector('h2,h3');
      if (t) {
        if (!t.id) t.id = 'dlg-' + Math.random().toString(36).slice(2, 8);
        card.setAttribute('aria-labelledby', t.id);
      }
      // o botão que carrega algo antes de abrir a janela está desligado agora, e botão desligado perde o foco
      opener.set(m, document.activeElement === document.body ? document.querySelector('.btn[aria-busy=true]') : document.activeElement);
      if (!card.contains(document.activeElement)) {
        const f = focusables(card)[0];
        (f || card).focus();
        if (!f) card.setAttribute('tabindex', '-1');
      }
    });
  }
  const focusables = (root: ParentNode) =>
    [
      ...root.querySelectorAll<HTMLElement>(
        'a[href],button:not([disabled]),input:not([disabled]):not([type=hidden]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])',
      ),
    ].filter(x => x.offsetParent !== null);
  document.addEventListener('keydown', e => {
    const m = [...document.querySelectorAll('.modal')].pop();
    if (!m) return;
    if (e.key === 'Escape') {
      const cancel =
        m.querySelector('button[data-esc]') ||
        [...m.querySelectorAll('button')].find(b => /^(Cancelar|Fechar|OK)$/i.test(b.textContent.trim()));
      if (cancel) {
        e.preventDefault();
        (cancel as HTMLElement).click();
      }
      return;
    }
    if (e.key !== 'Tab') return;
    const f = focusables(m);
    if (!f.length) return;
    const first = f[0],
      last = f[f.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    } else if (!m.contains(document.activeElement)) {
      e.preventDefault();
      first.focus();
    }
  });
  new MutationObserver(recs => {
    lockPage();
    recs.forEach(r =>
      r.removedNodes.forEach((n: any) => {
        if (n.nodeType === 1 && n.classList && n.classList.contains('modal')) {
          const o = opener.get(n),
            top = [...document.querySelectorAll<HTMLElement>('.modal')].pop();
          if (o && document.contains(o) && (!top || top.contains(o))) {
            // uma janela pode ter dado lugar a outra, e o menu que abriu esta já fechou: o foco vai para o botão dele
            const closed = o.closest('details:not([open])');
            ((closed && closed.querySelector('summary')) || o).focus();
          }
        }
      }),
    );
  }).observe(document.body, { childList: true });

  // menus "⋯" (details.menu): um clique fora ou Esc fecha
  document.addEventListener('click', e =>
    document.querySelectorAll<HTMLDetailsElement>('details.menu[open]').forEach(d => {
      if (!d.contains(e.target as Node)) d.open = false;
    }),
  );
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    document.querySelectorAll<HTMLDetailsElement>('details.menu[open]').forEach(d => {
      d.open = false;
      const s = d.querySelector('summary');
      if (s) s.focus();
    });
  });

  // troca de tela: título da aba e foco no título da página (o leitor de tela anuncia a nova tela)
  function route() {
    const main = document.getElementById('main');
    if (!main) return;
    const h1 = main.querySelector('h1');
    if (!h1) return;
    const brand = (document.querySelector('.side .brand .bn') || {}).textContent || 'Opsteira';
    document.title = h1.textContent.trim() + ' · ' + brand;
    const land = main.querySelector<HTMLElement>('[data-land]');
    if (land) {
      // a tela pediu para começar em um ponto dela, e não no título
      lastHash = location.hash;
      land.removeAttribute('data-land');
      land.scrollIntoView({ block: 'start' });
      land.querySelector<HTMLElement>(land.matches('details') ? 'summary' : 'input, select, textarea')?.focus({ preventScroll: true });
      return;
    }
    if (location.hash === lastHash) return;
    const first = lastHash === null;
    lastHash = location.hash;
    if (first) return; // na primeira carga o foco fica no começo da página
    const a = document.activeElement;
    if (document.querySelector('.modal') || (a && main.contains(a) && isTyping(a))) return; // não tira o foco de quem já está digitando
    window.scrollTo(0, 0); // tela nova começa do topo
    h1.setAttribute('tabindex', '-1');
    h1.focus({ preventScroll: true });
  }

  function enhance() {
    pending = false;
    skipLink();
    landmarks();
    names();
    scrollables();
    keyboardClickables();
    dialogs();
    route();
  }
  const schedule = () => {
    if (!pending) {
      pending = true;
      setTimeout(enhance, 30);
    }
  };
  new MutationObserver(schedule).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['class'] });
  schedule();
})();
