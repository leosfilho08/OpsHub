/* Verificação em duas etapas, sessões abertas e política de segurança. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { ago } from '../../core/format.js';
import { EXTRA, S } from '../../core/state.js';
import { ask, badge, btn, copy, decorateTables, field, modal, section, skeleton, toggle } from '../../core/ui.js';

const CODES_TXT = codes => 'Códigos de recuperação (' + S.brand.name + ')\n' + 'Cada código vale uma vez.\n\n' + codes.join('\n') + '\n';

function showRecovery(codes, then) {
  const dl = () => {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([CODES_TXT(codes)], { type: 'text/plain' }));
    a.download = 'codigos-de-recuperacao.txt';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  };
  const close = modal(
    'Códigos de recuperação',
    h(
      'div',
      {},
      h(
        'p',
        {},
        'Guarde estes códigos em local seguro (gerenciador de senhas). Cada um vale uma vez e substitui o aplicativo caso você perca o celular. ',
        h('b', {}, 'Eles não serão mostrados de novo.'),
      ),
      h('pre', { class: 'log' }, codes.join('\n')),
      h(
        'div',
        { class: 'row' },
        h(
          'button',
          {
            class: 'btn',
            onclick: () => {
              copy(codes.join('\n'), 'Copiado');
            },
          },
          'Copiar',
        ),
        h('button', { class: 'btn', onclick: dl }, 'Baixar .txt'),
      ),
    ),
    null,
  );
  const m = document.body.lastElementChild,
    b = m.querySelector('.row:last-child .btn');
  m.onclick = null;
  b.textContent = 'Já guardei';
  b.onclick = () => {
    close();
    then && then();
  };
}

function setup2fa(done) {
  const pw = h('input', { type: 'password', autocomplete: 'current-password' });
  modal(
    'Ativar verificação em duas etapas',
    h(
      'div',
      {},
      h(
        'p',
        { class: 'muted' },
        'Use um aplicativo autenticador (Google Authenticator, Microsoft Authenticator, Authy, 1Password...). Confirme sua senha para gerar a chave.',
      ),
      field('Sua senha', pw),
    ),
    async () => {
      const r = await act(() => api('POST', '/api/me/2fa/setup', { password: pw.value }));
      if (!r) return false;
      const code = h('input', { inputmode: 'numeric', maxlength: 6, placeholder: '000000', autocomplete: 'one-time-code' });
      const spaced = r.secret.replace(/(.{4})/g, '$1 ').trim();
      setTimeout(
        () =>
          modal(
            'Cadastre a chave no aplicativo',
            h(
              'div',
              {},
              h(
                'ol',
                {},
                h('li', {}, 'No aplicativo, escolha adicionar conta e "inserir chave de configuração".'),
                h('li', {}, 'Conta: ', h('b', {}, r.account), ' · Emissor: ', h('b', {}, r.issuer), ' · Tipo: baseado em tempo.'),
                h('li', {}, 'Digite a chave abaixo e depois o código de 6 dígitos que o aplicativo mostrar.'),
              ),
              h(
                'div',
                {
                  class: 'mono keybox',
                },
                spaced,
              ),
              h(
                'div',
                { class: 'row mt2' },
                h(
                  'button',
                  {
                    class: 'btn sm',
                    onclick: () => {
                      copy(r.secret, 'Chave copiada');
                    },
                  },
                  'Copiar chave',
                ),
                h('a', { class: 'btn sm', href: r.uri }, 'Abrir no aplicativo do celular'),
              ),
              field('Código de 6 dígitos', code),
            ),
            async () => {
              const x = await act(() => api('POST', '/api/me/2fa/enable', { code: code.value }));
              if (!x) return false;
              setTimeout(() => showRecovery(x.recovery_codes, done), 50);
            },
            'Ativar',
          ),
        60,
      );
    },
    'Continuar',
  );
}

EXTRA.force2fa = () => {
  const app = document.getElementById('app');
  app.replaceChildren();
  app.append(
    h(
      'div',
      { class: 'login' },
      h(
        'div',
        { class: 'card' },
        S.brand && h('h2', {}, 'Ative a verificação em duas etapas'),
        h(
          'p',
          { class: 'muted' },
          'A política de segurança desta instalação exige verificação em duas etapas para administradores. Ative agora para continuar.',
        ),
        h(
          'div',
          { class: 'row mt3' },
          h('button', { class: 'btn pri', onclick: () => setup2fa(() => location.reload()) }, 'Ativar agora'),
          h(
            'button',
            {
              class: 'btn',
              onclick: () => {
                api('POST', '/api/logout').catch(() => {});
                sessionStorage.removeItem('tb_token');
                location.reload();
              },
            },
            'Sair',
          ),
        ),
      ),
    ),
  );
};

const when_ = t => (t ? ago(t) : '—');

const uaName = ua => {
  ua = ua || '';
  const br = /Edg\//.test(ua)
    ? 'Edge'
    : /OPR\//.test(ua)
      ? 'Opera'
      : /Firefox\//.test(ua)
        ? 'Firefox'
        : /Chrome\//.test(ua)
          ? 'Chrome'
          : /Safari\//.test(ua)
            ? 'Safari'
            : /curl|python|urllib|Go-http/i.test(ua)
              ? 'Script / API'
              : 'Navegador';
  const os = /Windows/.test(ua)
    ? 'Windows'
    : /Android/.test(ua)
      ? 'Android'
      : /iPhone|iPad/.test(ua)
        ? 'iOS'
        : /Mac OS X/.test(ua)
          ? 'macOS'
          : /Linux/.test(ua)
            ? 'Linux'
            : '';
  return br + (os ? ' em ' + os : '');
};

EXTRA.accountCard = () => {
  const tfa = h('div', {}, skeleton(2)),
    sessions = h('div', {}, skeleton(3));
  const paint = async () => {
    const [st, ss] = await Promise.all([api('GET', '/api/me/2fa'), api('GET', '/api/me/sessions')]);
    const confirmWith = (title, call) => {
      const pw = h('input', { type: 'password', autocomplete: 'current-password' }),
        code = h('input', { inputmode: 'numeric', placeholder: 'código do aplicativo', maxlength: 16 });
      modal(
        title,
        h('div', {}, field('Sua senha', pw), field('Código do aplicativo ou de recuperação', code)),
        async () => {
          const x = await act(() => call(pw.value, code.value));
          if (!x) return false;
          if (x.recovery_codes) setTimeout(() => showRecovery(x.recovery_codes), 50);
          paint();
        },
        'Confirmar',
      );
    };
    const renew = () =>
      confirmWith('Gerar novos códigos de recuperação', (password, code) => api('POST', '/api/me/2fa/recovery', { password, code }));
    const disable = () =>
      confirmWith('Desativar a verificação em duas etapas', (password, code) =>
        api('POST', '/api/me/2fa/disable', { password, code }).then(() => ({ ok: true })),
      );
    fill(
      tfa,
      st.enabled
        ? [
            h(
              'p',
              { class: 'row' },
              badge('success', 'ativa'),
              h(
                'span',
                { class: 'muted' },
                `${st.recovery_left} códigos de recuperação restantes${st.recovery_left <= 2 ? ': gere novos' : ''}`,
              ),
            ),
            h('div', { class: 'row' }, btn('Gerar novos códigos', renew), !st.required && btn('Desativar', disable, 'ghost dan')),
          ]
        : [
            h('p', { class: 'muted' }, 'Desativada. Recomendada para todos e importante para quem administra.'),
            btn('Ativar', () => setup2fa(paint), 'pri'),
          ],
    );
    const end = async (path, ok) => {
      if (await act(() => path().then(() => true), ok)) paint();
    };
    fill(
      sessions,
      h(
        'table',
        {},
        h(
          'thead',
          {},
          h(
            'tr',
            {},
            ['Dispositivo', 'IP', 'Atividade', ''].map(x => h('th', {}, x || h('span', { class: 'sr-only' }, 'Ações'))),
          ),
        ),
        h(
          'tbody',
          {},
          ss.map(s =>
            h(
              'tr',
              {},
              h(
                'td',
                {},
                h('b', {}, s.kind === 'api' ? 'Token de API' + (s.label ? ': ' + s.label : '') : uaName(s.ua)),
                s.current && [' ', badge('success', 'esta sessão')],
              ),
              h('td', { class: 'mono' }, s.ip || '—'),
              h('td', { class: 'muted' }, when_(s.last_seen || s.created_at)),
              h(
                'td',
                { class: 'act' },
                !s.current &&
                  btn('Encerrar', () => end(() => api('DELETE', '/api/me/sessions/' + s.id), 'Sessão encerrada'), 'sm ghost dan'),
              ),
            ),
          ),
        ),
      ),
      ss.length > 1 &&
        h(
          'div',
          { class: 'mt3' },
          btn('Encerrar todas as outras', async () => {
            if (await ask('Encerrar todas as outras sessões? Quem estiver usando sua conta em outro lugar precisa entrar de novo.'))
              await end(() => api('POST', '/api/me/sessions/revoke-others'), 'Outras sessões encerradas');
          }),
        ),
    );
    decorateTables(sessions);
  };
  paint().catch(e => {
    fill(tfa, h('p', { class: 'muted' }, e.message));
    fill(sessions);
  });
  return [
    section('Verificação em duas etapas', 'Pede um código do aplicativo autenticador além da senha.', tfa),
    section('Sessões abertas', 'Onde a sua conta está conectada agora.', sessions),
  ];
};

EXTRA.policyCard = () => {
  const box = h('div', {}, skeleton(3));
  api('GET', '/api/security/policy')
    .then(p => {
      const [reqRow, req] = toggle(
          'Exigir duas etapas dos administradores',
          'Quem ainda não ativou só vê a tela de configuração ao entrar.',
          p.require_2fa,
        ),
        dir = h('input', { value: p.backup_copy_to || '', placeholder: '/mnt/backup-externo/terabits' });
      fill(
        box,
        reqRow,
        field('Cópia externa do backup do painel', dir, 'mt4', 'Pasta de um disco externo ou de rede já montada. Vazio desliga a cópia.'),
        h(
          'div',
          { class: 'kv mt4' },
          h('div', {}, 'Sessão sem uso'),
          h('div', {}, `encerra em ${p.idle_minutes} min, e em ${p.session_hours} h no máximo`),
          h('div', {}, 'Proxy confiável'),
          h('div', {}, p.trusted_proxies || 'nenhum'),
          h('div', {}, 'TLS direto'),
          h('div', {}, p.tls ? 'sim' : 'não'),
        ),
        h(
          'div',
          { class: 'mt4' },
          btn(
            'Salvar',
            () => act(() => api('PUT', '/api/security/policy', { require_2fa: req.checked, backup_copy_to: dir.value }), 'Política salva'),
            'pri',
          ),
        ),
      );
    })
    .catch(e => fill(box, h('p', { class: 'muted' }, e.message)));
  return section('Política de segurança', 'Vale para toda a instalação.', box);
};
