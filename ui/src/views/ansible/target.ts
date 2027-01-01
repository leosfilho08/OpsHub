/* O que um playbook precisa para rodar: qual é, como roda, em quais partes e em quais servidores. Usado em Executar e em Modelos. */
import { h } from '../../core/dom';
import { alertBox, badge, field } from '../../core/ui';

const TAGLAB = {
  common: 'Base e segurança',
  docker: 'Docker',
  panel: 'Opsteira',
  caddy: 'HTTPS (Caddy)',
  monitoring: 'Monitoramento',
  backup: 'Backup',
  worker: 'Servidores de aplicação',
  k3s: 'Kubernetes',
  register: 'Cadastro dos servidores de aplicação',
};

export const MODES = [
  ['syntax', 'Só validar sintaxe', 'Não toca em servidor nenhum.'],
  ['ping', 'Testar conexão', 'Confere SSH e Python em cada servidor.'],
  ['check', 'Simular', 'Mostra o que mudaria, sem mudar nada.'],
  ['apply', 'Aplicar', 'Executa de verdade. Somente administrador.'],
];
export const modeName = k => (MODES.find(m => m[0] === k) || [k, k])[1];

const STATUS = {
  running: ['running', 'em andamento'],
  success: ['success', 'ok'],
  failed: ['failed', 'falhou'],
  cancelled: ['skipped', 'cancelada'],
  timeout: ['failed', 'tempo esgotado'],
  drift: ['warning', 'mudanças pendentes'],
  nohosts: ['warning', 'nenhum servidor'],
};
export const jobBadge = j => badge(...(STATUS[j.status] || ['skipped', j.status]));

/** Nome de quem rodou, com o motivo quando não foi um clique. */
export const jobBy = j => ({ agenda: 'agenda', sequencia: 'sequência' })[j.trigger] || j.actor;

/** Caixas que ligam e desligam valores de uma lista. `set` recebe a lista nova. */
export const picks = (options, list, set) => {
  let now = [...list];
  return h(
    'div',
    { class: 'row' },
    options.map(([v, label]) =>
      h(
        'label',
        { class: 'chipcheck' },
        h('input', {
          type: 'checkbox',
          checked: now.includes(v),
          onchange: e => {
            now = e.target.checked ? [...now, v] : now.filter(x => x !== v);
            set(now);
          },
        }),
        label,
      ),
    ),
  );
};

const OWN = [
  ['site', 'Configurar tudo (site.yml)'],
  ['update', 'Atualizar a Opsteira, com volta automática (update.yml)'],
];

/** Lista com os playbooks da Opsteira e os dos repositórios. `t` tem repo e playbook; trocar limpa o que era do anterior. */
export function playbookPicker(t, repos, changed) {
  const value = (repo, path) => JSON.stringify([repo || null, path]);
  const now = value(t.repo, t.playbook);
  const opt = (repo, path, name) => h('option', { value: value(repo, path), selected: value(repo, path) === now }, name);
  const el = h(
    'select',
    {
      onchange: () => {
        const [repo, playbook] = JSON.parse(el.value);
        Object.assign(t, { repo, playbook, tags: [], limit: [], groups: {} });
        changed();
      },
    },
    h(
      'optgroup',
      { label: 'Da Opsteira' },
      OWN.map(([k, name]) => opt(null, k, name)),
    ),
    repos
      .filter(r => r.playbooks.length)
      .map(r =>
        h(
          'optgroup',
          { label: r.name },
          r.playbooks.map(p => opt(r.id, p.path, p.path + (p.title ? ': ' + p.title : ''))),
        ),
      ),
  );
  if (t.repo && !findPlaybook(t, repos)) el.append(opt(t.repo, t.playbook, t.playbook + ' (não existe mais)'));
  return el;
}

export const findPlaybook = (t, repos) => (repos.find(r => r.id === t.repo)?.playbooks || []).find(p => p.path === t.playbook);

/** Avisos e servidores de um playbook de repositório: quais máquinas fazem o papel de cada grupo que ele pede. */
export function externalScope(t, repos, cfg) {
  const repo = repos.find(r => r.id === t.repo),
    play = findPlaybook(t, repos);
  if (!repo || !play) return null;
  const servers = cfg.inventory.map(s => [s.name, s.name]);
  return h(
    'div',
    { class: 'fld' },
    repo.deps_error && h('div', { class: 'mb4' }, alertBox('warn', 'Faltam dependências deste repositório', repo.deps_error)),
    repo.runs_local &&
      h(
        'div',
        { class: 'mb4' },
        alertBox(
          'warn',
          'Este repositório também roda tarefas na máquina do painel',
          'Confira o código antes: elas usam o mesmo usuário da Opsteira.',
        ),
      ),
    !servers.length &&
      h(
        'div',
        { class: 'mb4' },
        alertBox(
          'info',
          'Nenhum servidor cadastrado',
          '',
          h('a', { class: 'btn sm', href: '#/ansible/config/servidores' }, 'Cadastrar servidor'),
        ),
      ),
    servers.length > 0 &&
      play.needs.map(g =>
        h(
          'div',
          { class: 'fld' },
          h('label', {}, 'Servidores do grupo ', h('code', {}, g)),
          picks(servers, t.groups[g] || [], list => (t.groups[g] = list)),
          h('div', { class: 'hint' }, 'O playbook pede este grupo. Marque quem faz esse papel.'),
        ),
      ),
  );
}

/** Partes (tags) e servidores: opcional. */
export function limits(t, cfg) {
  const tags = t.repo
    ? field(
        'Só estas tags',
        h('input', {
          value: t.tags.join(', '),
          placeholder: 'todas',
          class: 'mono',
          oninput: e => (t.tags = e.target.value.split(/[\s,]+/).filter(Boolean)),
        }),
        '',
        'Separe por vírgula.',
      )
    : h(
        'div',
        { class: 'fld' },
        h('label', {}, 'Só estas partes'),
        picks(
          cfg.tags.map(x => [x, TAGLAB[x] || x]),
          t.tags,
          list => (t.tags = list),
        ),
      );
  return h(
    'details',
    { class: 'adv', open: t.tags.length + t.limit.length > 0 },
    h('summary', {}, 'Limitar a partes ou servidores', h('span', { class: 'hint' }, 'opcional')),
    tags,
    cfg.inventory.length > 0 &&
      h(
        'div',
        { class: 'fld' },
        h('label', {}, 'Só estes servidores'),
        picks(
          cfg.inventory.map(s => [s.name, s.name]),
          t.limit,
          list => (t.limit = list),
        ),
      ),
  );
}
