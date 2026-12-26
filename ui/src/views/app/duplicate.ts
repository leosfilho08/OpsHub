/* Duplicar uma aplicação e mudar as etiquetas dela. */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { named } from '../../core/form';
import { count } from '../../core/format';
import { go, render } from '../../core/router';
import { alertBox, badge, field, modal, toggle } from '../../core/ui';

const tagList = tags =>
  tags.length > 0 &&
  h(
    'div',
    { class: 'tags' },
    tags.map(t => badge('skipped', t)),
  );

/** Etiquetas em caixas para marcar, mais um campo para criar. Devolve { node, read() }. */
export function tagsField(tags, known) {
  const box = h('div', { class: 'row' }),
    on = new Map<string, boolean>(known.concat(tags.filter(t => !known.includes(t))).map(t => [t, tags.includes(t)]));
  const input = h('input', { placeholder: 'por exemplo, o nome do projeto', maxLength: 30 });
  const chip = t =>
    h(
      'label',
      { class: 'chipcheck' },
      h('input', { type: 'checkbox', checked: on.get(t), onchange: e => on.set(t, e.target.checked) }),
      h('span', {}, t),
    );
  const add = () => {
    for (const raw of input.value.split(',')) {
      const t = raw.trim().replace(/\s+/g, ' ');
      if (!t) continue;
      const same = [...on.keys()].find(k => k.toLowerCase() === t.toLowerCase());
      on.set(same || t, true);
    }
    input.value = '';
    box.replaceChildren(...[...on.keys()].map(chip));
  };
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter' || e.key === ',') {
      e.preventDefault();
      add();
    }
  });
  add();
  return {
    node: h('div', {}, box, field('Nova etiqueta', input, on.size ? 'mt3' : '', 'Enter acrescenta. Até 8 por aplicação.')),
    read: () => (add(), [...on].filter(([, yes]) => yes).map(([t]) => t)),
  };
}

export async function editTags(a) {
  const known = await act(() => api('GET', '/api/tags'));
  if (!known) return;
  const tags = tagsField(a.tags, known);
  modal(
    'Etiquetas de ' + a.name,
    h('div', {}, h('p', { class: 'muted' }, 'Servem para agrupar e filtrar a lista de aplicações.'), tags.node),
    async () => {
      if (!(await act(() => api('PATCH', '/api/apps/' + a.id, { tags: tags.read() }), 'Etiquetas salvas'))) return false;
      render();
    },
  );
}

export async function duplicateApp(a) {
  const plan = await act(() => api('GET', `/api/apps/${a.id}/duplicate-plan`));
  if (!plan) return;
  if (plan.refusal) return modal('Duplicar ' + a.name, h('p', {}, plan.refusal), null);
  const name = h('input', { value: plan.name, maxLength: 40 }),
    repo = h('input', { value: plan.repo_url, class: 'mono' }),
    branch = h('input', { value: plan.branch, class: 'mono' }),
    dir = h('input', { value: plan.context_dir, class: 'mono' });
  const [envRow, env] = toggle(
    'Variáveis e grupos',
    `${count(plan.envs, 'variável própria', 'variáveis próprias')}, com os segredos.`,
    true,
  );
  const [testsRow, tests] = toggle('Testes', `${count(plan.tests, 'teste', 'testes')} da aba Testes.`, true);
  const [dbRow, dbs] = toggle(
    plan.databases.length > 1 ? 'Criar bancos novos, vazios' : 'Criar um banco novo, vazio',
    `Do mesmo tipo de ${plan.databases.join(', ')}. Desligado, a cópia nasce sem banco.`,
    true,
  );
  const [deployRow, deploy] = toggle('Publicar em seguida', 'Desligado, você revisa a cópia antes da primeira publicação.', false);
  const stays = ['as versões publicadas', plan.domain && `o domínio ${plan.domain}`, plan.volumes && 'os arquivos dos volumes'].filter(
    Boolean,
  );
  named({ name, repo_url: repo, branch, context_dir: dir });
  modal(
    'Duplicar ' + a.name,
    h(
      'div',
      {},
      h('p', { class: 'muted' }, 'Cria outra aplicação com a mesma configuração. Depois, cada uma muda sozinha.'),
      field('Nome da cópia', name),
      h(
        'details',
        { class: 'adv mt3' },
        h('summary', {}, 'Usar outro repositório, branch ou pasta'),
        field('Repositório', repo, '', plan.has_token ? 'O token do Git só vai junto se o servidor for o mesmo.' : ''),
        h('div', { class: 'form mt3' }, field('Branch', branch), field('Pasta do código', dir)),
      ),
      h('div', { class: 'mt4' }, plan.envs > 0 && envRow, plan.tests > 0 && testsRow, plan.databases.length > 0 && dbRow, deployRow),
      h('p', { class: 'hint mt3' }, `Não vão junto: ${stays.join(', ')}.`),
    ),
    async () => {
      const r = await act(
        () =>
          api('POST', `/api/apps/${a.id}/duplicate`, {
            name: name.value.trim(),
            repo_url: repo.value.trim() === plan.repo_url ? '' : repo.value.trim(),
            branch: branch.value.trim(),
            context_dir: dir.value.trim(),
            env: env.checked,
            tests: tests.checked,
            databases: plan.databases.length > 0 && dbs.checked,
            deploy: deploy.checked,
          }),
        'Aplicação duplicada',
      );
      if (!r) return false;
      go(r.deployment ? `#/apps/${r.id}/pipelines/${r.deployment}` : `#/apps/${r.id}`);
      const todo = [
        r.skipped.length && `Apontavam para o banco da original e ficaram de fora: ${r.skipped.join(', ')}. Preencha em Variáveis.`,
        ...r.notes,
      ].filter(Boolean);
      if (todo.length)
        modal(
          `${r.name} criada`,
          alertBox(
            r.skipped.length ? 'warn' : 'info',
            'Bom saber',
            h(
              'ul',
              { class: 'm0' },
              todo.map(x => h('li', {}, x)),
            ),
          ),
          null,
        );
    },
    'Duplicar',
  );
}

export { tagList };
