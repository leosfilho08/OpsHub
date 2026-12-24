/* Aba Configurar pipeline (formulário e código). */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { go, render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { badge, copy, field, modal, toast } from '../../core/ui.js';
import { flow } from './pipelines.js';

async function tabFlow(a) {
  const gh = await api('GET', '/api/github').catch(() => null),
    ghApp = gh && gh.apps.find(x => x.app_id === a.id),
    ghOn = !!(ghApp && ghApp.has_token),
    isGh = !!(ghApp && ghApp.is_git);
  const dis = !can('dev'),
    f = {};
  const txt = (k, ph, mono) => (f[k] = h('input', { value: a[k] ?? '', placeholder: ph || '', disabled: dis, class: mono ? 'mono' : '' }));
  const chk = k => (f[k] = h('input', { type: 'checkbox', checked: !!a[k], disabled: dis, onchange: () => draw() }));
  const sw = (k, label, hint) =>
    h(
      'label',
      { class: 'switch' },
      f[k] || chk(k),
      h('span', { class: 'sw' }),
      h('span', {}, h('b', {}, label), hint && h('span', { class: 'hint', style: 'display:block' }, hint)),
    );
  const custom = (a.custom_stages || []).map(x => ({ ...x }));
  const crow = h('div', {});
  const drawCustom = () => {
    crow.replaceChildren(
      ...custom.map((c, i) =>
        h(
          'div',
          { class: 'card', style: 'margin-top:10px;padding:12px' },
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
              'Comando (roda dentro do código)',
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
            { class: 'row', style: 'margin-top:8px' },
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
                'button',
                {
                  class: 'btn sm dan right',
                  onclick: () => {
                    custom.splice(i, 1);
                    drawCustom();
                    draw();
                  },
                },
                'Remover etapa',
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
  const group = (title, sub, ...kids) =>
    h(
      'div',
      { class: 'card' },
      h('h3', { style: 'font-size:16px' }, title),
      sub && h('p', { class: 'muted', style: 'margin-top:-4px' }, sub),
      ...kids,
    );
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
    if (await act(() => api('PATCH', '/api/apps/' + a.id, b), 'Pipeline salva — vale a partir do próximo deploy')) render();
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
        h('div', { class: 'row', style: 'margin-top:10px' }, h('button', { class: 'btn sm', onclick: () => copy(text) }, 'Copiar')),
      ),
    );
  const pc = await api('GET', `/api/apps/${a.id}/pipeline-code`).catch(() => ({ code: '', repo_overrides: false }));
  const ed = h(
    'textarea',
    {
      class: 'mono',
      rows: 16,
      spellcheck: 'false',
      disabled: dis,
      style: 'font-size:12.5px;line-height:1.5;white-space:pre;tab-size:2',
      placeholder: '# Escreva o código da pipeline (TOML) ou clique em "Gerar a partir do formulário".',
    },
    pc.code,
  );
  const res = h('div', { class: 'hint', style: 'margin-top:8px' });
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
              r.stages.join(' → '),
              r.applies.length ? h('div', { class: 'muted' }, 'sobrescreve: ' + r.applies.join(', ')) : '',
            )
          : h(
              'div',
              {},
              badge('failed', '✘ ' + r.errors.length + ' erro(s)'),
              r.errors.map(e => h('div', { class: 'mono', style: 'color:var(--red)' }, e)),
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
  const codeCard = h(
    'div',
    { class: 'card', style: 'margin-top:16px' },
    h(
      'div',
      { class: 'row' },
      h(
        'div',
        {},
        h('h2', { style: 'margin:0' }, 'Código da pipeline e dos testes (terabits.toml)'),
        h(
          'div',
          { class: 'muted' },
          'Edite como código: porta, testes, etapas extras, segurança e liberação. Validado enquanto você digita.',
        ),
      ),
      !dis &&
        h(
          'div',
          { class: 'row right' },
          h(
            'button',
            {
              class: 'btn sm',
              onclick: () => {
                ed.value = toml();
                lint();
              },
            },
            'Gerar a partir do formulário',
          ),
          h(
            'button',
            {
              class: 'btn sm',
              onclick: async () => {
                if (!(await lint())) return toast('Corrija os erros antes de aplicar', true);
                toast('Código válido: salve para guardar');
              },
            },
            'Validar',
          ),
        ),
    ),
    pc.repo_overrides &&
      h(
        'div',
        { class: 'warnbox', style: 'margin:10px 0' },
        'O repositório já tem um terabits.toml — ele tem prioridade sobre este código a cada deploy.',
      ),
    h('div', { style: 'margin-top:10px' }, ed),
    res,
    !dis &&
      h(
        'div',
        { class: 'row', style: 'margin-top:10px' },
        h(
          'button',
          {
            class: 'btn pri',
            onclick: async () => {
              if (ed.value.trim() && !(await lint())) return toast('Corrija os erros antes de salvar', true);
              if (
                await act(() => api('PUT', `/api/apps/${a.id}/pipeline-code`, { code: ed.value }), 'Código salvo — vale no próximo deploy')
              )
                render();
            },
          },
          'Salvar código',
        ),
        h(
          'span',
          { class: 'muted' },
          'Usado quando o repositório não tem terabits.toml. Para versionar no Git, copie o texto para a raiz do repositório.',
        ),
      ),
  );
  const node = h(
    'div',
    {},
    h(
      'div',
      { class: 'card', style: 'margin-bottom:16px' },
      h(
        'div',
        { class: 'row' },
        h(
          'div',
          {},
          h('h2', { style: 'margin:0' }, 'Desenho da pipeline'),
          h('div', { class: 'muted' }, 'Muda na hora conforme você liga ou desliga as opções abaixo.'),
        ),
        h(
          'div',
          { class: 'row right' },
          h(
            'button',
            { class: 'btn sm', onclick: () => show('terabits.toml (coloque na raiz do repositório)', toml()) },
            'Gerar terabits.toml',
          ),
          h('button', { class: 'btn sm', onclick: () => show('.github/workflows/ci.yml', workflow()) }, 'Gerar workflow do GitHub'),
        ),
      ),
      preview,
    ),
    h(
      'div',
      { class: 'grid g2' },
      group(
        '1 · Fonte',
        'De onde vem o código e quando o pipeline começa.',
        h('div', { class: 'form' }, field('Branch', f.branch), field('Pasta do código', f.context_dir)),
        sw(
          'auto_deploy',
          'Deploy automático a cada commit',
          'Consulta o repositório a cada minuto ou na hora, se o webhook estiver ligado.',
        ),
        h(
          'div',
          { class: 'kv', style: 'margin-top:10px' },
          h('div', {}, 'Webhook'),
          h('div', { class: 'mono' }, `${location.origin}/api/webhooks/${a.git_provider === 'gitlab' ? 'gitlab' : 'github'}/${a.id}`),
          h('div', {}, 'Segredo'),
          h('div', { class: 'mono' }, a.webhook_secret || '(visível para dev/admin)'),
        ),
      ),
      group(
        '2 · Qualidade',
        'Testes e etapas extras antes do build.',
        h('div', { class: 'form' }, field('Imagem de testes', f.test_image), field('Comando de testes', f.test_command)),
        h('h3', { style: 'margin-top:14px' }, 'Etapas personalizadas (até 5)'),
        crow,
        !dis &&
          h(
            'button',
            {
              class: 'btn sm',
              style: 'margin-top:10px',
              onclick: () => {
                if (custom.length >= 5) return toast('No máximo 5 etapas', true);
                custom.push({ name: 'lint', image: 'node:22-alpine', command: 'npm run lint', allow_failure: false });
                drawCustom();
                draw();
              },
            },
            '+ Etapa',
          ),
      ),
      group(
        '3 · Build e segurança',
        'Imagem Docker e verificações antes de publicar.',
        h('div', { class: 'form' }, field('Dockerfile', f.dockerfile)),
        sw(
          'trivy',
          'Procurar vulnerabilidades na imagem (Trivy)',
          'Mostra as críticas que já têm correção. Segredos no código sempre bloqueiam.',
        ),
        sw('trivy_block', 'CVE crítica bloqueia o deploy', 'Desligado, o pipeline avisa e segue.'),
      ),
      group(
        '4 · Liberação',
        'Portões antes de tocar na produção.',
        sw(
          'require_ci',
          'Exigir CI verde do GitHub/GitLab',
          !isGh
            ? 'Disponível para repositórios do GitHub e do GitLab.'
            : !ghOn
              ? 'Configure o token na página GitHub e GitLab.'
              : 'Espera os checks do commit; falhou, produção não é alterada.',
        ),
        h('div', { style: 'margin-top:10px' }),
        sw('require_approval', 'Aprovação de um administrador', 'O pipeline pausa e só segue após aprovar.'),
        h('div', { style: 'margin-top:10px' }),
        sw('backup_before_deploy', 'Backup antes do deploy', 'Bancos vinculados e volumes.'),
        h('div', { class: 'form', style: 'margin-top:6px' }, field('Comando de release (migração do banco)', f.release_command)),
        !ghOn && h('a', { href: '#/github', class: 'btn sm', style: 'margin-top:8px' }, 'Configurar GitHub'),
      ),
      group(
        '5 · Publicação',
        'Como a nova versão entra no ar.',
        h(
          'div',
          { class: 'form' },
          field('Porta do container', f.container_port),
          field('Health check', f.health_path),
          field('Memória', f.memory),
          field('CPUs', f.cpus),
        ),
        h(
          'p',
          { class: 'muted' },
          'Entrada em produção: container candidato → health check → troca (uma réplica por vez) → smoke test. Se falhar, volta sozinho para a versão anterior. Réplicas e domínio: aba Configuração.',
        ),
      ),
      group(
        'Resultado',
        'O que o próximo pipeline vai executar e em que ordem.',
        h(
          'div',
          { class: 'trail' },
          ['commit', ...(f.require_ci.checked ? ['CI'] : []), 'pipeline', 'produção'].map((t, i, arr) => [
            h('span', { class: 'step' }, t),
            i < arr.length - 1 && h('span', { class: 'arrow' }, '→'),
          ]),
        ),
        h(
          'p',
          { class: 'muted' },
          'Se o repositório tiver um terabits.toml, ele tem prioridade sobre esta tela a cada deploy. Use "Gerar terabits.toml" para guardar estas escolhas no Git.',
        ),
      ),
    ),
    codeCard,
    can('dev') &&
      h(
        'div',
        { class: 'row', style: 'margin-top:16px' },
        h('button', { class: 'btn pri', onclick: save }, 'Salvar pipeline'),
        h(
          'button',
          {
            class: 'btn',
            title: 'Roda código, testes, etapas extras, build e segurança sem publicar',
            onclick: async () => {
              await save();
              const r = await act(() => api('POST', `/api/apps/${a.id}/check`), 'Validação iniciada');
              if (r) go(`#/apps/${a.id}/pipelines/${r.deployment}`);
            },
          },
          'Testar agora (sem deploy)',
        ),
        h(
          'button',
          {
            class: 'btn',
            onclick: async () => {
              await save();
              const r = await act(() => api('POST', `/api/apps/${a.id}/deploy`), 'Pipeline iniciado');
              if (r) go(`#/apps/${a.id}/pipelines/${r.deployment}`);
            },
          },
          'Salvar e executar',
        ),
      ),
  );
  drawCustom();
  draw();
  if (pc.code) lint();
  return { node };
}

export { tabFlow };
