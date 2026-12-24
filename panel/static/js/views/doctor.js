/* Diagnóstico do ambiente, atualização do painel e primeiros passos. */
import { act, api } from '../core/api.js';
import { fill, h } from '../core/dom.js';
import { safeLink } from '../core/format.js';
import { go } from '../core/router.js';
import { EXTRA, can } from '../core/state.js';
import { badge, btn, copy, field, head, modal, toast } from '../core/ui.js';
import { when } from './inbox.js';

EXTRA.views.doctor = async () => {
  const r = await api('GET', '/api/doctor');
  const groups = [...new Set(r.items.map(i => i.group))];
  const row = i =>
    h(
      'div',
      { class: 'check' },
      badge(i.ok ? 'success' : i.required ? 'failed' : 'skipped', i.ok ? 'ok' : i.required ? 'falta' : 'opcional'),
      h(
        'div',
        { style: 'flex:1;min-width:0' },
        h('b', {}, i.name),
        i.detail && h('div', { class: 'hint', style: 'overflow-wrap:anywhere' }, i.detail),
        i.fix &&
          h(
            'div',
            { class: 'row', style: 'gap:6px;margin-top:4px;flex-wrap:nowrap' },
            h('code', { style: 'overflow-wrap:anywhere;font-size:12px' }, i.fix),
            /^sudo |^curl /.test(i.fix) && h('button', { class: 'btn sm', onclick: () => copy(i.fix) }, 'Copiar'),
          ),
      ),
    );
  return {
    node: h(
      'div',
      {},
      head('Diagnóstico do ambiente', 'O que o painel precisa para funcionar de verdade'),
      h(
        'div',
        { class: 'card', style: 'margin-bottom:14px' },
        r.ok
          ? [badge('success', 'pronto'), ' Tudo que é obrigatório está funcionando.']
          : [badge('failed', r.required_missing + ' falta(m)'), ' Resolva os itens obrigatórios abaixo antes de publicar aplicações.'],
        r.optional_missing > 0 &&
          h(
            'span',
            { class: 'muted' },
            ` ${r.optional_missing} ferramenta(s) opcional(is) ausente(s): só são necessárias para o recurso correspondente.`,
          ),
        h('p', { class: 'hint', style: 'margin:8px 0 0' }, 'No servidor também dá para rodar: ', h('code', {}, 'python -m panel doctor')),
      ),
      h(
        'div',
        { class: 'grid g2' },
        groups.map(g => h('div', { class: 'card' }, h('h2', {}, g), r.items.filter(i => i.group === g).map(row))),
      ),
      can('admin') && (await EXTRA.updateCard()),
    ),
  };
};

EXTRA.updateCard = async () => {
  const box = h('div', { class: 'card', style: 'margin-top:14px' });
  const paint = async () => {
    let u;
    try {
      u = await api('GET', '/api/update');
    } catch (e) {
      return fill(box, h('h2', {}, 'Atualização do painel'), h('p', { class: 'muted' }, e.message));
    }
    if (!u.supported)
      return fill(
        box,
        h('h2', {}, 'Atualização do painel'),
        h('p', { class: 'muted', style: 'margin:0' }, u.reason || 'Atualização pela interface indisponível nesta instalação.'),
      );
    const confirmDo = (title, text, path, okLabel) => {
      const pw = h('input', { type: 'password', autocomplete: 'current-password' }),
        code = h('input', { inputmode: 'numeric', placeholder: 'código de 2 etapas (se ativo)', maxlength: 16 });
      modal(
        title,
        h('div', {}, h('p', { class: 'hint' }, text), field('Sua senha', pw), field('Código de 2 etapas', code)),
        async () => {
          const r = await act(() => api('POST', path, { password: pw.value, code: code.value }), null);
          if (!r) return false;
          toast(r.message || 'Pronto');
          if (r.restarting) {
            fill(
              box,
              h('h2', {}, 'Reiniciando…'),
              h('p', { class: 'muted' }, 'O painel volta em alguns segundos; esta página recarrega sozinha.'),
            );
            const t = setInterval(async () => {
              try {
                const x = await fetch('/healthz');
                if (x.ok) {
                  clearInterval(t);
                  location.reload();
                }
              } catch {
                /* ainda reiniciando */
              }
            }, 2500);
          } else paint();
        },
        okLabel,
      );
    };
    fill(
      box,
      h(
        'div',
        { class: 'row' },
        h('h2', { style: 'margin:0' }, 'Atualização do painel'),
        h(
          'span',
          { class: 'right' },
          btn(
            'Verificar agora',
            async () => {
              const r = await act(() => api('POST', '/api/update/check'), null);
              if (r) {
                toast(r.behind ? `${r.behind} atualização(ões) disponível(is)` : 'Você está na versão mais recente');
                paint();
              }
            },
            'sm',
          ),
        ),
      ),
      h(
        'p',
        { class: 'hint', style: 'margin:6px 0' },
        'Versão ',
        h('code', {}, (u.sha || '').slice(0, 7)),
        ` · branch ${u.branch || '—'} · ${u.subject || ''}`,
      ),
      u.dirty &&
        h(
          'p',
          { class: 'hint' },
          badge('failed', 'alterações locais'),
          ' Há arquivos modificados à mão; guarde-os (git stash) antes de atualizar.',
        ),
      u.behind > 0 &&
        h(
          'div',
          {},
          badge('running', `${u.behind} nova(s)`),
          u.changes && u.changes.length
            ? h(
                'div',
                { style: 'margin:6px 0' },
                u.changes.map(c => h('div', { class: 'hint', style: 'overflow-wrap:anywhere' }, '• ' + c)),
              )
            : null,
          btn(
            'Atualizar o painel',
            () =>
              confirmDo(
                'Atualizar o painel',
                'O painel copia o banco (backup), avança o código sem apagar nada e reinicia. Se o código novo não passar na verificação, a versão atual é mantida.',
                '/api/update/apply',
                'Atualizar',
              ),
            'pri',
          ),
        ),
      u.behind === 0 && u.checked_at > 0 && h('p', { class: 'hint' }, `Na versão mais recente (verificado ${when(u.checked_at)}).`),
      /^[0-9a-f]{40}$/.test(u.previous || '') &&
        h(
          'div',
          { style: 'margin-top:10px' },
          h('span', { class: 'hint' }, `Versão anterior guardada: ${u.previous.slice(0, 7)} `),
          btn(
            'Voltar à versão anterior',
            () =>
              confirmDo(
                'Voltar à versão anterior',
                'O código volta ao estado de antes da última atualização e o painel reinicia. O banco não é revertido; se precisar, restaure o backup do painel.',
                '/api/update/rollback',
                'Voltar',
              ),
            'sm dan',
          ),
        ),
      u.running > 0 && h('p', { class: 'hint' }, `${u.running} pipeline(s) rodando: a atualização só é permitida quando terminarem.`),
    );
  };
  await paint();
  return box;
};

EXTRA.onboardingCard = async () => {
  const o = await api('GET', '/api/onboarding');
  if (o.dismissed || o.complete) return null;
  // compacto: mostra só o que falta; os passos já feitos ficam recolhidos
  const todo = o.steps.filter(s => !s.done),
    done = o.steps.filter(s => s.done),
    pct = Math.round((100 * o.done) / o.total);
  const step = s =>
    h(
      'li',
      { class: 'check' },
      badge(s.done ? 'success' : 'skipped', s.done ? '✓' : '•'),
      h(
        'div',
        { style: 'flex:1;min-width:0' },
        s.done ? h('span', {}, s.title) : h('a', { href: safeLink(s.link) || '#/' }, h('b', {}, s.title)),
        !s.done && s.hint && h('div', { class: 'hint' }, s.hint),
      ),
    );
  return h(
    'section',
    { class: 'card onb', 'aria-labelledby': 'onb-t', style: 'margin-bottom:16px' },
    h(
      'div',
      { class: 'row' },
      h('h2', { id: 'onb-t', style: 'margin:0' }, 'Primeiros passos'),
      h(
        'div',
        {
          class: 'onb-bar',
          role: 'progressbar',
          'aria-valuemin': '0',
          'aria-valuemax': String(o.total),
          'aria-valuenow': String(o.done),
          'aria-label': `${o.done} de ${o.total} passos concluídos`,
        },
        h('i', { style: `width:${pct}%` }),
      ),
      h('span', { class: 'muted' }, `${o.done} de ${o.total}`),
      can('admin') &&
        h(
          'button',
          {
            class: 'btn sm right',
            onclick: async () => {
              if (await act(() => api('POST', '/api/onboarding/dismiss'), 'Guia ocultado')) go('#/');
            },
          },
          'Ocultar guia',
        ),
    ),
    h('ul', { class: 'onb-list' }, todo.map(step)),
    done.length
      ? h(
          'details',
          { class: 'onb-done' },
          h('summary', {}, `Ver ${done.length === 1 ? 'o passo concluído' : 'os ' + done.length + ' passos concluídos'}`),
          h('ul', { class: 'onb-list' }, done.map(step)),
        )
      : null,
  );
};
