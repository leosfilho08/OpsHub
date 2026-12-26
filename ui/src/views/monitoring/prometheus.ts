/* Aba Prometheus: o que é lido, o que falhou, por quê e o que fazer, sem precisar abrir o Prometheus. */
import { api } from '../../core/api';
import { h } from '../../core/dom';
import { ago, count } from '../../core/format';
import { S } from '../../core/state';
import { linked } from '../../core/places';
import { dataTable } from '../../core/table';
import { alertBox, badge, empty } from '../../core/ui';
import { powerCard } from './power';
import { versions } from './versions';

const STATE = {
  ok: ['success', 'funcionando'],
  down: ['failed', 'com falha'],
  wait: ['info', 'aguardando'],
  off: ['skipped', 'não ligado'],
};
const RULE = {
  firing: ['failed', 'avisando agora'],
  pending: ['warning', 'em observação'],
  broken: ['failed', 'regra com erro'],
  inactive: ['success', 'sem problema'],
};
const OWN = {
  yes: ['success', 'publica', 'Requisições e erros dela aparecem no Grafana.'],
  no: ['skipped', 'não publica', 'É normal: /metrics é opcional. Situação, resposta, CPU e memória são medidas do mesmo jeito.'],
  down: ['failed', 'sem resposta', 'A aplicação não respondeu. Veja o motivo na Visão central.'],
  cluster: ['skipped', 'não se aplica', 'Roda em cluster ou em servidor fora do ar, onde o painel não lê /metrics.'],
};

const named = (name, what) => [h('b', { class: 'block' }, name), h('span', { class: 'hint' }, what)];
const reason = (why, fix, fine?) =>
  why ? [h('span', { class: 'block' }, why), fix && h('span', { class: 'hint' }, linked(fix))] : h('span', { class: 'muted' }, fine);

const programs = list =>
  dataTable({
    key: 'prom-programs',
    title: 'Programas',
    rows: list,
    columns: [
      { name: 'Programa', cell: p => named(p.name, p.what) },
      { name: 'Situação', cell: p => badge(...STATE[p.state]) },
      { name: 'O que está acontecendo', cell: p => reason(p.why, p.fix, 'Respondendo normalmente.') },
    ],
  });

const scrapes = list =>
  dataTable({
    key: 'prom-scrapes',
    title: 'O que o Prometheus lê',
    rows: list,
    none: empty('O Prometheus não tem nada para ler', 'Confira o arquivo monitoring/prometheus.yml.'),
    columns: [
      { name: 'Origem', cell: s => named(s.name, s.what) },
      { name: 'Situação', cell: s => badge(...STATE[s.state]) },
      {
        name: 'O que está acontecendo',
        cell: s => h('div', { title: s.error || null }, reason(s.why, s.fix, 'Lido ' + ago(s.at) + '.')),
      },
    ],
  });

const own = list =>
  dataTable({
    key: 'prom-apps',
    title: 'Métricas próprias das aplicações',
    rows: list,
    none: empty('Nenhuma aplicação publicada ainda'),
    columns: [
      { name: 'Aplicação', cell: a => h('a', { href: `#/apps/${a.id}/metrics` }, a.name) },
      { name: '/metrics', cell: a => badge(OWN[a.metrics][0], OWN[a.metrics][1]) },
      { name: 'O que isso quer dizer', cell: a => h('span', { class: 'muted' }, OWN[a.metrics][2]) },
    ],
  });

const ruleTable = (key, list) =>
  dataTable({
    key,
    rows: list,
    columns: [
      { name: 'Regra', cell: r => named(r.title, r.name) },
      { name: 'Situação', cell: r => badge(...(RULE[r.state] || RULE.inactive)) },
      {
        name: 'O que está acontecendo',
        cell: r =>
          r.state === 'inactive'
            ? h('span', { class: 'muted' }, 'Nada a fazer.')
            : reason(r.why || r.hits.join('. ') || 'A condição da regra foi atingida.', r.fix),
      },
    ],
  });

// só o que pede atenção fica à vista; as regras sem problema ficam recolhidas
function rules(list) {
  const active = list.filter(r => r.state !== 'inactive'),
    calm = list.filter(r => r.state === 'inactive');
  return h(
    'section',
    { class: 'mt5' },
    h('h2', { class: 'mb3' }, 'Regras de alerta'),
    active.length > 0 && ruleTable('prom-rules', active),
    calm.length > 0 &&
      h(
        'details',
        { class: 'mt3' },
        h('summary', {}, count(calm.length, 'regra sem problema', 'regras sem problema')),
        ruleTable('prom-calm', calm),
      ),
  );
}

function summary({ programs: list, scrapes: reads, rules: all }) {
  const dead = list.filter(p => p.state === 'down'),
    failing = (reads || []).filter(s => s.state === 'down'),
    firing = (all || []).filter(r => r.state === 'firing');
  if (dead.length)
    return alertBox(
      'bad',
      `${dead.map(p => p.name).join(' e ')} fora do ar`,
      'A Visão central continua funcionando: ela usa as medições do próprio painel.',
    );
  if (failing.length)
    return alertBox(
      'warn',
      count(failing.length, 'leitura com falha', 'leituras com falha'),
      `Os gráficos que dependem de ${failing.map(f => f.name).join(', ')} ficam vazios até isso ser resolvido. O motivo e a correção estão na lista.`,
    );
  if (!reads) return alertBox('info', 'O Prometheus não está ligado ao painel', 'Informe o endereço em Integrações, Grafana e Prometheus.');
  return alertBox(
    'ok',
    'O Prometheus está lendo tudo',
    firing.length
      ? `${count(firing.length, 'regra está avisando', 'regras estão avisando')} de um problema agora.`
      : 'Nenhuma regra está avisando de problema.',
  );
}

async function prometheus() {
  const power = await powerCard(S.settings.prometheus_url);
  if (power) return power;
  const [stack, news] = await Promise.all([api('GET', '/api/monitoring/stack'), versions()]);
  return h(
    'div',
    {},
    news,
    h('div', { class: 'mb5' }, summary(stack)),
    programs(stack.programs),
    stack.scrapes && scrapes(stack.scrapes),
    own(stack.apps),
    stack.rules && rules(stack.rules),
  );
}

export { prometheus };
