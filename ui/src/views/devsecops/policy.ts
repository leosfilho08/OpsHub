/* DevSecOps: aba Política e o formulário usado também por aplicação. */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { count } from '../../core/format';
import { render } from '../../core/router';
import { can } from '../../core/state';
import { ask, badge, btn, chk, field, kpis, mark, modal, section, sel as pick, toast } from '../../core/ui';
import { SEVS } from './common';

const PRESETS = [
  ['basic', 'Básica: só segredos no código'],
  ['standard', 'Padrão: recomendada'],
  ['strict', 'Estrita: bloqueia quase tudo'],
];
const RESPONSE = { alert: 'só avisa', quarantine: 'quarentena (para o container com desvio crítico)' };
const THRESHOLDS = [
  ['sca_threshold', 'Dependências: bloqueia a partir de'],
  ['sast_threshold', 'Código: bloqueia a partir de'],
];
const FLAGS = [
  ['sbom', 'Gerar a lista de componentes (SBOM) e o atestado a cada build', 'Lista assinada, para auditoria.'],
  ['sca_online', 'Consultar a base OSV (api.osv.dev)', 'Desligue em rede sem internet: fica só a higiene de dependências.'],
  ['inline_ignore', 'Aceitar # nosec e nosemgrep no código', 'A política estrita recusa comentários que silenciam a análise.'],
];
const NUMBERS: [string, string, number, number, string?][] = [
  ['secret_max_age_days', 'Cobrar troca de segredos a cada (dias)', 0, 3650, '0 = não cobrar'],
  ['waiver_max_days', 'Validade máxima de exceções (dias)', 1, 365],
];

const MODE = { off: 'desligado', warn: 'só avisa', block: 'bloqueia' };

const MODE_KEYS = [
  ['secrets', 'Segredos no código', 'Chaves, tokens e senhas versionados no repositório'],
  ['history', 'Segredos no histórico do Git', 'O que já foi commitado e depois apagado continua vazado'],
  ['sast', 'SAST (código inseguro)', 'eval, shell=True, SQL montado com texto, TLS sem validação'],
  ['sca', 'SCA (dependências vulneráveis)', 'Lockfiles consultados na base OSV (precisa de internet)'],
  ['dockerfile', 'Boas práticas do Dockerfile', 'curl | sh, ADD de URL, segredo em ENV'],
  ['tags', 'Imagem base com tag mutável', 'latest, main ou sem tag'],
  ['pin_digest', 'Imagem base sem digest', 'Fixar @sha256 deixa o build reproduzível'],
  ['attest', 'Integridade do build à publicação', 'Compara a imagem a publicar com a atestada no build'],
  [
    'verify_signatures',
    'Assinatura das imagens base (cosign)',
    'Precisa do cosign e da chave pública data/cosign.pub. Em “bloqueia”, sem eles nada é publicado',
  ],
];

const sevName = v => (SEVS.find(x => x[0] === v) || [0, v])[1];
const plain = v => (v ? 'sim' : 'não');

/** Formulário da política global ou, com `app`, da política de uma aplicação. Devolve { body, collect }. */
export function policyForm(view, { app = false } = {}) {
  const pol = app ? view.app || { preset: 'inherit', overrides: {}, runtime: {}, registry_allow: [] } : view.global;
  const own = pol.overrides,
    rt = pol.runtime || {};
  const preset = pick([...(app ? [['inherit', 'Igual à política global']] : []), ...PRESETS], pol.preset);
  const base = () => view.presets[preset.value === 'inherit' ? view.global.preset : preset.value];
  const touched = new Set(Object.keys(own)); // o resto acompanha a política escolhida

  // listas em que a primeira opção é "o que a política escolhida diz"
  const choices: Record<string, any> = {};
  const follow = (k, options, name) => {
    const s = pick([['', ''], ...options], own[k] || '');
    choices[k] = { input: s, name };
    return s;
  };
  const modes = MODE_KEYS.map(([k, label, text]) =>
    h(
      'div',
      { class: 'row nw check choice' },
      h('div', { class: 'grow' }, h('b', {}, label), h('div', { class: 'hint' }, text)),
      follow(
        k,
        ['off', 'warn', 'block'].map(m => [m, MODE[m]]),
        v => MODE[v],
      ),
    ),
  );
  const limits = THRESHOLDS.map(([k, label]) => field(label, follow(k, SEVS, sevName)));

  const flags: Record<string, any> = {},
    others: Record<string, any> = {};
  const flagRows = FLAGS.map(([k, label, hint]) => {
    const [row, input] = chk([label, h('span', { class: 'hint block' }, hint)], k in own ? own[k] : base()[k]);
    input.onchange = () => touched.add(k);
    flags[k] = input;
    return row;
  });
  const numberRows = NUMBERS.map(([k, label, min, max, hint]) => {
    others[k] = h('input', { type: 'number', min, max, value: own[k] ?? base()[k], oninput: () => touched.add(k) });
    return field(label, others[k], '', hint);
  });
  others.runtime_response = pick(Object.entries(RESPONSE), own.runtime_response || base().runtime_response);
  others.runtime_response.onchange = () => touched.add('runtime_response');

  const sync = () => {
    const b = base();
    for (const [k, { input, name }] of Object.entries(choices)) input.options[0].textContent = `igual à política (${name(b[k])})`;
    for (const [k, input] of Object.entries(flags)) if (!touched.has(k)) input.checked = b[k];
    for (const [k, input] of Object.entries(others)) if (!touched.has(k)) input.value = b[k];
  };
  preset.onchange = sync;
  sync();

  const registries = h(
    'textarea',
    { rows: 3, class: 'mono', placeholder: 'docker.io/library/*\nghcr.io/minha-org/*' },
    (pol.registry_allow || []).join('\n'),
  );
  const [readOnlyRow, readOnly] = chk(
    [
      'Disco do container só para leitura',
      h('span', { class: 'hint block' }, 'A aplicação passa a gravar só em /tmp e nas pastas abaixo.'),
    ],
    rt.read_only,
  );
  const [networkRow, network] = chk(
    ['Rede própria da aplicação', h('span', { class: 'hint block' }, 'Ela só enxerga os bancos vinculados a ela.')],
    rt.network_isolation,
  );
  const text = (value, placeholder) => h('input', { value: value || '', placeholder, class: 'mono' });
  const tmpfs = text((rt.tmpfs || []).join(','), '/var/cache,/run'),
    user = text(rt.user, '10001:10001'),
    seccomp = text(rt.seccomp, 'nome de um perfil cadastrado'),
    apparmor = text(rt.apparmor, 'docker-default'),
    pids = h('input', { type: 'number', value: rt.pids_limit || 512 }),
    reason = h('input', { placeholder: 'obrigatório ao afrouxar a política' });

  const body = h(
    'div',
    {},
    field('Política', preset, '', 'O opsteira.toml do repositório pode deixar esta política mais rígida, nunca mais frouxa.'),
    h('h3', { class: 'mt5' }, 'Verificações'),
    modes,
    h('div', { class: 'form mt4' }, limits),
    h('div', { class: 'mt4' }, flagRows),
    h('div', { class: 'form mt4' }, numberRows, field('Quando um container desvia do implantado', others.runtime_response)),
    field('Registries permitidos', registries, 'mt4', 'Um por linha. Vazio aceita qualquer um.'),
    h('h3', { class: 'mt5' }, 'Proteção do container'),
    readOnlyRow,
    networkRow,
    h(
      'div',
      { class: 'form mt4' },
      field('Pastas graváveis em memória (tmpfs)', tmpfs),
      field('Usuário sem privilégio', user),
      field('Perfil seccomp', seccomp),
      field('Perfil AppArmor', apparmor, '', 'Precisa já estar carregado no servidor.'),
      field('Limite de processos', pids),
    ),
    !app && field('Motivo da alteração', reason, 'mt4'),
  );

  const collect = () => {
    const b = base(),
      overrides = {};
    for (const [k, { input }] of Object.entries(choices)) if (input.value) overrides[k] = input.value;
    for (const [k, input] of Object.entries(flags)) if (input.checked !== b[k]) overrides[k] = input.checked;
    for (const [k, input] of Object.entries(others)) {
      const v = input.type === 'number' ? +input.value : input.value;
      if (v !== b[k]) overrides[k] = v;
    }
    return {
      preset: preset.value,
      overrides,
      registry_allow: registries.value
        .split('\n')
        .map(x => x.trim())
        .filter(Boolean),
      reason: reason.value,
      runtime: {
        read_only: readOnly.checked,
        network_isolation: network.checked,
        tmpfs: tmpfs.value,
        user: user.value,
        seccomp: seccomp.value,
        apparmor: apparmor.value,
        pids_limit: +pids.value || 512,
      },
    };
  };
  return { body, collect };
}

function edit(view) {
  const f = policyForm(view);
  modal(
    'Política de segurança global',
    f.body,
    async () => {
      if (!(await act(() => api('PUT', '/api/secops/policy', f.collect()), 'Política salva'))) return false;
      render();
    },
    'Salvar',
    'wide',
  );
}

async function rotate() {
  const question =
    'Rotacionar a chave mestra? Todos os segredos são cifrados de novo com uma chave nova. A antiga fica em backup na pasta de dados. Faça um backup do painel antes.';
  if (!(await ask(question))) return;
  const r = await act(() => api('POST', '/api/secops/rotate-master-key', {}), 'Chave rotacionada');
  if (r) toast(count(r.reencrypted, 'segredo cifrado de novo', 'segredos cifrados de novo'));
}

const modeBadge = m => badge(m === 'block' ? 'success' : m === 'warn' ? 'warning' : 'skipped', MODE[m]);
const presetName = k => (PRESETS.find(p => p[0] === k) || [0, k])[1].split(':')[0];

export async function tabPolicy() {
  const [ov, view] = await Promise.all([api('GET', '/api/secops/overview'), api('GET', '/api/secops/policy')]);
  const eff = view.effective;
  const line = (label, value, hint?) =>
    h('div', { class: 'row nw check' }, h('div', { class: 'grow' }, label, hint && h('div', { class: 'hint' }, hint)), value);
  return h(
    'div',
    {},
    kpis('Resumo da política', [
      ['Política global', presetName(view.global.preset)],
      [
        'Exceções ativas',
        ov.waivers.active,
        count(ov.waivers.expiring, 'vence em até 7 dias', 'vencem em até 7 dias'),
        ov.waivers.expiring ? 'warn' : '',
        '#/devsecops/waivers',
      ],
      ['Atestados e SBOMs', ov.artifacts, ov.signing ? 'assinados pelo painel' : 'sem cofre: sem assinatura', '', '#/devsecops/apps'],
    ]),
    h(
      'div',
      { class: 'sections mt5' },
      section(
        'Em vigor agora',
        'Vale para todas as aplicações que não têm política própria.',
        MODE_KEYS.map(([k, label, text]) => line(label, modeBadge(eff[k]), text)),
        line('SBOM e atestado a cada build', plain(eff.sbom)),
        line('Disco do container só para leitura', plain(eff.runtime.read_only)),
        line('Rede própria por aplicação', plain(eff.runtime.network_isolation)),
        line('Quando um container desvia do implantado', RESPONSE[eff.runtime_response] || eff.runtime_response),
        can('admin') &&
          h(
            'div',
            { class: 'mt4' },
            btn('Editar política', () => edit(view), 'pri', { icon: 'edit' }),
          ),
      ),
      section(
        'Ferramentas no servidor',
        'Opcionais. Se instaladas, somam à análise embutida, que funciona sozinha.',
        h(
          'div',
          { class: 'row' },
          Object.entries(ov.tools).map(([k, on]) => h('span', { class: 'chip' }, mark(on ? 'ok' : 'muted', k, !on && ' (não instalado)'))),
        ),
        h(
          'p',
          { class: 'hint mt3' },
          'A análise embutida procura por padrões e não substitui Semgrep ou CodeQL. A consulta de dependências precisa de internet. O atestado é uma assinatura interna do painel, não é Sigstore.',
        ),
      ),
      can('admin') &&
        section(
          'Chave mestra dos segredos',
          'Cifra senhas, tokens e variáveis secretas.',
          h(
            'p',
            { class: 'muted mb3' },
            'Ao rotacionar, a chave antiga fica em data/master.key.<data>.bak. Guarde fora do servidor e apague quando não precisar mais.',
          ),
          btn('Rotacionar chave mestra', rotate, '', { icon: 'key' }),
        ),
    ),
  );
}
