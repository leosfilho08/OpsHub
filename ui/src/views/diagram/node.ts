/* Painel lateral do diagrama: ações, ligações e ajustes rápidos de cada item. */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { invalid } from '../../core/form';
import { render } from '../../core/router';
import { can } from '../../core/state';
import { ask, btn, chk, field, sel } from '../../core/ui';
import { send } from '../app/publish';

/** Botões e atalhos que fazem sentido para o tipo do bloco. */
export const actionsOf = n => {
  const A: Node[] = [];
  const L = (t, hh, cls?) => A.push(h('a', { class: 'btn sm ' + (cls || ''), href: hh }, t));
  const P = (t, path_, body, msg, cls?) =>
    A.push(
      btn(
        t,
        async () => {
          if (await act(() => api('POST', path_, body), msg)) render();
        },
        'sm ' + (cls || ''),
      ),
    );
  if (n.kind === 'app') {
    if (can('dev') && n.app_type !== 'cron') {
      A.push(btn(n.test ? 'Publicar no teste' : 'Publicar', () => send(n.test || n.ref, 'deploy'), 'sm pri'));
      if (n.last) P('Reiniciar', `/api/apps/${n.ref}/restart`, undefined, 'Reiniciado');
    }
    if (can('dev') && n.app_type === 'cron') P('Executar agora', `/api/apps/${n.ref}/jobs/run`, undefined, 'Execução iniciada');
    L('Abrir aplicação', `#/apps/${n.ref}/pipelines`);
    L('Logs', `#/apps/${n.ref}/logs`);
    if (n.environment !== 'test') L('Configuração', `#/apps/${n.ref}/config`);
  } else if (n.kind === 'db') {
    L('Abrir bancos', '#/databases');
    if (can('dev')) {
      P('Backup agora', `/api/databases/${n.ref}/backup`, undefined, 'Backup criado');
      P('Reiniciar', `/api/databases/${n.ref}/action`, { action: 'restart' }, 'Reiniciado');
    }
  } else if (n.kind === 'server') L('Gerenciar servidores', '#/servers');
  else if (n.kind === 'infra') L('Abrir infraestrutura', `#/infra/${n.ref}`);
  else if (n.kind === 'container') {
    L('Containers', '#/docker');
    if (can('dev')) {
      const name = n.id.slice(4),
        url = `/api/docker/${encodeURIComponent(name)}/action`;
      P(n.status === 'paused' ? 'Retomar' : 'Pausar', url, { action: n.status === 'paused' ? 'unpause' : 'pause' }, 'Ok');
      P('Parar', url, { action: 'stop' }, 'Parado', 'dan');
    }
  } else if (n.kind === 'monitoring') {
    L('Monitoramento', '#/monitoring');
    L('Verificações automáticas', '#/checks');
  } else if (n.kind === 'proxy') L('Domínios e HTTPS', '#/network/dominios');
  return A;
};

/** Formulário curto com o que mais se ajusta numa aplicação. */
export const quickConfig = n => {
  if (n.kind !== 'app' || n.preview || !can('dev')) return null;
  const c = n.cfg || {},
    f: Record<string, any> = {};
  const rows: Node[] = [];
  if (c.kind === 'web') {
    rows.push(
      field('Domínio', (f.domain = h('input', { value: c.domain || '', placeholder: 'app.empresa.com.br' }))),
      field('Porta do container', (f.container_port = h('input', { type: 'number', value: c.container_port }))),
      field('Verificação de saúde', (f.health_path = h('input', { value: c.health_path }))),
      field(
        'Estratégia de publicação',
        (f.strategy = sel(
          [
            ['rolling', 'Rolling (padrão)'],
            ['canary', 'Canário (troca gradual)'],
            ['bluegreen', 'Blue-green'],
          ],
          c.strategy,
        )),
      ),
    );
  } else if (c.kind === 'cron') rows.push(field('Agenda (cron)', (f.schedule = h('input', { value: c.schedule || '', class: 'mono' }))));
  const [al, ai] = chk('Publicar a cada commit', c.auto_deploy);
  return h(
    'div',
    { class: 'mp-sec' },
    h('h3', {}, 'Configuração rápida'),
    h('div', { class: 'form one' }, ...rows),
    al,
    btn(
      'Salvar',
      async () => {
        const b = { auto_deploy: ai.checked };
        for (const [k, e] of Object.entries(f)) b[k] = k === 'container_port' ? Number(e.value) : e.value;
        if (await act(() => api('PATCH', `/api/apps/${n.ref}`, b), 'Salvo. Vale na próxima publicação')) render();
      },
      'pri sm',
    ),
  );
};

const TEXT = {
  data: ['Usa o banco', 'Usado por'],
  http: ['Leva para', 'Recebe pelo domínio'],
  runs: ['Roda em', 'Roda aqui'],
  preview: ['Tem a prévia', 'É prévia de'],
  provision: ['Criou', 'Criado por'],
};

/** Ligações do item, com vincular e desvincular banco (o que antes era feito arrastando uma linha). */
export const linksOf = (n, nodes, pick) => {
  const item = l => {
    const target = nodes.find(x => x.id === l.id);
    const [app, db] = l.dir === 'out' ? [n, target] : [target, n];
    return h(
      'li',
      {},
      h(
        'span',
        {},
        h('span', { class: 'muted' }, TEXT[l.kind][l.dir === 'out' ? 0 : 1] + ' '),
        h('button', { type: 'button', class: 'linkish ul', onclick: () => pick(target) }, l.label),
        h('span', { class: 'muted' }, l.text ? ` (${l.text})` : ''),
      ),
      l.kind === 'data' &&
        can('dev') &&
        btn(
          'Desvincular',
          async () => {
            const sure = await ask(
              `Desvincular ${db.label} de ${app.label}? A aplicação perde a variável ${l.text} na próxima publicação.`,
              {
                ok: 'Desvincular',
              },
            );
            if (sure && (await act(() => api('DELETE', `/api/apps/${app.ref}/databases/${db.ref}`), 'Desvinculado'))) render();
          },
          'sm',
        ),
    );
  };
  const free = n.kind === 'app' && !n.parent && can('dev') ? nodes.filter(d => d.kind === 'db' && !n.links.some(l => l.id === d.id)) : [];
  const choice = sel([['', 'escolha um banco'], ...free.map(d => [d.ref, d.label])], '', false, 'Banco para vincular');
  if (!n.links.length && !free.length) return null;
  return h(
    'div',
    { class: 'mp-sec' },
    h('h3', {}, 'Ligações'),
    n.links.length
      ? h('ul', { class: 'mp-list' }, n.links.filter(l => nodes.some(x => x.id === l.id)).map(item))
      : h('p', { class: 'muted' }, 'Nenhuma ligação.'),
    free.length > 0 &&
      h(
        'div',
        { class: 'row mt2' },
        choice,
        btn(
          'Vincular banco',
          async () => {
            if (!choice.value) return invalid(choice, 'Escolha um banco');
            const ok = await act(
              () => api('POST', `/api/apps/${n.ref}/databases`, { database_id: Number(choice.value) }),
              'Banco vinculado. Publique para a aplicação receber o endereço',
            );
            if (ok) render();
          },
          'sm',
        ),
      ),
  );
};
