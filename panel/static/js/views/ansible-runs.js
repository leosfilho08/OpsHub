/* Execuções do Ansible relatadas ao painel, por qualquer máquina, e desvio de configuração. */
import { api } from '../core/api.js';
import { h } from '../core/dom.js';
import { ago } from '../core/format.js';
import { dataTable } from '../core/table.js';
import { alertBox, badge, copy, empty, iconBtn, kpis } from '../core/ui.js';

const SETUP = `export PANEL_URL=http://127.0.0.1:8090
export PANEL_TOKEN=<token de API criado em Configurações, Minha conta>
make configure PANEL_PASSWORD=...   # relata cada execução ao painel
make ansible-drift                  # simulação (--check): mostra desvios`;

const failed = r => r.status === 'failed';
const outcome = r =>
  badge(failed(r) ? 'failed' : r.check_mode && r.changed ? 'warning' : 'success', r.check_mode ? 'simulação' : failed(r) ? 'falhou' : 'ok');
const muted = text => h('span', { class: 'muted' }, text);

const hosts = list =>
  dataTable({
    key: 'ansible-hosts',
    title: 'Servidores',
    rows: list,
    search: x => x.name,
    placeholder: 'Buscar servidor',
    size: 10,
    none: empty('Nenhum servidor reportou ainda', 'Os servidores aparecem depois da primeira execução.'),
    columns: [
      { name: 'Nome', sort: x => x.name, cell: x => h('b', {}, x.name) },
      { name: 'Tarefas ok', sort: x => x.ok, cell: x => String(x.ok) },
      { name: 'Alteradas', sort: x => x.changed, cell: x => String(x.changed) },
      { name: 'Falhas', sort: x => x.failed, cell: x => (x.failed ? badge('failed', String(x.failed)) : '0') },
      { name: 'Quando', sort: x => x.at, cell: x => muted(ago(x.at)) },
    ],
  });

const runs = list =>
  dataTable({
    key: 'ansible-runs',
    title: 'Execuções recentes',
    rows: list,
    search: r => r.playbook,
    placeholder: 'Buscar playbook',
    size: 10,
    none: empty('Sem execuções ainda'),
    columns: [
      { name: 'Playbook', sort: r => r.playbook, cell: r => h('span', { class: 'mono' }, r.playbook) },
      { name: 'Resultado', sort: r => r.status, cell: outcome },
      {
        name: 'Tarefas',
        cell: r =>
          muted(`${r.ok} ok, ${r.changed} alteradas` + (r.failed + r.unreachable ? `, ${r.failed + r.unreachable} com falha` : '')),
      },
      { name: 'Duração', sort: r => r.duration, cell: r => Math.round(r.duration) + ' s' },
      { name: 'Quando', sort: r => r.started_at, cell: r => muted(ago(r.started_at)) },
    ],
  });

/** Indicadores, servidores e execuções; é o corpo da aba Resumo. */
export async function runsOverview() {
  const o = await api('GET', '/api/ansible');
  return h(
    'div',
    {},
    o.alerts.length > 0 &&
      h(
        'div',
        { class: 'stack mb5' },
        o.alerts.map(a => alertBox(a.severity === 'critical' ? 'bad' : 'warn', a.title, a.detail)),
      ),
    h(
      'div',
      { class: 'mb5' },
      kpis('Situação do Ansible', [
        [
          'Última execução',
          o.last ? (failed(o.last) ? 'falhou' : 'ok') : '—',
          o.last ? ago(o.last.started_at) : 'nenhuma ainda',
          o.last && (failed(o.last) ? 'bad' : 'ok'),
        ],
        ['Servidores vistos', o.hosts.length],
        ['Sem Ansible', o.unmanaged_servers.length, o.unmanaged_servers.join(', '), o.unmanaged_servers.length ? 'warn' : ''],
        ['Avisa se ficar parado por', o.stale_days + ' dias'],
      ]),
    ),
    hosts(o.hosts),
    runs(o.runs),
    h(
      'details',
      { class: 'adv mt4' },
      h('summary', {}, 'Rodar pelo terminal e relatar ao painel'),
      h(
        'div',
        { class: 'row nw' },
        h('pre', { class: 'log grow' }, SETUP),
        iconBtn('copy', 'Copiar comandos', () => copy(SETUP)),
      ),
    ),
  );
}
