/* Aba Configurar pipeline (formulário e código). */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { count } from '../../core/format.js';
import { go, render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { alertBox, badge, btn, copy, field, iconBtn, item, menuBtn, modal, section, toast } from '../../core/ui.js';
import { flow } from './pipelines.js';

async function tabFlow(a) {
  const gh = await api('GET', '/api/github').catch(() => null),
    ghApp = gh && gh.apps.find(x => x.app_id === a.id),
    ghOn = !!(ghApp && ghApp.has_token),
    isGh = !!(ghApp && ghApp.is_git);
  const compose = a.kind === 'compose',
    dis = !can('dev'),
    f = {};
  const txt = (k, ph, mono) => (f[k] = h('input', { value: a[k] ?? '', placeholder: ph || '', disabled: dis, class: mono ? 'mono' : '' }));
  const chk = k => (f[k] = h('input', { type: 'checkbox', checked: !!a[k], disabled: dis, onchange: () => draw() }));
  const sw = (k, label, hint) =>
    h(
      'label',
      { class: 'switch' },
      f[k] || chk(k),
      h('span', { class: 'sw' }),
      h('span', {}, h('b', {}, label), hint && h('span', { class: 'hint block' }, hint)),
    );
  const custom = (a.custom_stages || []).map(x => ({ ...x }));
  const crow = h('div', {});
  const drawCustom = () => {
    crow.replaceChildren(
      ...custom.map((c, i) =>
        h(
          'div',
          { class: 'card mt3' },
          h(
            'div',
            { class: 'form' },
            field(
              'Nome',
              h('input', {
                value: c.name,
                disabled: dis,
                oninput: e => {
                  c.name = e.target.value;
                  draw();
                },
              }),
            ),
            field(
              'Imagem Docker',
              h('input', {
                value: c.image,
                class: 'mono',
                disabled: dis,
                oninput: e => {
                  c.image = e.target.value;
                },
              }),
            ),
            field(
              'Comando',
              h('input', {
                value: c.command,
                class: 'mono',
                disabled: dis,
                oninput: e => {
                  c.command = e.target.value;
                },
              }),
              'full',
            ),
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
                disabled: dis,
                onchange: e => {
                  c.allow_failure = e.target.checked;
                },
              }),
              'Pode falhar sem barrar o deploy',
            ),
            !dis &&
              h(
                'span',
                { class: 'right' },
                iconBtn('trash', 'Remover etapa ' + c.name, () => {
                  custom.splice(i, 1);
                  drawCustom();
                  draw();
                }),
              ),
          ),
        ),
      ),
    );
  };
  const preview = h('div', {});
  function draw() {
    const names = [
      'source',
      'test',
      ...custom.map(c => c.name || 'etapa'),
      'build',
      'security',
      ...(f.require_ci.checked ? ['ci'] : []),
      ...(f.require_approval.checked ? ['approval'] : []),
      ...(f.backup_before_deploy.checked ? ['backup'] : []),
      ...(f.release_command.value ? ['release'] : []),
      'candidate',
      'deploy',
      'smoke',
    ];
    const labels = {
      source: 'Código',
      test: 'Testes',
      build: 'Build',
      security: 'Segurança',
      ci: 'CI (GitHub/GitLab)',
      approval: 'Aprovação',
      backup: 'Backup',
      release: 'Release',
      candidate: 'Candidato',
      deploy: 'Deploy',
      smoke: 'Smoke test',
    };
    preview.replaceChildren(
      flow(
        names.map(n => ({ name: n, label: labels[n] || n, status: 'pending' })),
        null,
        () => {},
      ),
    );
  }
  ['branch', 'context_dir', 'dockerfile', 'health_path', 'test_image', 'test_command', 'memory', 'cpus', 'container_port'].forEach(k =>
    txt(k, '', k.includes('command')),
  );
  f.release_command = txt('release_command', 'ex.: npm run migrate', true);
  f.release_command.oninput = draw;
  ['trivy', 'trivy_block', 'auto_deploy', 'require_approval', 'backup_before_deploy', 'require_ci'].forEach(chk);
  const save = async () => {
    const b = { custom_stages: custom };
    for (const k of [
      'branch',
      'context_dir',
      'dockerfile',
      'health_path',
      'test_image',
      'test_command',
      'memory',
      'cpus',
      'release_command',
    ])
      b[k] = f[k].value;
    b.container_port = Number(f.container_port.value);
    for (const k of ['trivy', 'trivy_block', 'auto_deploy', 'require_approval', 'backup_before_deploy', 'require_ci']) b[k] = f[k].checked;
    if (await act(() => api('PATCH', '/api/apps/' + a.id, b), 'Pipeline salvo. Vale a partir do próximo deploy')) {
      render();
      return true;
    }
    return false;
  };
  const toml = () => {
    const L = ['[app]', `port = ${f.container_port.value}`, `health_path = "${f.health_path.value}"`, ''];
    if (f.release_command.value) L.push('[release]', `command = "${f.release_command.value}"`, '');
    if (f.test_command.value) L.push('[test]', `image = "${f.test_image.value}"`, `command = "${f.test_command.value}"`, '');
    L.push(
      '[security]',
      `trivy = ${f.trivy.checked}`,
      `trivy_block = ${f.trivy_block.checked}`,
      '',
      '[deploy]',
      `approval = ${f.require_approval.checked}`,
      `backup = ${f.backup_before_deploy.checked}`,
      `require_ci = ${f.require_ci.checked}`,
      '',
    );
    custom.forEach(c =>
      L.push(
        '[[stage]]',
        `name = "${c.name}"`,
        `image = "${c.image}"`,
        `command = "${c.command}"`,
        ...(c.allow_failure ? ['allow_failure = true'] : []),
        '',
      ),
    );
    return L.join('\n');
  };
  const workflow = () =>
    `name: CI\non:\n  push:\n    branches: [${f.branch.value || 'main'}]\n  pull_request:\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n      - run: ${f.test_command.value || 'echo "sem testes"'}\n# O Terabits espera este CI terminar antes de publicar (opção "Exigir CI") e\n# marca o commit com o status "terabits/deploy" depois do deploy.`;
  const show = (title, text) =>
    modal(
      title,
      h(
        'div',
        {},
        h('pre', { class: 'log' }, text),
        h('div', { class: 'row mt3' }, h('button', { class: 'btn sm', onclick: () => copy(text) }, 'Copiar')),
      ),
    );
  const pc = await api('GET', `/api/apps/${a.id}/pipeline-code`).catch(() => ({ code: '', repo_overrides: false }));
  const ed = h(
    'textarea',
    {
      class: 'mono code',
      'aria-label': 'Código do pipeline',
      rows: 16,
      spellcheck: 'false',
      disabled: dis,
      placeholder: '# Escreva o código do pipeline (TOML) ou clique em "Gerar a partir do formulário".',
    },
    pc.code,
  );
  const res = h('div', { class: 'hint mt2' });
  let tmr;
  const lint = async () => {
    const code = ed.value;
    if (!code.trim()) {
      res.replaceChildren('Vazio: vale a configuração do formulário.');
      return null;
    }
    try {
      const r = await api('POST', '/api/pipeline-code/check', { code });
      res.replaceChildren(
        r.ok
          ? h(
              'div',
              {},
              badge('success', 'válido'),
              ' etapas: ',
              r.stages.join(', '),
              r.applies.length ? h('div', { class: 'muted' }, 'sobrescreve: ' + r.applies.join(', ')) : '',
            )
          : h(
              'div',
              {},
              badge('failed', count(r.errors.length, 'erro', 'erros')),
              r.errors.map(e => h('div', { class: 'mono t-bad' }, e)),
            ),
      );
      return r.ok;
    } catch (e) {
      res.replaceChildren(e.message);
      return null;
    }
  };
  ed.oninput = () => {
    clearTimeout(tmr);
    tmr = setTimeout(lint, 350);
  };
  ed.onkeydown = e => {
    if (e.key === 'Tab') {
      e.preventDefault();
      const p = ed.selectionStart;
      ed.setRangeText('  ', p, ed.selectionEnd, 'end');
    }
  };
  const generate = () => {
    ed.value = toml();
    lint();
  };
  const saveCode = async () => {
    if (ed.value.trim() && !(await lint())) return toast('Corrija os erros antes de salvar', true);
    if (await act(() => api('PUT', `/api/apps/${a.id}/pipeline-code`, { code: ed.value }), 'Código salvo. Vale no próximo deploy'))
      render();
  };
  const codeSection = section(
    'Como código',
    'O mesmo pipeline em TOML, conferido enquanto você digita. Vale quando o repositório não tem um terabits.toml.',
    pc.repo_overrides &&
      h('div', { class: 'mb4' }, alertBox('warn', 'O repositório tem um terabits.toml', 'Ele vale mais do que este código a cada deploy.')),
    ed,
    res,
    !dis && h('div', { class: 'row mt3' }, btn('Salvar código', saveCode), btn('Gerar a partir do formulário', generate, 'ghost')),
  );
  const start = async (path, msg) => {
    if (!(await save())) return;
    const r = await act(() => api('POST', `/api/apps/${a.id}/${path}`), msg);
    if (r) go(`#/apps/${a.id}/pipelines/${r.deployment}`);
  };
  const addStage = () => {
    if (custom.length >= 5) return toast('No máximo 5 etapas', true);
    custom.push({ name: 'lint', image: 'node:22-alpine', command: 'npm run lint', allow_failure: false });
    drawCustom();
    draw();
  };
  const node = h(
    'div',
    {},
    h(
      'div',
      { class: 'card' },
      h(
        'div',
        { class: 'dt-bar' },
        h(
          'div',
          { class: 'grow' },
          h('h2', {}, 'Etapas do próximo pipeline'),
          h('p', { class: 'hint m0' }, 'Muda na hora conforme você liga ou desliga as opções.'),
        ),
        menuBtn(
          'Exportar',
          item('copy', 'Gerar terabits.toml', () => show('terabits.toml, para a raiz do repositório', toml())),
          item('copy', 'Gerar workflow do GitHub', () => show('.github/workflows/ci.yml', workflow())),
        ),
      ),
      preview,
    ),
    h(
      'div',
      { class: 'sections mt5' },
      section(
        'Código',
        'De onde vem e quando o pipeline começa.',
        h('div', { class: 'form' }, field('Branch', f.branch), field('Pasta do código', f.context_dir)),
        sw('auto_deploy', 'Deploy automático a cada commit', 'O painel consulta o repositório a cada minuto, ou na hora com o webhook.'),
      ),
      section(
        'Testes',
        'Rodam antes do build. Se falharem, nada é publicado.',
        h('div', { class: 'form' }, field('Imagem', f.test_image), field('Comando', f.test_command)),
        h('h3', { class: 'mt5' }, 'Etapas extras'),
        h('p', { class: 'hint' }, 'Até 5, depois dos testes. Rodam dentro da pasta do código.'),
        crow,
        !dis && h('div', { class: 'mt3' }, btn('Adicionar etapa', addStage, 'sm', { icon: 'plus' })),
      ),
      section(
        'Build e segurança',
        'Segredos no código sempre bloqueiam.',
        !compose && field('Dockerfile', f.dockerfile),
        sw('trivy', 'Procurar vulnerabilidades na imagem (Trivy)', 'Mostra as críticas que já têm correção.'),
        sw('trivy_block', 'Vulnerabilidade crítica bloqueia o deploy', 'Desligado, o pipeline avisa e segue.'),
      ),
      section(
        'Liberação',
        'O que precisa acontecer antes de tocar na produção.',
        sw(
          'require_ci',
          'Exigir CI verde',
          !isGh
            ? 'Só para repositórios do GitHub e do GitLab.'
            : !ghOn
              ? 'Falta o token em GitHub e GitLab.'
              : 'Espera os testes do commit. Se falharem, a produção não muda.',
        ),
        !ghOn && isGh && h('p', {}, h('a', { href: '#/github' }, 'Configurar GitHub e GitLab')),
        sw('require_approval', 'Aprovação de um administrador', 'O pipeline pausa até alguém aprovar.'),
        sw('backup_before_deploy', 'Backup antes do deploy', 'Bancos vinculados e volumes.'),
        !compose && field('Comando de release', f.release_command, 'mt4', 'Roda antes de publicar, por exemplo a migração do banco.'),
      ),
      section(
        'Publicação',
        'Sobe um candidato, testa, troca uma réplica por vez e confere. Se falhar, volta sozinho.',
        h(
          'div',
          { class: 'form' },
          field('Porta do container', f.container_port),
          field('Health check', f.health_path),
          field('Memória', f.memory, '', 'Por exemplo 512m.'),
          field('CPUs', f.cpus, '', 'Por exemplo 1 ou 0.5.'),
        ),
      ),
      codeSection,
      can('dev') &&
        h(
          'div',
          { class: 'savebar' },
          h('span', { class: 'hint grow' }, 'Vale a partir do próximo deploy.'),
          btn('Salvar e testar sem publicar', () => start('check', 'Validação iniciada'), 'ghost'),
          btn('Salvar e publicar', () => start('deploy', 'Pipeline iniciado')),
          btn('Salvar pipeline', save, 'pri'),
        ),
    ),
  );
  drawCustom();
  draw();
  if (pc.code) lint();
  return { node };
}

export { tabFlow };
