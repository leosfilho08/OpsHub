/* Verificação em duas etapas, sessões abertas e política de segurança. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { ago } from '../../core/format.js';
import { EXTRA, S } from '../../core/state.js';
import { badge, copy, field, modal } from '../../core/ui.js';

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
      h('pre', { class: 'log', style: 'letter-spacing:.05em;font-size:14px' }, codes.join('\n')),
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
                { style: 'padding-left:20px' },
                h('li', {}, 'No aplicativo, escolha adicionar conta e "inserir chave de configuração".'),
                h('li', {}, 'Conta: ', h('b', {}, r.account), ' · Emissor: ', h('b', {}, r.issuer), ' · Tipo: baseado em tempo.'),
                h('li', {}, 'Digite a chave abaixo e depois o código de 6 dígitos que o aplicativo mostrar.'),
              ),
              h(
                'div',
                {
                  class: 'mono',
                  style:
                    'font-size:17px;letter-spacing:.08em;padding:10px 12px;border:1px solid var(--line2);border-radius:8px;background:var(--surface-2);user-select:all',
                },
                spaced,
              ),
              h(
                'div',
                { class: 'row', style: 'margin-top:8px' },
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
        { class: 'card', style: 'width:min(460px,100%)' },
        S.brand && h('h2', {}, 'Ative a verificação em duas etapas'),
        h(
          'p',
          { class: 'muted' },
          'A política de segurança desta instalação exige verificação em duas etapas para administradores. Ative agora para continuar.',
        ),
        h(
          'div',
          { class: 'row', style: 'margin-top:12px' },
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
  const box = h('div', { class: 'card' }, h('h2', {}, 'Acesso e sessões'), h('p', { class: 'muted' }, 'Carregando…'));
  const paint = async () => {
    const [st, ss] = await Promise.all([api('GET', '/api/me/2fa'), api('GET', '/api/me/sessions')]);
    const pwc = (title, extra) => {
      const pw = h('input', { type: 'password', autocomplete: 'current-password' }),
        code = h('input', { inputmode: 'numeric', placeholder: 'código do aplicativo', maxlength: 16 });
      modal(
        title,
        h('div', {}, field('Sua senha', pw), field('Código atual do aplicativo (ou de recuperação)', code)),
        async () => {
          const x = await act(() => extra(pw.value, code.value));
          if (!x) return false;
          if (x.recovery_codes) setTimeout(() => showRecovery(x.recovery_codes), 50);
          paint();
        },
        'Confirmar',
      );
    };
    fill(
      box,
      h('h2', {}, 'Acesso e sessões'),
      h('h3', {}, 'Verificação em duas etapas'),
      st.enabled
        ? h(
            'div',
            {},
            h(
              'p',
              {},
              badge('success', 'ativa'),
              ' Códigos de recuperação restantes: ',
              h('b', {}, st.recovery_left),
              st.recovery_left <= 2 ? ' (gere novos)' : '',
            ),
            h(
              'div',
              { class: 'row' },
              h(
                'button',
                {
                  class: 'btn',
                  onclick: () =>
                    pwc(
                      'Gerar novos códigos de recuperação',
                      async (p, c) => await api('POST', '/api/me/2fa/recovery', { password: p, code: c }),
                    ),
                },
                'Gerar novos códigos',
              ),
              !st.required &&
                h(
                  'button',
                  {
                    class: 'btn dan',
                    onclick: () =>
                      pwc('Desativar verificação em duas etapas', async (p, c) => {
                        await api('POST', '/api/me/2fa/disable', { password: p, code: c });
                        return { ok: true };
                      }),
                  },
                  'Desativar',
                ),
            ),
          )
        : h(
            'div',
            {},
            h(
              'p',
              { class: 'muted' },
              'Pede um código do aplicativo autenticador além da senha. Recomendado para todos, obrigatório para administradores em produção.',
            ),
            h('button', { class: 'btn pri', onclick: () => setup2fa(paint) }, 'Ativar'),
          ),
      h('h3', { style: 'margin-top:20px' }, 'Sessões abertas'),
      h(
        'table',
        { class: 'rt' },
        h(
          'thead',
          {},
          h(
            'tr',
            {},
            ['Dispositivo', 'IP', 'Última atividade', ''].map(x => h('th', {}, x)),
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
                { 'data-label': 'Dispositivo' },
                s.kind === 'api' ? 'Token de API' + (s.label ? ': ' + s.label : '') : uaName(s.ua),
                s.current && [' ', badge('success', 'esta sessão')],
              ),
              h('td', { 'data-label': 'IP', class: 'mono' }, s.ip || '—'),
              h('td', { 'data-label': 'Atividade' }, when_(s.last_seen || s.created_at)),
              h(
                'td',
                {},
                !s.current &&
                  h(
                    'button',
                    {
                      class: 'btn sm',
                      onclick: async () => {
                        if (
                          await act(async () => {
                            await api('DELETE', '/api/me/sessions/' + s.id);
                            return true;
                          }, 'Sessão encerrada')
                        )
                          paint();
                      },
                    },
                    'Encerrar',
                  ),
              ),
            ),
          ),
        ),
      ),
      ss.length > 1 &&
        h(
          'button',
          {
            class: 'btn',
            style: 'margin-top:10px',
            onclick: async () => {
              if (
                await act(async () => {
                  await api('POST', '/api/me/sessions/revoke-others');
                  return true;
                }, 'Outras sessões encerradas')
              )
                paint();
            },
          },
          'Encerrar todas as outras',
        ),
    );
  };
  paint().catch(e => fill(box, h('h2', {}, 'Acesso e sessões'), h('p', { class: 'muted' }, e.message)));
  return box;
};

EXTRA.policyCard = () => {
  const box = h('div', { class: 'card' }, h('h2', {}, 'Política de segurança'), h('p', { class: 'muted' }, 'Carregando…'));
  api('GET', '/api/security/policy')
    .then(p => {
      const req = h('input', { type: 'checkbox', checked: p.require_2fa }),
        dir = h('input', { value: p.backup_copy_to || '', placeholder: '/mnt/backup-externo/terabits' });
      fill(
        box,
        h('h2', {}, 'Política de segurança'),
        h(
          'label',
          { class: 'switch' },
          req,
          h('span', { class: 'sw' }),
          h(
            'span',
            {},
            h('b', {}, 'Exigir verificação em duas etapas dos administradores'),
            h('span', { class: 'hint', style: 'display:block' }, 'Quem ainda não ativou só vê a tela de configuração do 2FA ao entrar.'),
          ),
        ),
        field('Cópia externa do backup do painel (pasta de disco externo ou rede já montada)', dir),
        h(
          'p',
          { class: 'hint' },
          `Sessões expiram após ${p.idle_minutes} min sem atividade e em ${p.session_hours} h no máximo. Proxy confiável: ${p.trusted_proxies || 'nenhum'} · TLS direto: ${p.tls ? 'sim' : 'não'}.`,
        ),
        h(
          'button',
          {
            class: 'btn pri',
            style: 'margin-top:8px',
            onclick: () =>
              act(() => api('PUT', '/api/security/policy', { require_2fa: req.checked, backup_copy_to: dir.value }), 'Política salva'),
          },
          'Salvar',
        ),
      );
    })
    .catch(e => fill(box, h('h2', {}, 'Política de segurança'), h('p', { class: 'muted' }, e.message)));
  return box;
};
