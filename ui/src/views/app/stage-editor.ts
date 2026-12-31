/* Etapas extras do pipeline (até 10): o mesmo editor na aplicação e na Pipeline padrão. */
import { h } from '../../core/dom';
import { field, iconBtn, item, menuBtn, toast } from '../../core/ui';
import { edited } from '../../core/unsaved';
import { flow } from './pipelines';

const LABELS = {
  source: 'Código',
  preflight: 'Pré-verificação',
  scan: 'Análise do código',
  test: 'Testes',
  build: 'Build',
  security: 'Segurança',
  publish: 'Registry',
  ci: 'CI (GitHub/GitLab)',
  approval: 'Aprovação',
  backup: 'Backup',
  release: 'Release',
  candidate: 'Candidato',
  canary: 'Canário',
  bluegreen: 'Blue-green',
  deploy: 'Colocar no ar',
  smoke: 'Conferência',
  verify: 'Testes depois de publicar',
};

const MAX_STAGES = 10;

// pontos de partida para uma etapa extra: a pessoa troca o que precisar
const PRESETS: [string, any][] = [
  ['Conferir código JavaScript', { name: 'lint', image: 'node:22-alpine', command: 'npm ci && npm run lint' }],
  ['Conferir código Python', { name: 'ruff', image: 'python:3.13-slim', command: 'pip install -q ruff && ruff check .' }],
  ['Conferir o Dockerfile', { name: 'dockerfile', image: 'hadolint/hadolint:latest-alpine', command: 'hadolint Dockerfile' }],
  ['Etapa com outro comando', { name: 'minha etapa', image: 'alpine:3', command: 'echo "troque por seu comando"' }],
];

/** Desenho das etapas da próxima publicação com estas opções. As que a pessoa pode ligar aparecem mesmo desligadas. */
const planPreview = ({ test, custom, ci, approval, backup, release, strategy, registry, verify }: Record<string, any>) => {
  const always = names => names.map(n => [n, 'always']),
    onOff = (name, on) => [name, on ? 'on' : 'off'];
  const plan = [
    ...always(['source', 'preflight', 'scan']),
    ['test', test ? 'on' : 'maybe'],
    ...custom.map(c => onOff(c.name || 'etapa', true)),
    ...always(['build', 'security']),
    ...always(registry ? ['publish'] : []),
    onOff('ci', ci),
    onOff('approval', approval),
    onOff('backup', backup),
    onOff('release', release),
    ...always(['candidate']),
    ...(['canary', 'bluegreen'].includes(strategy) ? [onOff(strategy, true)] : []),
    ...always(['deploy', 'smoke']),
    ...(verify === undefined ? [] : [onOff('verify', verify)]),
  ];
  return flow(plan.map(([name, status]) => ({ name, label: LABELS[name] || name, status })));
};

/** Devolve { node, read(), write(lista) }. onChange roda a cada mudança feita pela pessoa. */
function stageEditor(initial, { disabled, onChange }) {
  let list: any[] = [];
  const box = h('div', {});
  const text = (c, key, cls?) =>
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
          'Pode falhar sem barrar a publicação',
        ),
        !disabled &&
          h(
            'span',
            { class: 'right' },
            iconBtn('trash', 'Remover etapa ' + c.name, () => {
              list.splice(i, 1);
              draw();
              edited(box);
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
  const append = stage => {
    if (list.length >= MAX_STAGES) return toast(`No máximo ${MAX_STAGES} etapas`, true);
    list.push({ ...stage, allow_failure: false });
    draw();
    edited(box);
    onChange();
  };
  write(initial);
  const node = h(
    'div',
    {},
    box,
    !disabled &&
      h('div', { class: 'mt3' }, menuBtn('Adicionar etapa', ...PRESETS.map(([name, stage]) => item('plus', name, () => append(stage))))),
  );
  return { node, read: () => list.map(x => ({ ...x })), write };
}

export { MAX_STAGES, PRESETS, planPreview, stageEditor };
