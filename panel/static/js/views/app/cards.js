/* Cartões da aplicação: webhook, domínio e consumo. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { go } from '../../core/router.js';
import { EXTRA, can } from '../../core/state.js';
import { badge, btn, toast } from '../../core/ui.js';

EXTRA.hookCard = a => {
  const box = h('div', { class: 'card', style: 'margin-bottom:14px' });
  const paint = async () => {
    let w;
    try {
      w = await api('GET', `/api/apps/${a.id}/webhook`);
    } catch {
      return fill(box);
    }
    const run = async (path, ok) => {
      const r = await act(() => api('POST', `/api/apps/${a.id}/webhook${path}`), null);
      if (r) {
        toast(r.message || ok);
        paint();
      }
    };
    fill(
      box,
      h(
        'div',
        { class: 'row' },
        h('h2', { style: 'margin:0' }, 'Deploy imediato a cada commit (webhook)'),
        h(
          'span',
          { class: 'right' },
          w.registered === true
            ? badge('success', 'ativo')
            : w.registered === false
              ? badge('queued', 'não cadastrado')
              : badge('skipped', 'não verificado'),
        ),
      ),
      h(
        'p',
        { class: 'hint', style: 'margin:6px 0' },
        w.available && !w.local
          ? 'O painel cria o webhook no repositório sozinho (precisa de um token com permissão de administrar webhooks). Sem ele, o painel consulta o repositório a cada minuto.'
          : w.reason,
      ),
      can('admin') &&
        w.available &&
        !w.local &&
        h(
          'div',
          { class: 'row' },
          w.registered !== true &&
            btn('Criar webhook no ' + (w.provider === 'gitlab' ? 'GitLab' : 'GitHub'), () => run('', 'Webhook criado'), 'pri'),
          w.registered === true && btn('Remover webhook', () => run('/remove', 'Webhook removido'), 'sm'),
          btn('Reverificar', paint, 'sm'),
        ),
    );
  };
  paint();
  return box;
};

EXTRA.domainCard = (a, domainInput) => {
  const box = h('div', { class: 'card', style: 'margin-bottom:14px' });
  const out = h('div', { style: 'margin-top:8px' });
  const dom = h('input', { value: a.domain || '', placeholder: 'app.suaempresa.com.br', disabled: !can('dev') });
  const verify = async () => {
    if (!dom.value.trim()) {
      toast('Informe o domínio antes de verificar, por exemplo app.suaempresa.com.br', true);
      dom.focus();
      return;
    }
    fill(out, h('p', { class: 'muted' }, 'Verificando DNS, portas e certificado…'));
    try {
      const r = await api('GET', `/api/apps/${a.id}/domain-check?domain=` + encodeURIComponent(dom.value.trim()));
      fill(
        out,
        h(
          'div',
          { style: 'margin-bottom:6px' },
          r.ok
            ? [badge('success', 'tudo certo'), ` https://${r.domain} está pronto.`]
            : [badge('queued', 'falta algo'), ' Siga as dicas abaixo e verifique de novo.'],
        ),
        r.steps.map(s =>
          h(
            'div',
            { class: 'check' },
            badge(s.ok === true ? 'success' : s.ok === false ? 'failed' : 'skipped', s.ok === true ? 'ok' : s.ok === false ? 'falta' : '—'),
            h(
              'div',
              { style: 'flex:1;min-width:0' },
              h('b', {}, s.title),
              h('div', { class: 'hint', style: 'overflow-wrap:anywhere' }, s.detail),
              s.fix && h('div', { class: 'hint', style: 'overflow-wrap:anywhere' }, '→ ' + s.fix),
            ),
          ),
        ),
        can('dev') &&
          !r.saved &&
          h(
            'div',
            { style: 'margin-top:8px' },
            btn(
              'Usar este domínio na aplicação',
              async () => {
                if (await act(() => api('PATCH', '/api/apps/' + a.id, { domain: r.domain }), 'Domínio salvo')) {
                  if (domainInput) domainInput.value = r.domain;
                  go('#/apps/' + a.id + '/config');
                }
              },
              'sm',
            ),
          ),
      );
    } catch (e) {
      fill(out, h('p', { class: 'muted' }, e.message));
    }
  };
  fill(
    box,
    h('h2', {}, 'Domínio e HTTPS'),
    h(
      'p',
      { class: 'hint', style: 'margin:0 0 8px' },
      'Confere, passo a passo, se o domínio já aponta para este servidor, se as portas 80/443 estão abertas e se o certificado (Let’s Encrypt, pelo Caddy) está válido.',
    ),
    h('div', { class: 'row' }, dom, btn('Verificar', verify, 'pri')),
    out,
  );
  return box;
};

EXTRA.usageCard = a => {
  const box = h('div', { class: 'card', style: 'margin-bottom:14px' });
  const days = h(
    'select',
    { 'aria-label': 'Período', style: 'width:auto', onchange: () => load() },
    [1, 7, 30].map(d => h('option', { value: d, selected: d === 7 }, d === 1 ? 'último dia' : `últimos ${d} dias`)),
  );
  const bar = (v, max, warn) =>
    h(
      'div',
      { style: 'height:8px;border-radius:4px;background:var(--neutral-bg);overflow:hidden;margin:4px 0' },
      h('div', {
        style: `height:100%;width:${Math.min(100, max ? Math.round((100 * v) / max) : 0)}%;background:${warn ? 'var(--bad, #d93025)' : 'var(--acc-c)'}`,
      }),
    );
  const load = async () => {
    let u;
    try {
      u = await api('GET', `/api/apps/${a.id}/usage?days=${days.value}`);
    } catch {
      return;
    }
    const rep = u.limits.replicas,
      lm = u.limits.memory_mb,
      lc = parseFloat(u.limits.cpus);
    fill(
      box,
      h('div', { class: 'row' }, h('h2', { style: 'margin:0' }, 'Consumo e limites'), h('span', { class: 'right' }, days)),
      u.has_data &&
        h(
          'div',
          { class: 'grid g2', style: 'margin-top:8px' },
          h(
            'div',
            {},
            h('b', {}, 'Memória'),
            h(
              'div',
              { class: 'hint' },
              `média ${u.memory.avg_mb} MB · pico ${u.memory.peak_mb ?? '—'} MB (soma de ${rep} réplica${rep > 1 ? 's' : ''}) · limite ${u.limits.memory} por container`,
            ),
            lm && bar(u.memory.peak_mb || 0, lm * rep, (u.memory.peak_mb || 0) >= 0.9 * lm * rep),
          ),
          h(
            'div',
            {},
            h('b', {}, 'CPU'),
            h(
              'div',
              { class: 'hint' },
              `média ${u.cpu.avg_pct}% · pico ${u.cpu.peak_pct ?? '—'}% de um núcleo · limite ${u.limits.cpus} núcleo(s) por container`,
            ),
            lc && bar(u.cpu.avg_pct || 0, lc * 100 * rep, (u.cpu.avg_pct || 0) >= 0.8 * lc * 100 * rep),
          ),
        ),
      h(
        'div',
        { style: 'margin-top:8px' },
        u.tips.map(t =>
          h(
            'div',
            { class: 'check' },
            badge(
              t.level === 'warn' ? 'failed' : t.level === 'ok' ? 'success' : 'skipped',
              t.level === 'warn' ? 'atenção' : t.level === 'ok' ? 'ok' : 'dica',
            ),
            h('div', { style: 'flex:1' }, t.text),
          ),
        ),
      ),
      u.cost &&
        h(
          'p',
          { class: 'hint', style: 'margin:8px 0 0' },
          `Custo estimado no período (preços do cliente): CPU ${u.cost.cpu} · memória ${u.cost.memory}`,
        ),
      h(
        'p',
        { class: 'hint', style: 'margin:8px 0 0' },
        'Os limites mudam na aba Configuração (campos Memória e CPUs) e valem no próximo deploy.',
      ),
    );
  };
  load();
  return box;
};
