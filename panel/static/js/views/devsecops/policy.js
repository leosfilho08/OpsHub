/* DevSecOps: aba Política e o formulário usado também por aplicação. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { ask, badge, field, modal, toast } from '../../core/ui.js';
import { SEVS } from './common.js';

const MODE = { off: 'desligado', warn: 'só avisa', block: 'bloqueia' };

const MODE_KEYS = [
  ['secrets', 'Segredos no código', 'Chaves, tokens e senhas versionados no repositório'],
  ['history', 'Segredos no histórico do Git', 'O que já foi commitado e depois apagado continua vazado'],
  ['sast', 'SAST (código inseguro)', 'eval, shell=True, SQL montado com texto, TLS sem validação…'],
  ['sca', 'SCA (dependências vulneráveis)', 'Lockfiles consultados na base OSV (precisa de internet)'],
  ['dockerfile', 'Boas práticas do Dockerfile', 'curl | sh, ADD de URL, segredo em ENV…'],
  ['tags', 'Imagem base com tag mutável', 'latest, main, sem tag…'],
  ['pin_digest', 'Imagem base sem digest', 'Fixar @sha256 deixa o build reproduzível'],
  ['attest', 'Integridade build → deploy', 'Compara a imagem a publicar com a atestada no build'],
  [
    'verify_signatures',
    'Assinatura das imagens base (cosign)',
    'Precisa do cosign e da chave pública data/cosign.pub. Em “bloqueia”, sem eles nada é publicado',
  ],
];

export function policyForm(view, opts) {
  const pol = opts.app ? view.app || { preset: 'inherit', overrides: {}, runtime: {}, registry_allow: [] } : view.global;
  const eff = view.effective;
  const preset = h(
    'select',
    {},
    (opts.app ? [['inherit', 'Herdar a política global']] : [])
      .concat([
        ['basic', 'Básico — só segredos no código'],
        ['standard', 'Padrão — recomendado'],
        ['strict', 'Estrito — bloqueia quase tudo'],
      ])
      .map(([v, l]) => h('option', { value: v, selected: v === pol.preset }, l)),
  );
  const sel = {},
    rows = MODE_KEYS.map(([k, l, d]) => {
      const s = h(
        'select',
        { style: 'min-width:230px' },
        h(
          'option',
          { value: '' },
          'segue o preset (' + MODE[view.presets[preset.value && preset.value !== 'inherit' ? preset.value : view.global.preset][k]] + ')',
        ),
        ['off', 'warn', 'block'].map(m => h('option', { value: m, selected: pol.overrides[k] === m }, MODE[m])),
      );
      sel[k] = s;
      return h(
        'tr',
        {},
        h('td', {}, h('b', {}, l), h('div', { class: 'muted', style: 'font-size:12px' }, d)),
        h('td', {}, s),
        h('td', { class: 'muted' }, 'em vigor: ' + MODE[eff[k]]),
      );
    });
  const thr = {};
  [
    ['sca_threshold', 'SCA bloqueia a partir de'],
    ['sast_threshold', 'SAST bloqueia a partir de'],
  ].forEach(([k]) => {
    thr[k] = h(
      'select',
      {},
      h('option', { value: '' }, 'segue o preset (' + (SEVS.find(x => x[0] === eff[k]) || [0, eff[k]])[1] + ')'),
      SEVS.map(([v, t]) => h('option', { value: v, selected: pol.overrides[k] === v }, t)),
    );
  });
  const chk = (k, l, d) => {
    const c = h('input', { type: 'checkbox', checked: k in pol.overrides ? pol.overrides[k] : eff[k] });
    return [c, h('label', { class: 'opt' }, c, h('span', {}, h('b', {}, l), ' ', h('span', { class: 'muted' }, d)))];
  };
  const [cSbom, lSbom] = chk('sbom', 'Gerar SBOM (CycloneDX) e atestado a cada build', 'lista de componentes assinada, para auditoria');
  const [cOnline, lOnline] = chk(
    'sca_online',
    'Consultar a base OSV (api.osv.dev)',
    'desligue em rede sem internet: só higiene de dependências',
  );
  const [cIgn, lIgn] = chk(
    'inline_ignore',
    'Aceitar # nosec / nosemgrep no código',
    'o estrito recusa comentários que silenciam o scanner',
  );
  const rr = h(
    'select',
    {},
    [
      ['alert', 'só alerta'],
      ['quarantine', 'quarentena (para o container com desvio crítico)'],
    ].map(([v, l]) => h('option', { value: v, selected: (pol.overrides.runtime_response || eff.runtime_response) === v }, l)),
  );
  const age = h('input', {
    type: 'number',
    min: 0,
    max: 3650,
    value: pol.overrides.secret_max_age_days ?? eff.secret_max_age_days,
    style: 'width:110px',
  });
  const wmax = h('input', {
    type: 'number',
    min: 1,
    max: 365,
    value: pol.overrides.waiver_max_days ?? eff.waiver_max_days,
    style: 'width:110px',
  });
  const reg = h(
    'textarea',
    { rows: 3, placeholder: 'docker.io/library/*\nghcr.io/minha-org/*', style: 'width:100%' },
    (pol.registry_allow || []).join('\n'),
  );
  const rt = pol.runtime || {};
  const ro = h('input', { type: 'checkbox', checked: !!rt.read_only }),
    ni = h('input', { type: 'checkbox', checked: !!rt.network_isolation });
  const tm = h('input', { value: (rt.tmpfs || []).join(','), placeholder: '/var/cache,/run' }),
    usr = h('input', { value: rt.user || '', placeholder: '10001:10001' }),
    sc = h('input', { value: rt.seccomp || '', placeholder: 'perfil cadastrado (aba Perfis seccomp)' }),
    aa = h('input', { value: rt.apparmor || '', placeholder: 'docker-default' }),
    pl = h('input', { type: 'number', value: rt.pids_limit || 512, style: 'width:110px' });
  const reason = h('input', { placeholder: 'motivo (obrigatório ao afrouxar a política global)' });
  const body = h(
    'div',
    {},
    field('Preset', preset),
    h(
      'p',
      { class: 'hint' },
      'O terabits.toml do repositório ([security] policy, [runtime]) só pode ENDURECER esta política, nunca afrouxar.',
    ),
    h(
      'table',
      {},
      h(
        'thead',
        {},
        h(
          'tr',
          {},
          ['Verificação', 'Modo', ''].map(x => h('th', {}, x)),
        ),
      ),
      h('tbody', {}, rows),
    ),
    h(
      'div',
      { class: 'grid g2', style: 'margin-top:10px' },
      field('SCA bloqueia', thr.sca_threshold),
      field('SAST bloqueia', thr.sast_threshold),
    ),
    lSbom,
    lOnline,
    lIgn,
    h(
      'div',
      { class: 'grid g3' },
      field('Troca de segredos a cada (dias, 0 = não cobrar)', age),
      field('Validade máxima de exceções (dias)', wmax),
      field('Resposta em runtime', rr),
    ),
    field('Registries permitidos (um por linha; vazio = qualquer)', reg),
    h('h3', {}, 'Endurecimento do container (runtime)'),
    h('label', { class: 'opt' }, ro, 'Sistema de arquivos raiz somente leitura (o app precisa gravar só em /tmp e nas pastas abaixo)'),
    h('label', { class: 'opt' }, ni, 'Rede própria da aplicação (só enxerga os bancos vinculados a ela)'),
    h(
      'div',
      { class: 'grid g2' },
      field('Pastas graváveis em memória (tmpfs)', tm),
      field('Usuário não-root', usr),
      field('Perfil seccomp', sc),
      field('Perfil AppArmor (já carregado no host)', aa),
      field('Limite de processos', pl),
    ),
    !opts.app && field('Motivo da alteração', reason),
  );
  const collect = () => {
    const ov = {};
    Object.entries(sel).forEach(([k, s]) => {
      if (s.value) ov[k] = s.value;
    });
    Object.entries(thr).forEach(([k, s]) => {
      if (s.value) ov[k] = s.value;
    });
    const base = view.presets[preset.value === 'inherit' ? view.global.preset : preset.value];
    [
      ['sbom', cSbom],
      ['sca_online', cOnline],
      ['inline_ignore', cIgn],
    ].forEach(([k, c]) => {
      if (c.checked !== base[k]) ov[k] = c.checked;
    });
    if (rr.value !== base.runtime_response) ov.runtime_response = rr.value;
    if (+age.value !== base.secret_max_age_days) ov.secret_max_age_days = +age.value;
    if (+wmax.value !== base.waiver_max_days) ov.waiver_max_days = +wmax.value;
    return {
      preset: preset.value,
      overrides: ov,
      registry_allow: reg.value
        .split('\n')
        .map(x => x.trim())
        .filter(Boolean),
      reason: reason.value,
      runtime: {
        read_only: ro.checked,
        network_isolation: ni.checked,
        tmpfs: tm.value,
        user: usr.value,
        seccomp: sc.value,
        apparmor: aa.value,
        pids_limit: +pl.value || 512,
      },
    };
  };
  return { body, collect };
}

export async function tabPolicy() {
  const [ov, view] = await Promise.all([api('GET', '/api/secops/overview'), api('GET', '/api/secops/policy')]);
  const eff = view.effective;
  const edit = () => {
    const f = policyForm(view, {});
    modal(
      'Política de segurança global',
      f.body,
      async () => {
        const r = await act(() => api('PUT', '/api/secops/policy', f.collect()), 'Política salva');
        if (!r) return false;
        render();
      },
      'Salvar',
    );
  };
  const tool = k => h('span', { class: 'chip' }, (ov.tools[k] ? '✔ ' : '✘ ') + k);
  const rot = async () => {
    if (
      !(await ask(
        'Gerar uma NOVA chave mestra e recifrar todos os segredos? A chave antiga fica em backup (0600) na pasta de dados. Faça um backup do painel antes.',
      ))
    )
      return;
    const r = await act(() => api('POST', '/api/secops/rotate-master-key', {}), 'Chave rotacionada');
    if (r) toast(`${r.reencrypted} segredo(s) recifrado(s)`);
  };
  return h(
    'div',
    {},
    h(
      'div',
      { class: 'grid g3' },
      h(
        'div',
        { class: 'card' },
        h('div', { class: 'muted' }, 'Preset global'),
        h('h2', {}, view.global.preset),
        can('admin') && h('button', { class: 'btn pri sm', onclick: edit }, 'Editar política'),
      ),
      h(
        'div',
        { class: 'card' },
        h('div', { class: 'muted' }, 'Exceções ativas'),
        h('h2', {}, ov.waivers.active),
        h('div', { class: 'muted' }, ov.waivers.expiring + ' vencem em até 7 dias'),
      ),
      h(
        'div',
        { class: 'card' },
        h('div', { class: 'muted' }, 'Atestados / SBOMs'),
        h('h2', {}, ov.artifacts),
        h('div', { class: 'muted' }, ov.signing ? 'assinatura ativa (HMAC interno)' : '⚠ sem cofre: sem assinatura'),
      ),
    ),
    h(
      'div',
      { class: 'card', style: 'margin-top:12px' },
      h('h3', {}, 'Em vigor agora'),
      h(
        'table',
        {},
        h(
          'tbody',
          {},
          MODE_KEYS.map(([k, l]) =>
            h(
              'tr',
              {},
              h('td', {}, l),
              h('td', {}, badge(eff[k] === 'block' ? 'failed' : eff[k] === 'warn' ? 'warning' : 'skipped', MODE[eff[k]])),
            ),
          ),
          h('tr', {}, h('td', {}, 'SBOM + atestado'), h('td', {}, eff.sbom ? 'sim' : 'não')),
          h('tr', {}, h('td', {}, 'Rootfs somente leitura'), h('td', {}, eff.runtime.read_only ? 'sim' : 'não')),
          h('tr', {}, h('td', {}, 'Rede por aplicação'), h('td', {}, eff.runtime.network_isolation ? 'sim' : 'não')),
          h('tr', {}, h('td', {}, 'Resposta em runtime'), h('td', {}, eff.runtime_response)),
        ),
      ),
    ),
    h(
      'div',
      { class: 'card', style: 'margin-top:12px' },
      h('h3', {}, 'Ferramentas externas no servidor'),
      h('p', { class: 'muted' }, 'Opcionais: se instaladas, somam à análise embutida (que funciona sozinha).'),
      h('div', { class: 'row', style: 'gap:6px;flex-wrap:wrap' }, Object.keys(ov.tools).map(tool)),
    ),
    can('admin') &&
      h(
        'div',
        { class: 'card', style: 'margin-top:12px' },
        h('h3', {}, 'Chave mestra dos segredos'),
        h(
          'p',
          { class: 'muted' },
          'Rotaciona a chave que cifra senhas, tokens e variáveis secretas. A antiga fica em data/master.key.<data>.bak (0600): guarde fora do servidor e apague quando não precisar mais.',
        ),
        h('button', { class: 'btn', onclick: rot }, 'Rotacionar chave mestra'),
      ),
    h(
      'p',
      { class: 'hint' },
      'Limites honestos: o SAST embutido é por padrões (não substitui Semgrep/CodeQL); o SCA precisa de internet para consultar a OSV; o atestado é assinatura interna do painel (não é Sigstore).',
    ),
  );
}
