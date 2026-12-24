/* DevSecOps: política, exceções, registries, perfis seccomp, SBOM e postura. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { ago } from '../core/format.js';
import { IC } from '../core/icons.js';
import { render } from '../core/router.js';
import { EXTRA, can } from '../core/state.js';
import { ask, badge, empty, field, head, modal, toast } from '../core/ui.js';

IC['#/devsecops'] = 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z M9 12l2 2 4-4';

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
  ['verify_signatures', 'Assinatura das imagens base (cosign)', 'Precisa do cosign e da chave pública data/cosign.pub'],
];

const SEVS = [
  ['critical', 'só críticas'],
  ['high', 'altas e críticas'],
  ['medium', 'médias ou piores'],
];

const sevBadge = s =>
  badge(
    { critical: 'failed', high: 'failed', medium: 'warning', low: 'info', info: 'skipped' }[s] || 'skipped',
    { critical: 'crítica', high: 'alta', medium: 'média', low: 'baixa', info: 'info' }[s] || s,
  );

const days = ts => Math.max(0, Math.ceil((ts - Date.now() / 1000) / 86400));

function policyForm(view, opts) {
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

async function tabPolicy() {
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

async function tabApps() {
  const apps = await api('GET', '/api/apps');
  const rows = await Promise.all(
    apps.map(async a => ({
      a,
      v: await api('GET', `/api/apps/${a.id}/security-policy`),
      art: await api('GET', `/api/apps/${a.id}/artifacts`),
    })),
  );
  const edit = async (a, v) => {
    const f = policyForm(v, { app: true });
    modal(
      'Segurança de ' + a.name,
      f.body,
      async () => {
        const r = await act(() => api('PUT', `/api/apps/${a.id}/security-policy`, f.collect()), 'Salvo');
        if (!r) return false;
        render();
      },
      'Salvar',
    );
  };
  const verify = async a => {
    const r = await act(() => api('POST', `/api/apps/${a.id}/artifacts/verify`, {}));
    if (r)
      modal(
        'Integridade de ' + a.name,
        h(
          'div',
          {},
          h(
            'p',
            {},
            badge(
              r.state === 'ok' ? 'success' : r.state === 'missing' ? 'warning' : 'failed',
              r.state === 'ok' ? 'confere' : r.state === 'missing' ? 'sem atestado' : 'VIOLADA',
            ),
          ),
          h('p', {}, r.detail),
          h('p', { class: 'mono muted' }, r.image),
        ),
        () => true,
        'Fechar',
      );
  };
  const sbom = async art => {
    const r = await act(() => api('GET', `/api/deployments/${art.deployment_id}/sbom`));
    if (r) {
      const blob = new Blob([JSON.stringify(r, null, 2)], { type: 'application/json' }),
        u = URL.createObjectURL(blob);
      const l = h('a', { href: u, download: `sbom-deploy-${art.deployment_id}.cdx.json` });
      document.body.append(l);
      l.click();
      l.remove();
      setTimeout(() => URL.revokeObjectURL(u), 3000);
    }
  };
  if (!rows.length) return empty('Nenhuma aplicação ainda.');
  return h(
    'div',
    { class: 'card' },
    h(
      'table',
      {},
      h(
        'thead',
        {},
        h(
          'tr',
          {},
          ['Aplicação', 'Política', 'Último atestado', ''].map(x => h('th', {}, x)),
        ),
      ),
      h(
        'tbody',
        {},
        rows.map(({ a, v, art }) => {
          const last = art[0];
          return h(
            'tr',
            {},
            h('td', {}, h('b', {}, a.name)),
            h(
              'td',
              {},
              badge('info', v.effective.preset),
              v.app ? h('span', { class: 'muted' }, ' própria') : h('span', { class: 'muted' }, ' herdada'),
              v.repo && v.repo.preset ? h('div', { class: 'muted', style: 'font-size:12px' }, 'repositório pede: ' + v.repo.preset) : null,
            ),
            h(
              'td',
              {},
              last
                ? h(
                    'div',
                    {},
                    h(
                      'div',
                      { class: 'mono', style: 'font-size:12px' },
                      `deploy #${last.deployment_id} · ${last.components} componente(s)`,
                    ),
                    h(
                      'div',
                      { class: 'muted', style: 'font-size:12px' },
                      (last.signed ? 'assinado' : 'sem assinatura') + ' · ' + ago(last.created_at),
                    ),
                  )
                : h('span', { class: 'muted' }, 'nenhum ainda'),
            ),
            h(
              'td',
              {},
              h(
                'div',
                { class: 'row', style: 'gap:4px;flex-wrap:wrap' },
                can('admin') && h('button', { class: 'btn sm', onclick: () => edit(a, v) }, 'Política'),
                can('dev') && last && h('button', { class: 'btn sm', onclick: () => verify(a) }, 'Verificar integridade'),
                last && h('button', { class: 'btn sm', onclick: () => sbom(last) }, 'Baixar SBOM'),
              ),
            ),
          );
        }),
      ),
    ),
  );
}

async function tabWaivers() {
  const list = await api('GET', '/api/secops/waivers?all=1'),
    apps = await api('GET', '/api/apps');
  const add = () => {
    const fp = h('input', { placeholder: 'sca:CVE-2024-1234:lodash@4.17.20  (aceita * )', class: 'mono' }),
      reason = h('textarea', { rows: 3, placeholder: 'Por que é aceitável? Qual o plano de correção?', style: 'width:100%' }),
      d = h('input', { type: 'number', value: 14, min: 1, style: 'width:100px' });
    const app = h(
      'select',
      {},
      h('option', { value: '' }, 'todas as aplicações'),
      apps.map(a => h('option', { value: a.id }, a.name)),
    );
    modal(
      'Nova exceção (waiver)',
      h(
        'div',
        {},
        h(
          'p',
          { class: 'muted' },
          'A exceção libera UM achado por tempo limitado e fica na auditoria. O "id" de cada achado aparece no log do estágio Análise do código.',
        ),
        field('Achado (categoria:regra:alvo)', fp),
        field('Vale para', app),
        field('Validade em dias (obrigatória)', d),
        field('Motivo', reason),
      ),
      async () => {
        const r = await act(
          () =>
            api('POST', '/api/secops/waivers', {
              fingerprint: fp.value,
              reason: reason.value,
              days: +d.value,
              app_id: app.value ? +app.value : null,
            }),
          'Exceção criada',
        );
        if (!r) return false;
        render();
      },
      'Criar',
    );
  };
  return h(
    'div',
    {},
    can('admin') &&
      h('div', { class: 'row', style: 'margin-bottom:12px' }, h('button', { class: 'btn pri', onclick: add }, '+ Nova exceção')),
    list.length
      ? h(
          'div',
          { class: 'card' },
          h(
            'table',
            {},
            h(
              'thead',
              {},
              h(
                'tr',
                {},
                ['Achado', 'Escopo', 'Motivo', 'Validade', 'Estado', ''].map(x => h('th', {}, x)),
              ),
            ),
            h(
              'tbody',
              {},
              list.map(w =>
                h(
                  'tr',
                  {},
                  h('td', { class: 'mono', style: 'font-size:12px;word-break:break-all' }, w.fingerprint),
                  h('td', {}, w.app_name || 'todas'),
                  h('td', {}, w.reason, h('div', { class: 'muted', style: 'font-size:12px' }, 'por ' + w.created_by)),
                  h('td', {}, w.state === 'ativa' ? `${days(w.expires_at)} dia(s)` : '—'),
                  h('td', {}, badge(w.state === 'ativa' ? 'success' : 'skipped', w.state)),
                  h(
                    'td',
                    {},
                    w.state === 'ativa' &&
                      can('admin') &&
                      h(
                        'button',
                        {
                          class: 'btn sm dan',
                          onclick: async () => {
                            if (
                              (await ask('Revogar a exceção? O bloqueio volta a valer no próximo pipeline.')) &&
                              (await act(() => api('DELETE', '/api/secops/waivers/' + w.id), 'Revogada'))
                            )
                              render();
                          },
                        },
                        'Revogar',
                      ),
                  ),
                ),
              ),
            ),
          ),
        )
      : empty('Nenhuma exceção. Quando um achado bloquear um deploy e o risco for aceito, crie uma aqui — com prazo.'),
  );
}

async function tabRegistries() {
  const list = await api('GET', '/api/secops/registries');
  const add = () => {
    const n = h('input', { placeholder: 'GitHub Container Registry' }),
      host = h('input', { placeholder: 'ghcr.io' }),
      u = h('input', { placeholder: 'usuario' }),
      p = h('input', { type: 'password', placeholder: 'token com permissão de leitura de pacotes', autocomplete: 'off' });
    modal(
      'Novo registry privado',
      h(
        'div',
        {},
        h(
          'p',
          { class: 'muted' },
          'A senha fica cifrada no banco e só é usada em uma pasta de configuração temporária (0700) durante o pipeline, enviada por entrada padrão — nunca na linha de comando nem no docker login global.',
        ),
        field('Nome', n),
        field('Host', host),
        field('Usuário', u),
        field('Token / senha', p),
      ),
      async () => {
        const r = await act(
          () => api('POST', '/api/secops/registries', { name: n.value, host: host.value, username: u.value, password: p.value }),
          'Registry cadastrado',
        );
        if (!r) return false;
        render();
      },
      'Cadastrar',
    );
  };
  const test = async (r, btn) => {
    btn.disabled = true;
    const x = await act(() => api('POST', `/api/secops/registries/${r.id}/test`, {}));
    if (x) toast(x.ok ? 'Login ok' : 'Falhou: ' + x.detail, !x.ok);
    render();
  };
  return h(
    'div',
    {},
    EXTRA.buildCacheCard && (await EXTRA.buildCacheCard()),
    can('admin') &&
      h('div', { class: 'row', style: 'margin-bottom:12px' }, h('button', { class: 'btn pri', onclick: add }, '+ Novo registry')),
    list.length
      ? h(
          'div',
          { class: 'card' },
          h(
            'table',
            {},
            h(
              'thead',
              {},
              h(
                'tr',
                {},
                ['Nome', 'Host', 'Usuário', 'Último teste', ''].map(x => h('th', {}, x)),
              ),
            ),
            h(
              'tbody',
              {},
              list.map(r =>
                h(
                  'tr',
                  {},
                  h('td', {}, h('b', {}, r.name)),
                  h('td', { class: 'mono' }, r.host),
                  h('td', {}, r.username),
                  h(
                    'td',
                    {},
                    r.last_error
                      ? h('span', { style: 'color:var(--red)' }, '⚠ ' + r.last_error)
                      : r.last_ok
                        ? 'ok ' + ago(r.last_ok)
                        : 'nunca testado',
                  ),
                  h(
                    'td',
                    {},
                    h(
                      'div',
                      { class: 'row', style: 'gap:4px' },
                      h('button', { class: 'btn sm', onclick: e => test(r, e.target) }, 'Testar'),
                      h(
                        'button',
                        {
                          class: 'btn sm dan',
                          onclick: async () => {
                            if (
                              (await ask('Remover o registry?')) &&
                              (await act(() => api('DELETE', '/api/secops/registries/' + r.id), 'Removido'))
                            )
                              render();
                          },
                        },
                        'Remover',
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
        )
      : empty(
          'Nenhum registry privado. Imagens públicas (GHCR público, Docker Hub) não precisam de cadastro; para o limite de downloads do Docker Hub, use Configurações → Docker Hub e imagens base.',
        ),
  );
}

async function tabSeccomp() {
  const list = await api('GET', '/api/secops/seccomp');
  const add = () => {
    const n = h('input', { placeholder: 'web-estrito' }),
      c = h('textarea', {
        rows: 12,
        style: 'width:100%;font-family:monospace',
        placeholder: '{"defaultAction":"SCMP_ACT_ERRNO","syscalls":[{"names":["read","write","exit"],"action":"SCMP_ACT_ALLOW"}]}',
      });
    modal(
      'Novo perfil seccomp',
      h(
        'div',
        {},
        h(
          'p',
          { class: 'muted' },
          'JSON no formato do Docker. Perfis que liberam tudo (equivalentes a unconfined) são recusados. Vale só para containers no servidor local.',
        ),
        field('Nome', n),
        field('Conteúdo', c),
      ),
      async () => {
        const r = await act(() => api('PUT', '/api/secops/seccomp/' + encodeURIComponent(n.value), { content: c.value }), 'Perfil salvo');
        if (!r) return false;
        render();
      },
      'Salvar',
    );
  };
  return h(
    'div',
    {},
    can('admin') &&
      h('div', { class: 'row', style: 'margin-bottom:12px' }, h('button', { class: 'btn pri', onclick: add }, '+ Novo perfil')),
    list.length
      ? h(
          'div',
          { class: 'card' },
          h(
            'table',
            {},
            h(
              'thead',
              {},
              h(
                'tr',
                {},
                ['Perfil', 'sha256', 'Criado por', ''].map(x => h('th', {}, x)),
              ),
            ),
            h(
              'tbody',
              {},
              list.map(p =>
                h(
                  'tr',
                  {},
                  h('td', { class: 'mono' }, p.name),
                  h('td', { class: 'mono muted' }, (p.sha256 || '').slice(0, 12)),
                  h('td', {}, p.created_by),
                  h(
                    'td',
                    {},
                    h(
                      'button',
                      {
                        class: 'btn sm dan',
                        onclick: async () => {
                          if (
                            (await ask('Remover o perfil?')) &&
                            (await act(() => api('DELETE', '/api/secops/seccomp/' + p.name), 'Removido'))
                          )
                            render();
                        },
                      },
                      'Remover',
                    ),
                  ),
                ),
              ),
            ),
          ),
        )
      : empty('Sem perfis. Sem um perfil próprio, vale o padrão do Docker (já restritivo).'),
  );
}

async function tabPosture() {
  const [host, rt] = await Promise.all([api('GET', '/api/secops/host'), api('GET', '/api/secops/runtime')]);
  return h(
    'div',
    {},
    h(
      'div',
      { class: 'card' },
      h('h3', {}, 'Postura do host (CIS-lite)'),
      h(
        'p',
        { class: 'muted' },
        'Conferências simples de leitura; nada é alterado. Resultados críticos/altos viram alertas em Verificações.',
      ),
      h(
        'table',
        {},
        h(
          'tbody',
          {},
          host.map(x =>
            h(
              'tr',
              {},
              h('td', {}, x.ok === null ? badge('skipped', '?') : x.ok ? badge('success', 'ok') : sevBadge(x.severity)),
              h(
                'td',
                {},
                h('b', {}, x.title),
                x.detail && h('div', { class: 'muted', style: 'font-size:12px' }, x.detail),
                !x.ok && x.hint && h('div', { class: 'hint' }, '→ ' + x.hint),
              ),
            ),
          ),
        ),
      ),
    ),
    h(
      'div',
      { class: 'card', style: 'margin-top:12px' },
      h('h3', {}, 'Auditoria de runtime'),
      h(
        'p',
        { class: 'muted' },
        'Compara o container que está rodando com o que o painel implantou (privilégios, capacidades, docker.sock, rede do host, imagem trocada).',
      ),
      rt.length
        ? h(
            'table',
            {},
            h(
              'tbody',
              {},
              rt.map(x =>
                h(
                  'tr',
                  {},
                  h('td', {}, sevBadge(x.severity)),
                  h(
                    'td',
                    {},
                    h('b', {}, x.title),
                    h('div', { class: 'muted', style: 'font-size:12px' }, x.detail),
                    h('div', { class: 'hint' }, '→ ' + x.hint),
                  ),
                ),
              ),
            ),
          )
        : h('div', { class: 'muted' }, '✔ nenhum desvio encontrado nos containers das aplicações.'),
    ),
  );
}

EXTRA.views.devsecops = async parts => {
  const tab = parts[1] || 'policy';
  const tabs = [
    ['policy', 'Política'],
    ['apps', 'Aplicações'],
    ['waivers', 'Exceções'],
    ['registries', 'Registries'],
    ['seccomp', 'Perfis seccomp'],
    ['posture', 'Postura e runtime'],
  ];
  const body = await (
    { policy: tabPolicy, apps: tabApps, waivers: tabWaivers, registries: tabRegistries, seccomp: tabSeccomp, posture: tabPosture }[tab] ||
    tabPolicy
  )();
  return {
    node: h(
      'div',
      {},
      head(
        'DevSecOps',
        'Segurança antes do build: segredos, SAST, SCA, imagens base, SBOM, integridade, exceções com validade e postura do servidor',
      ),
      h(
        'div',
        { class: 'tabs' },
        tabs.map(([k, l]) => h('a', { href: '#/devsecops' + (k === 'policy' ? '' : '/' + k), class: k === tab ? 'on' : '' }, l)),
      ),
      body,
    ),
  };
};
