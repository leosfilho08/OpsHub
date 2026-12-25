/* Ansible: criar e editar um modelo de tarefa. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { go, render } from '../../core/router.js';
import { secret } from '../../core/secret.js';
import { btn, chk, drawer, field, iconBtn, sel, toast } from '../../core/ui.js';
import { scheduleField } from './schedule.js';
import { MODES, externalScope, limits, playbookPicker } from './target.js';

// variáveis do playbook: nome, valor e se é segredo (o valor salvo nunca volta para a tela)
function varsField(list, saved) {
  const rows = list.map(v => ({ ...v, saved: saved && v.secret }));
  const box = h('div', {});
  const draw = () =>
    fill(
      box,
      rows.map((v, i) => {
        const value = v.secret
          ? secret({ saved: v.saved, label: 'Valor de ' + (v.name || 'variável') })
          : h('input', {
              value: v.value,
              class: 'mono',
              placeholder: 'valor',
              'aria-label': 'Valor de ' + (v.name || 'variável'),
              autocomplete: 'off',
            });
        value.addEventListener('input', () => (v.value = value.value));
        const [row, on] = chk('Segredo', v.secret);
        on.onchange = () => {
          Object.assign(v, { secret: on.checked, saved: false, value: v.saved ? '' : v.value });
          draw();
          if (v.secret && v.value) box.children[i].querySelector('.secret').value = v.value;
        };
        return h(
          'div',
          { class: 'mb4' },
          h(
            'div',
            { class: 'row nw' },
            h('input', {
              value: v.name,
              class: 'mono grow',
              placeholder: 'nome_da_variavel',
              'aria-label': 'Nome da variável',
              autocomplete: 'off',
              spellcheck: 'false',
              oninput: e => (v.name = e.target.value.trim()),
            }),
            row,
            iconBtn('trash', 'Remover ' + (v.name || 'variável'), () => (rows.splice(i, 1), draw()), 'sm'),
          ),
          h('div', { class: 'mt2' }, value),
        );
      }),
    );
  draw();
  return {
    node: h(
      'div',
      { class: 'fld' },
      h('label', {}, 'Variáveis do playbook'),
      box,
      btn('Adicionar variável', () => (rows.push({ name: '', value: '', secret: false }), draw()), 'sm mt2', { icon: 'plus' }),
      h('div', { class: 'hint' }, 'Os segredos do OpsHub não são enviados a playbooks de fora. Defina aqui o que ele precisar.'),
    ),
    value: () => rows.filter(v => v.name || v.value).map(({ name, value, secret: s }) => ({ name, value, secret: s })),
  };
}

const EMPTY = {
  name: '',
  description: '',
  repo: null,
  playbook: 'site',
  mode: 'check',
  tags: [],
  limit: [],
  groups: {},
  vars: [],
  options: {},
};

/** `start` é um modelo existente (com id: edita; sem id: copia) ou os valores vindos da aba Executar. */
export function taskForm(start, { cfg, repos, tasks }) {
  const t = structuredClone({ ...EMPTY, ...start });
  const name = h('input', { value: t.name, placeholder: 'Atualizar servidores', maxlength: 80 }),
    description = h('input', { value: t.description, placeholder: 'opcional', maxlength: 300 });
  const target = h('div', { class: 'fld' }),
    when = scheduleField(t.schedule);
  let vars = null;
  const draw = () => {
    vars = t.repo ? varsField(t.vars, !!t.id) : null;
    const update = !t.repo && t.playbook === 'update';
    const version = h('input', {
      value: t.options.version || cfg.values.panel_repo_version,
      class: 'mono',
      oninput: () => (t.options.version = version.value.trim()),
    });
    const [restoreRow, restoreDb] = chk('Se falhar, restaurar também o banco do painel', t.options.restore_db);
    restoreDb.onchange = () => (t.options.restore_db = restoreDb.checked);
    fill(
      target,
      field(
        'O que rodar',
        playbookPicker(t, repos, () => ((t.vars = []), draw())),
      ),
      externalScope(t, repos, cfg),
      update && [field('Versão (tag, branch ou commit)', version), restoreRow],
      !update && h('div', { class: 'fld' }, limits(t, cfg)),
      vars && vars.node,
    );
  };
  draw();
  const mode = sel(
    MODES.filter(m => m[0] !== 'ping').map(([k, l, d]) => [k, `${l}: ${d.replace(/ Somente administrador\.$/, '')}`]),
    t.mode,
  );
  const next = sel([['', 'Nada'], ...tasks.filter(x => x.id !== t.id).map(x => [x.id, x.name])], t.next_id || '');
  drawer(
    t.id ? 'Editar modelo' : 'Novo modelo',
    'Uma execução pronta para repetir com um clique ou num horário.',
    h(
      'div',
      {},
      field('Nome', name),
      field('Descrição', description),
      target,
      field('Como rodar', mode),
      when.node,
      field('Quando terminar bem, rodar', next, '', 'A sequência para se esta tarefa falhar ou for cancelada.'),
    ),
    {
      okLabel: t.id ? 'Salvar alterações' : 'Criar modelo',
      onOk: async () => {
        if (when.missing()) return (toast('Complete o horário ou escolha “Só quando alguém clicar”', true), false);
        const body = {
          ...t,
          name: name.value,
          description: description.value,
          mode: mode.value,
          vars: vars ? vars.value() : [],
          schedule: when.value(),
          schedule_on: t.id && t.schedule ? t.schedule_on : true,
          next_id: next.value ? Number(next.value) : null,
        };
        const ok = await act(
          () => api(t.id ? 'PUT' : 'POST', '/api/ansible/tasks' + (t.id ? '/' + t.id : ''), body),
          t.id ? 'Modelo salvo' : 'Modelo criado',
        );
        if (!ok) return false;
        if (location.hash === '#/ansible/modelos') render();
        else go('#/ansible/modelos');
      },
    },
  );
}
