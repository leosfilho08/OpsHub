/* O que o painel lateral do diagrama mostra de cada bloco: integrações, ações e ajustes rápidos. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { hasUrl } from '../../core/format.js';
import { render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { btn, chk, field, sel } from '../../core/ui.js';

/** Integrações do bloco: [ligada?, nome, detalhe]. */
export const integrationsOf = (n, integrations) => {
  const I = Object.fromEntries((integrations || []).map(i => [i.id, i])),
    out = [];
  if (n.kind === 'app' && !n.preview) {
    const c = n.cfg || {};
    out.push([true, 'Repositório', 'branch ' + (n.detail.Branch || '')]);
    out.push([I.github?.ok, 'GitHub (CI, status, previews)', I.github?.ok ? 'token configurado' : 'sem token — configure em GitHub']);
    out.push([
      n.last ? n.last.status === 'success' : null,
      'Pipeline',
      n.last ? `#${n.last.id} ${n.last.status} (${n.last.sha})` : 'nunca executou — clique em Deploy',
    ]);
    if (hasUrl(c)) out.push([c.domain ? !!I.proxy?.ok : null, 'Domínio e HTTPS', c.domain || 'sem domínio (acesso só pela porta local)']);
    out.push([I.monitoring?.ok, 'Monitoramento', I.monitoring?.detail || '']);
    out.push([I.notify?.ok, 'Notificações', I.notify?.detail || '']);
    out.push([
      (n.links || []).some(l => l.kind === 'data') ? true : null,
      'Banco de dados',
      (n.links || [])
        .filter(l => l.kind === 'data')
        .map(l => l.label)
        .join(', ') || 'nenhum vinculado',
    ]);
  } else if (n.kind === 'db')
    out.push(
      [n.status === 'ok', 'Container do banco', n.status === 'ok' ? 'em execução' : 'parado'],
      [I.monitoring?.ok, 'Monitoramento', I.monitoring?.detail || ''],
      [n.detail['Último backup'] !== 'nunca', 'Backup', n.detail['Último backup']],
    );
  else if (n.kind === 'infra') out.push([!!I.infra?.ok, 'OpenTofu/Terraform', I.infra?.detail || '']);
  return out;
};

/** Botões e atalhos que fazem sentido para o tipo do bloco. */
export const actionsOf = n => {
  const A = [];
  const L = (t, hh, cls) => A.push(h('a', { class: 'btn sm ' + (cls || ''), href: hh }, t));
  const P = (t, path_, body, msg, cls) =>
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
      P('Deploy agora', `/api/apps/${n.ref}/deploy`, undefined, 'Pipeline iniciado', 'pri');
      if (n.last) P('Reiniciar', `/api/apps/${n.ref}/restart`, undefined, 'Reiniciado');
    }
    if (can('dev') && n.app_type === 'cron') P('Executar agora', `/api/apps/${n.ref}/jobs/run`, undefined, 'Execução iniciada');
    L('Pipelines', `#/apps/${n.ref}/pipelines`);
    L('Versões e rollback', `#/apps/${n.ref}/versions`);
    L('Logs', `#/apps/${n.ref}/logs`);
    L('Configuração completa', `#/apps/${n.ref}/config`);
    if (n.app_type === 'web') L('Previews', `#/apps/${n.ref}/previews`);
  } else if (n.kind === 'db') {
    L('Abrir bancos', '#/databases');
    if (can('dev')) {
      P('Backup agora', `/api/databases/${n.ref}/backup`, undefined, 'Backup criado');
      P('Reiniciar', `/api/databases/${n.ref}/action`, { action: 'restart' }, 'Reiniciado');
    }
  } else if (n.kind === 'repo') L('Configurar origem e pipeline', `#/apps/${n.ref}/flow`);
  else if (n.kind === 'server') L('Gerenciar servidores', '#/servers');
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
    L('Verificações', '#/checks');
  } else if (n.kind === 'proxy') L('Domínios e HTTPS', '#/settings/plataforma');
  return A;
};

/** Formulário curto com o que mais se ajusta numa aplicação. */
export const quickConfig = n => {
  if (n.kind !== 'app' || n.preview || !can('dev')) return null;
  const c = n.cfg || {},
    f = {};
  const rows = [];
  if (c.kind === 'web') {
    rows.push(
      field('Domínio', (f.domain = h('input', { value: c.domain || '', placeholder: 'app.empresa.com.br' }))),
      field('Porta do container', (f.container_port = h('input', { type: 'number', value: c.container_port }))),
      field('Health check', (f.health_path = h('input', { value: c.health_path }))),
      field(
        'Estratégia de deploy',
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
  const [al, ai] = chk('Deploy automático a cada commit', c.auto_deploy);
  return h(
    'div',
    { class: 'dg-sec' },
    h('h4', {}, 'Configuração rápida'),
    h('div', { class: 'form one' }, ...rows),
    al,
    btn(
      'Salvar',
      async () => {
        const b = { auto_deploy: ai.checked };
        for (const [k, e] of Object.entries(f)) b[k] = k === 'container_port' ? Number(e.value) : e.value;
        if (await act(() => api('PATCH', `/api/apps/${n.ref}`, b), 'Salvo — vale no próximo deploy')) render();
      },
      'pri sm',
    ),
  );
};
