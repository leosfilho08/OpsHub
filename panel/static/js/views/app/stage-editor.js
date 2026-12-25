/* Etapas extras do pipeline (até 5): o mesmo editor na aplicação e na Pipeline padrão. */
import { h } from '../../core/dom.js';
import { btn, field, iconBtn, toast } from '../../core/ui.js';
import { flow } from './pipelines.js';

const LABELS = {
  source: 'Código',
  test: 'Testes',
  build: 'Build',
  security: 'Segurança',
  ci: 'CI (GitHub/GitLab)',
  approval: 'Aprovação',
  backup: 'Backup',
  release: 'Release',
  candidate: 'Candidato',
  canary: 'Canário',
  bluegreen: 'Blue-green',
  deploy: 'Deploy',
  smoke: 'Smoke test',
};

/** Desenho das etapas que o próximo pipeline terá com estas opções. */
const planPreview = ({ custom, ci, approval, backup, release, strategy }) => {
  const names = [
    'source',
    'test',
    ...custom.map(c => c.name || 'etapa'),
    'build',
    'security',
    ci && 'ci',
    approval && 'approval',
    backup && 'backup',
    release && 'release',
    'candidate',
    ['canary', 'bluegreen'].includes(strategy) && strategy,
    'deploy',
    'smoke',
  ].filter(Boolean);
  return flow(names.map(n => ({ name: n, label: LABELS[n] || n, status: 'pending' })));
};

/** Devolve { node, read(), write(lista) }. onChange roda a cada mudança feita pela pessoa. */
function stageEditor(initial, { disabled, onChange }) {
  let list = [];
  const box = h('div', {});
  const text = (c, key, cls) =>
    h('input', {
      value: c[key],
      class: cls,
      disabled,
      oninput: e => {
        c[key] = e.target.value;
        onChange();
      },
    });
  const card = (c, i) =>
    h(
      'div',
      { class: 'card mt3' },
      h(
        'div',
        { class: 'form' },
        field('Nome', text(c, 'name')),
        field('Imagem Docker', text(c, 'image', 'mono')),
        field('Comando', text(c, 'command', 'mono'), 'full'),
      ),
      h(
        'div',
        { class: 'row mt2' },
        h(
          'label',
          { class: 'opt' },
          h('input', {
            type: 'checkbox',
            checked: !!c.allow_failure,
            disabled,
            onchange: e => {
              c.allow_failure = e.target.checked;
              onChange();
            },
          }),
          'Pode falhar sem barrar o deploy',
        ),
        !disabled &&
          h(
            'span',
            { class: 'right' },
            iconBtn('trash', 'Remover etapa ' + c.name, () => {
              list.splice(i, 1);
              draw();
              onChange();
            }),
          ),
      ),
    );
  const draw = () => box.replaceChildren(...list.map(card));
  const write = stages => {
    list = (stages || []).map(x => ({ ...x }));
    draw();
  };
  const append = () => {
    if (list.length >= 5) return toast('No máximo 5 etapas', true);
    list.push({ name: 'lint', image: 'node:22-alpine', command: 'npm run lint', allow_failure: false });
    draw();
    onChange();
  };
  write(initial);
  const node = h('div', {}, box, !disabled && h('div', { class: 'mt3' }, btn('Adicionar etapa', append, 'sm', { icon: 'plus' })));
  return { node, read: () => list.map(x => ({ ...x })), write };
}

export { planPreview, stageEditor };
