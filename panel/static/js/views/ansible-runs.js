/* Execuções do Ansible e desvio de configuração. */
import { api } from '../core/api.js';
import { h } from '../core/dom.js';
import { ago } from '../core/format.js';
import { badge, empty, head } from '../core/ui.js';

async function viewAnsible() {
  const o = await api('GET', '/api/ansible');
  const st = r => (r.status === 'failed' ? 'failed' : r.check_mode && r.changed ? 'warning' : 'success');
  const node = h(
    'div',
    {},
    head('Ansible', 'Execuções de playbooks, servidores e desvio de configuração'),
    o.alerts.length
      ? h(
          'div',
          { class: 'card', style: 'margin-bottom:16px' },
          o.alerts.map(a =>
            h(
              'div',
              { class: 'check' },
              badge(a.severity === 'critical' ? 'failed' : 'warning', a.severity === 'critical' ? 'crítico' : 'atenção'),
              h('div', {}, h('b', {}, a.title), h('div', { class: 'muted' }, a.detail)),
            ),
          ),
        )
      : null,
    h(
      'div',
      { class: 'grid g4', style: 'margin-bottom:16px' },
      h(
        'div',
        { class: 'card kpi ' + (o.last && o.last.status !== 'failed' ? 'good' : o.last ? 'bad' : '') },
        h('div', { class: 'muted' }, 'Última execução'),
        h('div', { class: 'big' }, o.last ? (o.last.status === 'failed' ? 'falhou' : 'ok') : '—'),
        h('div', { class: 'hint' }, o.last ? ago(o.last.started_at) : 'nenhuma ainda'),
      ),
      h('div', { class: 'card kpi' }, h('div', { class: 'muted' }, 'Servidores vistos'), h('div', { class: 'big' }, o.hosts.length)),
      h(
        'div',
        { class: 'card kpi ' + (o.unmanaged_servers.length ? 'bad' : 'good') },
        h('div', { class: 'muted' }, 'Sem Ansible'),
        h('div', { class: 'big' }, o.unmanaged_servers.length),
        h('div', { class: 'hint' }, o.unmanaged_servers.join(', ')),
      ),
      h('div', { class: 'card kpi' }, h('div', { class: 'muted' }, 'Alerta se parado há'), h('div', { class: 'big' }, o.stale_days + ' d')),
    ),
    h(
      'div',
      { class: 'grid g2' },
      h(
        'div',
        { class: 'card' },
        h('h2', {}, 'Servidores'),
        o.hosts.length
          ? h(
              'table',
              {},
              h(
                'thead',
                {},
                h(
                  'tr',
                  {},
                  ['Host', 'Ok', 'Alterados', 'Falhas', 'Quando'].map(x => h('th', {}, x)),
                ),
              ),
              h(
                'tbody',
                {},
                o.hosts.map(x =>
                  h(
                    'tr',
                    {},
                    h('td', {}, h('b', {}, x.name)),
                    h('td', {}, x.ok),
                    h('td', {}, x.changed),
                    h('td', {}, x.failed ? badge('failed', x.failed) : '0'),
                    h('td', { class: 'muted' }, ago(x.at)),
                  ),
                ),
              ),
            )
          : empty('Nenhum host reportou ainda.'),
      ),
      h(
        'div',
        { class: 'card' },
        h('h2', {}, 'Execuções recentes'),
        o.runs.length
          ? h(
              'table',
              {},
              h(
                'thead',
                {},
                h(
                  'tr',
                  {},
                  ['', 'Playbook', 'Tarefas', 'Duração', 'Quando'].map(x => h('th', {}, x)),
                ),
              ),
              h(
                'tbody',
                {},
                o.runs
                  .slice(0, 12)
                  .map(r =>
                    h(
                      'tr',
                      {},
                      h('td', {}, badge(st(r), r.check_mode ? 'simulação' : r.status === 'failed' ? 'falhou' : 'ok')),
                      h('td', {}, r.playbook),
                      h(
                        'td',
                        { class: 'muted' },
                        `${r.ok} ok · ${r.changed} alt.` + (r.failed + r.unreachable ? ` · ${r.failed + r.unreachable} falhas` : ''),
                      ),
                      h('td', {}, Math.round(r.duration) + ' s'),
                      h('td', { class: 'muted' }, ago(r.started_at)),
                    ),
                  ),
              ),
            )
          : empty('Sem execuções.'),
      ),
    ),
    h(
      'div',
      { class: 'card', style: 'margin-top:16px' },
      h('h2', {}, 'Como ligar'),
      h(
        'pre',
        { class: 'log' },
        'export PANEL_URL=http://127.0.0.1:8090\nexport PANEL_TOKEN=<token de API criado em Configurações>\nmake configure PANEL_PASSWORD=...   # relata cada execução ao painel\nmake ansible-drift                   # simulação (--check): mostra desvios',
      ),
    ),
  );
  return { node, poll: true, every: 15000 };
}

export { viewAnsible };
