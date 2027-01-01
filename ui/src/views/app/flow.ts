/* Aba Configurar pipeline (formulário e código). */
import { act, api } from '../../core/api';
import { saveSeen } from '../../core/conflict';
import { h } from '../../core/dom';
import { named } from '../../core/form';
import { go, render } from '../../core/router';
import { can } from '../../core/state';
import { alertBox, btn, copy, field, item, menuBtn, modal, section, toast } from '../../core/ui';
import { codeEditor, quote, stageCode } from './code-editor';
import { inheritance, settingName } from './inherit';
import { APP_WORDS } from './toml-words';
import { MAX_STAGES, planPreview, stageEditor } from './stage-editor';
import { publish } from './publish';
import { windowField } from './window-field';

async function tabFlow(a) {
  const [gh, pc] = await Promise.all([
    api('GET', '/api/github').catch(() => null),
    api('GET', `/api/apps/${a.id}/pipeline-code`).catch(() => ({ code: '', values: {}, repo_overrides: false }) as any),
  ]);
  // o que o código salvo define aparece nos campos, mas só muda no código
  const must = a.pipeline.locked,
    coded: any = pc.repo_overrides
      ? {}
      : Object.fromEntries(Object.entries(pc.values).filter(([k]) => !must.includes(k === 'stages' ? 'custom_stages' : k))),
    fixed = new Set<string>(Object.keys(coded).filter(k => k !== 'stages'));
  if ((coded.stages || []).length) fixed.add('custom_stages');
  a = { ...a, ...coded, ...(fixed.has('custom_stages') && { custom_stages: coded.stages }) };
  const ghApp = gh && gh.apps.find(x => x.app_id === a.id),
    ghOn = !!(ghApp && ghApp.has_token),
    isGh = !!(ghApp && ghApp.is_git);
  const compose = a.kind === 'compose',
    dis = !can('dev'),
    std = inheritance(a, !dis, fixed),
    f: Record<string, any> = {};
  const txt = (k, ph, mono) =>
    (f[k] = h('input', {
      value: a[k] ?? '',
      placeholder: ph || '',
      disabled: dis || fixed.has(k) || std.locked(k),
      class: mono ? 'mono' : '',
    }));
  const chk = k =>
    (f[k] = h('input', {
      type: 'checkbox',
      checked: !!a[k],
      disabled: dis || fixed.has(k) || std.locked(k),
      onchange: () => {
        std.own(k);
        draw();
      },
    }));
  const sw = (k, label, hint) => [
    h(
      'label',
      { class: 'switch' },
      f[k],
      h('span', { class: 'sw' }),
      h('span', {}, h('b', {}, label), hint && h('span', { class: 'hint block' }, hint)),
    ),
    std.line(k, v => {
      f[k].checked = v;
      draw();
    }),
  ];
  // campo que só existe na aplicação, com o aviso de quando o código manda nele
  const own = (label, k, cls?, hint?) => field(label, f[k], cls, fixed.has(k) ? 'Definido no código da pipeline desta aplicação.' : hint);
  const limit = (k, label, hint) => {
    f[k].oninput = () => std.own(k);
    return h(
      'div',
      {},
      field(label, f[k], '', hint),
      std.line(k, v => (f[k].value = v)),
    );
  };
  const stages = stageEditor(a.custom_stages, {
    disabled: dis || fixed.has('custom_stages') || std.locked('custom_stages'),
    onChange: () => {
      std.own('custom_stages');
      draw();
    },
  });
  const preview = h('div', {});
  function draw() {
    preview.replaceChildren(
      planPreview({
        test: f.test_command.value || std.lent('tests') || a.tests_before,
        custom: stages.read(),
        ci: f.require_ci.checked,
        approval: f.require_approval.checked,
        backup: f.backup_before_deploy.checked,
        release: f.release_command.value || std.lent('release'),
        strategy: a.kind === 'web' && a.strategy,
        registry: a.uses_registry,
        verify: a.tests_after,
      }),
    );
  }
  ['branch', 'context_dir', 'dockerfile', 'health_path', 'test_image', 'test_command', 'memory', 'cpus', 'container_port'].forEach(k =>
    txt(k, '', k.includes('command')),
  );
  f.release_command = txt('release_command', 'ex.: npm run migrate', true);
  named(f);
  f.release_command.oninput = () => {
    std.repaint('release');
    draw();
  };
  f.test_command.oninput = () => {
    std.repaint('tests');
    draw();
  };
  ['trivy', 'trivy_block', 'auto_deploy', 'require_approval', 'backup_before_deploy', 'require_ci'].forEach(chk);
  const hours = windowField(a.deploy_window, { disabled: dis || std.locked('deploy_window'), onChange: () => std.own('deploy_window') });
  const save = async () => {
    if (hours.missing()) return void toast(hours.missing(), true);
    const b: Record<string, any> = { ...std.asked(), deploy_window: hours.read(), seen: a.pipeline_rev };
    if (!fixed.has('custom_stages')) b.custom_stages = stages.read();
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
      if (!fixed.has(k)) b[k] = f[k].value;
    if (!fixed.has('container_port')) b.container_port = Number(f.container_port.value);
    for (const k of ['trivy', 'trivy_block', 'auto_deploy', 'require_approval', 'backup_before_deploy', 'require_ci'])
      if (!fixed.has(k)) b[k] = f[k].checked;
    if (await saveSeen('PATCH', '/api/apps/' + a.id, b, 'Pipeline salva. Vale a partir da próxima publicação')) {
      render();
      return true;
    }
    return false;
  };
  // o que segue o padrão sai como comentário: escrito no código, deixaria de acompanhar
  const toml = () => {
    const row = (key, name, value) => (std.follows(key) ? `# ${name} = ${value}   # segue a Pipeline padrão` : `${name} = ${value}`),
      on = key => String(f[key].checked);
    const L = ['[app]', `port = ${f.container_port.value}`, `health_path = ${quote(f.health_path.value)}`, ''];
    if (!compose)
      L.push('[build]', `context = ${quote(f.context_dir.value || '.')}`, `dockerfile = ${quote(f.dockerfile.value || 'Dockerfile')}`, '');
    if (f.release_command.value) L.push('[release]', `command = ${quote(f.release_command.value)}`, '');
    if (f.test_command.value) L.push('[test]', `image = ${quote(f.test_image.value)}`, `command = ${quote(f.test_command.value)}`, '');
    L.push('[security]', row('trivy', 'trivy', on('trivy')), row('trivy_block', 'trivy_block', on('trivy_block')), '');
    L.push(
      '[deploy]',
      row('require_approval', 'approval', on('require_approval')),
      row('backup_before_deploy', 'backup', on('backup_before_deploy')),
      row('require_ci', 'require_ci', on('require_ci')),
      '',
    );
    L.push('[resources]', row('memory', 'memory', quote(f.memory.value)), row('cpus', 'cpus', quote(f.cpus.value)), '');
    if (!std.follows('custom_stages') || fixed.has('custom_stages')) L.push(...stages.read().map(stageCode));
    return L.join('\n');
  };
  const workflow = () =>
    `name: CI\non:\n  push:\n    branches: [${f.branch.value || 'main'}]\n  pull_request:\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v6\n      - run: ${f.test_command.value || 'echo "sem testes"'}\n# A Opsteira espera este CI terminar antes de publicar (opção "Exigir CI") e\n# marca o commit com o status "opsteira/deploy" depois da publicação.`;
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
  const editor = codeEditor(pc.code, {
    url: '/api/pipeline-code/check',
    label: 'Código da pipeline',
    readOnly: dis,
    words: APP_WORDS,
    onSave: () => dis || saveCode(),
    emptyText: 'Vazio: vale o que está nos campos desta página.',
    describe: r =>
      [...r.applies, ...(r.values.stages ? ['custom_stages'] : [])].some(k => must.includes(k))
        ? `Não vale aqui, por ser regra obrigatória: ${must
            .filter(k => r.applies.includes(k) || (k === 'custom_stages' && r.values.stages))
            .map(settingName)
            .join(', ')}. O resto vale mais do que os campos desta página.`
        : r.applies.length || r.values.stages
          ? 'O que está escrito aqui vale mais do que os campos desta página.'
          : 'O código ainda não define nada.',
  });
  const generate = () => {
    const run = () => {
      editor.write(toml());
    };
    if (!editor.read().trim()) return run();
    modal(
      'Trocar o código pelo dos campos?',
      h('p', { class: 'muted' }, 'O que está escrito no editor sai. Nada é salvo ainda.'),
      run,
      'Trocar',
    );
  };
  const saveCode = async () => {
    const r = await editor.check();
    if (!r || !r.ok) return toast('Corrija os erros antes de salvar', true);
    const body = { code: editor.read(), seen: pc.rev };
    if (await saveSeen('PUT', `/api/apps/${a.id}/pipeline-code`, body, 'Código salvo. Vale na próxima publicação')) render();
  };
  const codeSection = section(
    'Como código',
    'A pipeline desta aplicação escrita em TOML. Os comandos rodam em containers neste servidor. Para voltar aos campos, apague o código e salve.',
    pc.repo_overrides &&
      h(
        'div',
        { class: 'mb4' },
        alertBox('warn', 'O repositório tem um opsteira.toml', 'Ele vale mais do que este código a cada publicação.'),
      ),
    editor.node,
    !dis && h('div', { class: 'row mt3' }, btn('Salvar código', saveCode), btn('Gerar a partir do formulário', generate, 'ghost')),
  );
  const start = async (path, msg) => {
    if (!(await save())) return;
    const r = await act(() => api('POST', `/api/apps/${a.id}/${path}`), msg);
    if (r) go(`#/apps/${a.id}/pipelines/${r.deployment}`);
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
          h('h2', {}, 'Etapas da próxima publicação'),
          h('p', { class: 'hint m0' }, 'Muda na hora conforme você liga ou desliga as opções.'),
        ),
        menuBtn(
          'Exportar',
          item('copy', 'Gerar opsteira.toml', () => show('opsteira.toml, para a raiz do repositório', toml())),
          item('copy', 'Gerar workflow do GitHub', () => show('.github/workflows/ci.yml', workflow())),
        ),
      ),
      preview,
    ),
    h(
      'div',
      { class: 'sections mt5' },
      std.active &&
        section(
          'Pipeline padrão',
          'Quem segue o padrão muda junto com ele. Mexer em um ajuste aqui faz ele valer só para esta aplicação.',
          std.bar(),
          h('p', { class: 'hint mt3' }, h('a', { href: '#/pipeline' }, 'Ver a Pipeline padrão')),
        ),
      section(
        'Código',
        'De onde vem e quando a publicação começa.',
        h('div', { class: 'form' }, field('Branch', f.branch), own('Pasta do código', 'context_dir')),
        sw('auto_deploy', 'Publicar a cada commit', 'O painel consulta o repositório a cada minuto, ou na hora com o webhook.'),
        h('div', { class: 'mt4' }, hours.node, std.line('deploy_window', hours.write)),
      ),
      section(
        'Testes',
        'Rodam antes do build. Se falharem, nada é publicado.',
        h('div', { class: 'form' }, own('Imagem', 'test_image'), own('Comando', 'test_command')),
        !fixed.has('test_command') && std.step('tests', () => f.test_command.value.trim()),
        h('h3', { class: 'mt5' }, 'Etapas extras'),
        h('p', { class: 'hint' }, `Até ${MAX_STAGES}, depois dos testes. Rodam dentro da pasta do código.`),
        stages.node,
        std.line('custom_stages', v => {
          stages.write(v);
          draw();
        }),
      ),
      section(
        'Build e segurança',
        'Segredos no código sempre bloqueiam.',
        !compose && own('Dockerfile', 'dockerfile'),
        sw('trivy', 'Procurar vulnerabilidades na imagem (Trivy)', 'Mostra as críticas que já têm correção.'),
        sw('trivy_block', 'Vulnerabilidade crítica bloqueia a publicação', 'Desligado, a publicação avisa e segue.'),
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
              ? 'Falta o token em Integrações, GitHub e GitLab.'
              : 'Espera os testes do commit. Se falharem, a produção não muda.',
        ),
        !ghOn && isGh && h('p', {}, h('a', { href: '#/integrations/codigo' }, 'Configurar GitHub e GitLab')),
        sw('require_approval', 'Aprovação de um administrador', 'A publicação espera até alguém aprovar.'),
        sw('backup_before_deploy', 'Backup antes de publicar', 'Bancos vinculados e volumes.'),
        !compose && own('Comando de release', 'release_command', 'mt4', 'Roda antes de publicar, por exemplo a migração do banco.'),
        !compose && !fixed.has('release_command') && std.step('release', () => f.release_command.value.trim(), draw),
      ),
      section(
        'Publicação',
        'Sobe um candidato, testa, troca uma réplica por vez e confere. Se falhar, volta sozinho.',
        h(
          'div',
          { class: 'form' },
          own('Porta do container', 'container_port'),
          own('Verificação de saúde', 'health_path'),
          limit('memory', 'Memória', 'Por exemplo 512m.'),
          limit('cpus', 'CPUs', 'Por exemplo 1 ou 0.5.'),
        ),
      ),
      codeSection,
      can('dev') &&
        h(
          'div',
          { class: 'savebar' },
          h('span', { class: 'hint grow' }, 'Vale a partir da próxima publicação.'),
          btn('Salvar e testar sem publicar', () => start('check', 'Validação iniciada'), 'ghost'),
          btn('Salvar e publicar', async () => (await save()) && publish(await api('GET', '/api/apps/' + a.id))),
          btn('Salvar pipeline', save, 'pri'),
        ),
    ),
  );
  draw();
  editor.check();
  return { node };
}

export { tabFlow };
