/* Terminal web por aplicação e a configuração dele. */
import { act, api } from '../../core/api.js';
import { fill, h, loadScript } from '../../core/dom.js';
import { dur, when } from '../../core/format.js';
import { render } from '../../core/router.js';
import { EXTRA, can } from '../../core/state.js';
import { ask, badge, field, modal, toast } from '../../core/ui.js';

async function loadXterm() {
  if (window.Terminal && window.FitAddon) return;
  if (!document.getElementById('xterm-css'))
    document.head.append(h('link', { id: 'xterm-css', rel: 'stylesheet', href: '/vendor/xterm.css' }));
  await loadScript('/vendor/xterm.js');
  await loadScript('/vendor/addon-fit.js');
}

async function openTerminal(title, ticket) {
  await loadXterm();
  const term = new window.Terminal({
    cursorBlink: true,
    fontSize: 13,
    fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
    scrollback: 5000,
    theme: { background: '#0d1117', foreground: '#d7dde5' },
  });
  const fit = new window.FitAddon.FitAddon();
  term.loadAddon(fit);
  const host = h('div', { style: 'flex:1;min-height:0;padding:8px 10px' });
  const status = h('span', { class: 'muted', style: 'font-size:12px' }, 'conectando…');
  let ws,
    ended = false;
  const close = () => {
    ended = true;
    try {
      ws && ws.close();
    } catch {
      /* já fechado */
    }
    ro.disconnect();
    overlay.remove();
    term.dispose();
  };
  const overlay = h(
    'div',
    { class: 'modal', style: 'padding:0;align-items:stretch;justify-content:stretch' },
    h(
      'div',
      {
        style:
          'display:flex;flex-direction:column;width:min(1100px,96vw);height:min(720px,92vh);margin:auto;background:#0d1117;border-radius:10px;overflow:hidden;box-shadow:0 20px 50px rgba(0,0,0,.4)',
      },
      h(
        'div',
        { style: 'display:flex;align-items:center;gap:12px;padding:8px 12px;background:#161b22;color:#d7dde5;font-size:13px' },
        h('b', {}, title),
        status,
        h('span', { style: 'flex:1' }),
        h('span', { style: 'font-size:12px;opacity:.7' }, 'sessão gravada · o shell enxerga as variáveis e segredos da aplicação'),
        h('button', { class: 'btn sm', onclick: close }, 'Encerrar'),
      ),
      host,
    ),
  );
  document.body.append(overlay);
  term.open(host);
  fit.fit();
  term.focus();
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  ws = new WebSocket(`${proto}://${location.host}/ws/terminal?ticket=${encodeURIComponent(ticket)}`);
  ws.binaryType = 'arraybuffer';
  const sendSize = () => {
    if (ws.readyState === 1) ws.send(JSON.stringify({ t: 'resize', cols: term.cols, rows: term.rows }));
  };
  ws.onopen = () => {
    status.textContent = 'conectado';
    sendSize();
  };
  ws.onmessage = ev => {
    if (typeof ev.data !== 'string') return term.write(new Uint8Array(ev.data));
    let m = {};
    try {
      m = JSON.parse(ev.data);
    } catch {
      return;
    }
    if (m.t === 'exit') term.write('\r\n\x1b[2m[sessão encerrada]\x1b[0m\r\n');
    if (m.t === 'info') term.write(`\r\n\x1b[33m[${m.msg}]\x1b[0m\r\n`);
  };
  ws.onclose = () => {
    if (!ended) {
      status.textContent = 'desconectado';
      term.write('\r\n\x1b[2m[conexão fechada]\x1b[0m\r\n');
    }
  };
  ws.onerror = () => {
    status.textContent = 'erro de conexão';
  };
  const enc = new TextEncoder();
  term.onData(d => {
    if (ws.readyState === 1) ws.send(enc.encode(d));
  });
  const ro = new ResizeObserver(() => {
    try {
      fit.fit();
      sendSize();
    } catch {
      /* sem layout ainda */
    }
  });
  ro.observe(host);
}

EXTRA.handlers.terminal = async a => {
  const t = await api('GET', `/api/apps/${a.id}/terminal`);
  const reload = () => render();
  const ticket = (c, body) => api('POST', `/api/apps/${a.id}/terminal/ticket`, { ...body, replica: c.idx });
  const launch = r => openTerminal(`${r.container} · ${r.where}`, r.ticket).catch(e => toast(e.message, true));
  const open = async c => {
    if (t.reconfirm_in > 0) {
      // confirmou há pouco: a política permite abrir sem pedir de novo
      try {
        return launch(await ticket(c, {}));
      } catch (e) {
        if (!(e.data && (e.data.need_code || /senha/.test(e.message)))) return toast(e.message, true);
      }
    }
    const pw = h('input', { type: 'password', autocomplete: 'current-password' });
    const code = h('input', { inputmode: 'numeric', autocomplete: 'one-time-code', placeholder: '123456', maxlength: 16 });
    const err = h('p', { class: 'badbox', role: 'alert', style: 'display:none;margin:10px 0 0' });
    modal(
      'Abrir terminal em ' + c.container,
      h(
        'div',
        {},
        h(
          'p',
          { class: 'muted' },
          'Confirme sua identidade. O terminal roda dentro do container, vê as variáveis de ambiente e fica gravado na auditoria.',
        ),
        field('Sua senha', pw),
        t.ask_code && field('Código do aplicativo autenticador (ou um código de recuperação)', code),
        t.ask_code &&
          h('p', { class: 'hint' }, 'Se acabou de usar um código para entrar no painel, espere o próximo aparecer no aplicativo.'),
        err,
      ),
      async () => {
        try {
          launch(await ticket(c, { password: pw.value, code: code.value }));
        } catch (e) {
          err.textContent = e.message;
          err.style.display = '';
          (e.data && e.data.need_code ? code : pw).focus();
          return false;
        }
      },
      'Abrir',
    );
  };
  const switchApp = async on => {
    if (
      await act(
        () => api('PUT', `/api/apps/${a.id}/terminal`, { enabled: on }),
        on ? 'Terminal ligado nesta aplicação' : 'Terminal desligado',
      )
    )
      reload();
  };
  const enableGlobal = async () => {
    if (
      (await ask('Ligar o terminal web no painel? Ele continua desligado em cada aplicação até você ligá-lo.')) &&
      (await act(() => api('PUT', '/api/terminal', { enabled: true }), 'Terminal web ligado'))
    )
      reload();
  };
  const node = h(
    'div',
    { class: 'card' },
    h('h2', {}, 'Terminal'),
    h(
      'p',
      { class: 'muted' },
      'Abre um shell dentro do container da aplicação, direto no navegador. Somente administradores, com confirmação por senha' +
        ({
          required: ' e verificação em duas etapas (obrigatória)',
          if_enabled: ' e, para quem tem 2FA ativo, o código do aplicativo',
          password: ' (2FA não é pedido: política afrouxada)',
        }[t.tfa_mode] || '') +
        (t.reauth_minutes ? `, sem pedir de novo por ${t.reauth_minutes} min` : '') +
        `. Sessões encerram após ${t.idle_minutes} min parados ou ${t.max_minutes} min no total, e a saída é gravada.`,
    ),
    !t.global_enabled &&
      h(
        'div',
        { class: 'empty' },
        'O terminal web está desligado no painel. ',
        can('admin') && h('button', { class: 'btn', onclick: enableGlobal }, 'Ligar no painel'),
      ),
    t.global_enabled &&
      h(
        'label',
        { class: 'switch' },
        h('input', { type: 'checkbox', checked: t.app_enabled, disabled: !can('admin'), onchange: e => switchApp(e.target.checked) }),
        h('span', { class: 'sw' }),
        h('span', {}, h('b', {}, 'Permitir terminal nesta aplicação')),
      ),
    t.global_enabled &&
      t.app_enabled &&
      t.blocked === 'need_2fa' &&
      h(
        'div',
        { class: 'warnbox', role: 'status', style: 'margin-top:10px' },
        h('b', {}, 'Falta a verificação em duas etapas na sua conta. '),
        'A política do painel exige 2FA para abrir o terminal. ',
        h(
          'div',
          { class: 'row', style: 'margin-top:8px' },
          h('a', { class: 'btn sm pri', href: '#/settings' }, 'Ativar 2FA na minha conta'),
          h(
            'a',
            {
              class: 'btn sm',
              href: '#/settings',
              onclick: () => {
                try {
                  sessionStorage.setItem('tb_focus', 'terminal');
                } catch {
                  /* ignore */
                }
              },
            },
            'Mudar a exigência do terminal',
          ),
        ),
      ),
    t.global_enabled &&
      t.app_enabled &&
      h(
        'table',
        { class: 'rt', style: 'margin-top:12px' },
        h(
          'thead',
          {},
          h(
            'tr',
            {},
            ['Container', 'Onde', 'Estado', ''].map(x => h('th', {}, x)),
          ),
        ),
        h(
          'tbody',
          {},
          t.containers.map(c =>
            h(
              'tr',
              {},
              h('td', { class: 'mono', 'data-label': 'Container' }, c.container),
              h('td', { 'data-label': 'Onde' }, c.where),
              h('td', { 'data-label': 'Estado' }, c.state === 'running' ? badge('success', 'em execução') : badge('warning', c.state)),
              h(
                'td',
                {},
                h(
                  'button',
                  { class: 'btn pri sm', disabled: c.state !== 'running' || !t.can_open, onclick: () => open(c) },
                  'Abrir terminal',
                ),
              ),
            ),
          ),
        ),
      ),
    h(
      'p',
      { class: 'hint', style: 'margin-top:10px' },
      'Imagens sem shell (distroless) não abrem terminal. Para depurar, use os logs ou uma imagem de depuração.',
    ),
  );
  return { node };
};

EXTRA.terminalCard = () => {
  const box = h('div', { class: 'card', id: 'terminal-card' }, h('h2', {}, 'Terminal web'), h('p', { class: 'muted' }, 'Carregando…'));
  const STRONG = { required: 2, if_enabled: 1, password: 0 };
  const paint = async () => {
    const d = await api('GET', '/api/terminal'),
      p = d.policy;
    const on = h('input', { type: 'checkbox', checked: p.enabled });
    const num = (v, lo, hi) => h('input', { type: 'number', min: lo, max: hi, value: v });
    const idle = num(p.idle_minutes, 1, 240),
      max = num(p.max_minutes, 5, 720),
      ses = num(p.max_sessions, 1, 20),
      ret = num(p.retention_days, 1, 3650),
      grace = num(p.reauth_minutes, 0, 60);
    let mode = p.tfa_mode;
    const pw = h('input', { type: 'password', autocomplete: 'current-password' }),
      ok = h('input', { type: 'checkbox' });
    const weak = h(
      'div',
      { class: 'warnbox', role: 'alert', style: 'display:none;margin-top:10px' },
      h('b', {}, 'Atenção: você está afrouxando a proteção do terminal. '),
      p.tfa_warning,
      h('label', { class: 'opt' }, ok, 'Entendi o risco e quero mudar mesmo assim'),
      field('Confirme com a sua senha', pw),
    );
    const radios = h(
      'div',
      { role: 'radiogroup', 'aria-label': 'Exigência de verificação em duas etapas', style: 'display:grid;gap:6px;margin-top:6px' },
      p.tfa_modes.map(m =>
        h(
          'label',
          { class: 'opt' },
          h('input', {
            type: 'radio',
            name: 'tfa_mode',
            value: m.id,
            checked: m.id === p.tfa_mode,
            style: 'width:auto;margin-top:3px',
            onchange: () => {
              mode = m.id;
              weak.style.display = STRONG[mode] < STRONG[p.tfa_mode] ? '' : 'none';
            },
          }),
          h(
            'span',
            {},
            m.label,
            m.id === 'required' && h('span', { class: 'badge b-success', style: 'margin-left:6px' }, 'padrão seguro'),
            m.id === 'password' && h('span', { class: 'badge b-warning', style: 'margin-left:6px' }, 'menos seguro'),
          ),
        ),
      ),
    );
    const view = async s => {
      const r = await act(() => api('GET', `/api/terminal/sessions/${s.id}/text`));
      if (r)
        modal(
          `Gravação: ${s.container} (${s.user})`,
          h(
            'pre',
            { class: 'log', style: 'max-height:60vh;overflow:auto' },
            r.text || '(sem saída)' + (r.truncated ? '\n… (início omitido)' : ''),
          ),
          null,
        );
    };
    const save = async () => {
      const body = {
        enabled: on.checked,
        tfa_mode: mode,
        reauth_minutes: +grace.value,
        idle_minutes: +idle.value,
        max_minutes: +max.value,
        max_sessions: +ses.value,
        retention_days: +ret.value,
      };
      if (STRONG[mode] < STRONG[p.tfa_mode]) {
        if (!ok.checked) {
          toast('Marque "Entendi o risco" para afrouxar a verificação', true);
          ok.focus();
          return;
        }
        body.confirm_weaker = true;
        body.password = pw.value;
      }
      if (await act(() => api('PUT', '/api/terminal', body), 'Salvo')) paint();
    };
    fill(
      box,
      h('h2', {}, 'Terminal web'),
      h(
        'label',
        { class: 'switch' },
        on,
        h('span', { class: 'sw' }),
        h(
          'span',
          {},
          h('b', {}, 'Permitir terminal web'),
          h(
            'span',
            { class: 'hint', style: 'display:block' },
            'Desligado por padrão. Cada aplicação também precisa ser liberada na aba Terminal dela.',
          ),
        ),
      ),
      h('h3', { style: 'margin-top:16px' }, 'Verificação em duas etapas (2FA) para abrir'),
      h(
        'p',
        { class: 'hint', style: 'margin:0' },
        'O shell enxerga os segredos da aplicação. Afrouxar pede a sua senha e fica registrado na auditoria.',
      ),
      radios,
      weak,
      h(
        'div',
        { class: 'grid g2', style: 'margin-top:12px' },
        field('Não pedir de novo por (min, 0 = sempre pedir)', grace),
        field('Inatividade (min)', idle),
        field('Duração máxima (min)', max),
        field('Sessões simultâneas', ses),
        field('Guardar gravações (dias)', ret),
      ),
      h('button', { class: 'btn pri', style: 'margin-top:8px', onclick: save }, 'Salvar'),
      h('h3', { style: 'margin-top:18px' }, 'Sessões recentes'),
      d.sessions.length
        ? h(
            'table',
            { class: 'rt' },
            h(
              'thead',
              {},
              h(
                'tr',
                {},
                ['Usuário', 'Container', 'Início', 'Duração', ''].map(x => h('th', {}, x)),
              ),
            ),
            h(
              'tbody',
              {},
              d.sessions.slice(0, 15).map(s =>
                h(
                  'tr',
                  {},
                  h('td', { 'data-label': 'Usuário' }, s.user),
                  h('td', { class: 'mono', 'data-label': 'Container' }, s.container),
                  h('td', { 'data-label': 'Início' }, when(s.started)),
                  h('td', { 'data-label': 'Duração' }, s.active ? badge('running', 'aberta') : dur(s.started, s.ended)),
                  h(
                    'td',
                    {},
                    s.active
                      ? h(
                          'button',
                          {
                            class: 'btn sm dan',
                            onclick: async () => {
                              if (await act(() => api('POST', `/api/terminal/sessions/${s.id}/kill`), 'Encerrando'))
                                setTimeout(paint, 1500);
                            },
                          },
                          'Encerrar',
                        )
                      : h('button', { class: 'btn sm', onclick: () => view(s) }, 'Ver gravação'),
                  ),
                ),
              ),
            ),
          )
        : h('p', { class: 'muted' }, 'Nenhuma sessão ainda.'),
    );
    try {
      if (sessionStorage.getItem('tb_focus') === 'terminal') {
        sessionStorage.removeItem('tb_focus');
        box.scrollIntoView({ block: 'start' });
      }
    } catch {
      /* ignore */
    }
  };
  paint().catch(e => fill(box, h('h2', {}, 'Terminal web'), h('p', { class: 'muted' }, e.message)));
  return box;
};
