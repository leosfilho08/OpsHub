/* Diagnóstico do ambiente e atualização do painel. */
import { act, api } from '../core/api.js';
import { fill, h } from '../core/dom.js';
import { count, sentence } from '../core/format.js';
import { icon } from '../core/icons.js';
import { linked } from '../core/places.js';
import { render } from '../core/router.js';
import { EXTRA, can } from '../core/state.js';
import { alertBox, badge, btn, copy, ext, field, head, iconBtn, modal, section, toast } from '../core/ui.js';
import { when } from './inbox.js';

EXTRA.views.doctor = async () => {
  const r = await api('GET', '/api/doctor');
  const groups = [...new Set(r.items.map(i => i.group))];
  const row = i =>
    h(
      'div',
      { class: 'check' },
      h('span', { class: i.ok ? 't-ok' : i.required ? 't-bad' : 'faint' }, icon(i.ok ? 'ok' : i.required ? 'bad' : 'minus')),
      h(
        'div',
        { class: 'grow' },
        h('b', {}, i.name),
        !i.ok && [' ', badge(i.required ? 'failed' : 'skipped', i.required ? 'falta' : 'opcional')],
        i.detail &&
          h(
            'div',
            { class: 'hint wrap' },
            i.ok
              ? i.detail
              : sentence(i.detail.replace(' (opcional)', '').replace('não encontrado — serve para', 'não instalado. Serve para')),
          ),
        i.fix &&
          h(
            'div',
            { class: 'row mt1 nw' },
            /^https:\/\/\S+$/.test(i.fix) ? ext(i.fix, 'Como instalar') : h('code', { class: 'wrap' }, i.fix),
            /^(sudo|curl|pipx) /.test(i.fix) && iconBtn('copy', 'Copiar o comando', () => copy(i.fix), 'sm'),
          ),
      ),
    );
  return {
    node: h(
      'div',
      {},
      head(
        'Diagnóstico do ambiente',
        'O que o painel precisa para funcionar de verdade',
        btn('Verificar de novo', render, '', { icon: 'refresh' }),
      ),
      r.ok
        ? alertBox(
            'ok',
            'Tudo que é obrigatório está funcionando',
            r.optional_missing > 0 &&
              count(r.optional_missing, 'ferramenta opcional não instalada', 'ferramentas opcionais não instaladas') +
                '. Cada uma só faz falta no recurso dela.',
          )
        : alertBox(
            'bad',
            'Falta ' + count(r.required_missing, 'item obrigatório', 'itens obrigatórios'),
            'Resolva antes de publicar aplicações.',
          ),
      groups.map(g => section(g, null, r.items.filter(i => i.group === g).map(row))),
      can('admin') && section('Atualização do painel', 'Baixa a versão nova do repositório, com backup antes.', await EXTRA.updateCard()),
      h('p', { class: 'hint mt4' }, 'No servidor também dá para rodar ', h('code', {}, 'python -m panel doctor'), '.'),
    ),
  };
};

EXTRA.updateCard = async () => {
  const box = h('div', {});
  const paint = async () => {
    let u;
    try {
      u = await api('GET', '/api/update');
    } catch (e) {
      return fill(box, h('p', { class: 'muted' }, e.message));
    }
    if (!u.supported)
      return fill(box, h('p', { class: 'muted m0' }, linked(u.reason || 'Atualização pela interface indisponível nesta instalação.')));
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
      u.undone &&
        h(
          'div',
          { class: 'mb3' },
          alertBox(
            'bad',
            `A atualização para ${u.undone.to} foi desfeita`,
            `A versão nova não abriu, e o painel voltou sozinho para ${u.undone.from}, ${when(u.undone.at)}. Motivo: ${u.undone.why}`,
          ),
        ),
      h(
        'div',
        { class: 'row between' },
        h(
          'div',
          {},
          h('b', {}, 'Versão '),
          h('span', { class: 'sha' }, (u.sha || '').slice(0, 7)),
          h('div', { class: 'hint' }, `branch ${u.branch || '—'}${u.subject ? ' · ' + u.subject : ''}`),
        ),
        btn(
          'Verificar agora',
          async () => {
            const r = await act(() => api('POST', '/api/update/check'), null);
            if (r) {
              toast(r.behind ? count(r.behind, 'atualização disponível', 'atualizações disponíveis') : 'Você está na versão mais recente');
              paint();
            }
          },
          'sm',
          { icon: 'refresh' },
        ),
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
          badge('running', count(u.behind, 'atualização nova', 'atualizações novas')),
          u.changes && u.changes.length
            ? h(
                'div',
                { class: 'mt2 mb2' },
                u.changes.map(c => h('div', { class: 'hint wrap' }, '• ' + c)),
              )
            : null,
          btn(
            'Atualizar o painel',
            () =>
              confirmDo(
                'Atualizar o painel',
                'O painel guarda um backup, ensaia a versão nova com uma cópia do banco e só então reinicia. Se ela não abrir, a versão atual continua. Leva cerca de meio minuto.',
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
          { class: 'mt3' },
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
      u.running > 0 &&
        h('p', { class: 'hint' }, count(u.running, 'pipeline rodando', 'pipelines rodando') + '. Dá para atualizar quando terminar.'),
    );
  };
  await paint();
  return box;
};
