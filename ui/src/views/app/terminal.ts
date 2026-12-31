/* Terminal web por aplicação e a configuração dele. */
import { asError } from '../../core/errors';
import { act, api } from '../../core/api';
import { fill, h, loadScript } from '../../core/dom';
import { invalid } from '../../core/form';
import { dur, when } from '../../core/format';
import { render } from '../../core/router';
import { EXTRA, can } from '../../core/state';
import { dataTable } from '../../core/table';
import { alertBox, ask, badge, btn, empty, field, modal, section, skeleton, toast, toggle } from '../../core/ui';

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
  const host = h('div', { class: 'tw-host' });
  const status = h('span', { class: 'muted small' }, 'conectando…');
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
    { class: 'modal' },
    h(
      'div',
      { class: 'card tw' },
      h(
        'div',
        { class: 'tw-bar' },
        h('h2', { class: 'm0' }, title),
        status,
        h('span', { class: 'hint grow tr' }, 'Sessão gravada. O shell enxerga as variáveis e os segredos da aplicação.'),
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
    let m: Record<string, any> = {};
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
        if (!(asError(e).data && (asError(e).data.need_code || /senha/.test(asError(e).message)))) return toast(asError(e).message, true);
      }
    }
    const pw = h('input', { type: 'password', autocomplete: 'current-password' });
    const code = h('input', { inputmode: 'numeric', autocomplete: 'one-time-code', placeholder: '123456', maxlength: 16 });
    const err = h('p', { class: 'alert bad mt3', role: 'alert', hidden: true });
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
          err.textContent = asError(e).message;
          err.hidden = false;
          (asError(e).data && asError(e).data.need_code ? code : pw).focus();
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
  const PROOF = {
    required: ' e a verificação em duas etapas',
    if_enabled: ' e, para quem usa duas etapas, o código',
    password: '',
  };
  const settings = (label, cls?) => h('a', { class: 'btn sm ' + (cls || ''), href: '#/settings/terminal' }, label);
  const usable = t.global_enabled && t.app_enabled;
  const node = h(
    'div',
    {},
    !t.global_enabled &&
      empty(
        'O terminal web está desligado',
        'Ligar no painel não libera nenhuma aplicação: cada uma é liberada nesta mesma tela.',
        can('admin') && btn('Ligar no painel', enableGlobal, 'pri'),
      ),
    t.global_enabled &&
      toggle('Permitir terminal nesta aplicação', 'Só administradores abrem.', t.app_enabled, {
        disabled: !can('admin'),
        onchange: e => switchApp(e.target.checked),
      })[0],
    usable &&
      t.blocked === 'need_2fa' &&
      h(
        'div',
        { class: 'mt4 mb4' },
        alertBox('warn', 'Ative a verificação em duas etapas', 'O painel exige duas etapas na sua conta para abrir o terminal.', [
          h('a', { class: 'btn sm pri', href: '#/settings/conta' }, 'Ativar na minha conta'),
          settings('Mudar a exigência'),
        ]),
      ),
    usable &&
      dataTable({
        key: 'terminal:' + a.id,
        rows: t.containers,
        columns: [
          { name: 'Container', cell: c => [h('b', { class: 'mono' }, c.container), h('div', { class: 'hint' }, c.where)] },
          { name: 'Estado', cell: c => (c.state === 'running' ? badge('success', 'em execução') : badge('warning', c.state)) },
          {
            name: '',
            cls: 'act',
            cell: c => btn('Abrir terminal', () => open(c), 'sm pri', { disabled: c.state !== 'running' || !t.can_open }),
          },
        ],
        none: empty('Nenhum container no ar', 'Publique a aplicação para abrir o terminal.'),
      }),
    t.global_enabled &&
      h(
        'p',
        { class: 'hint mt4' },
        `Pede a sua senha${PROOF[t.tfa_mode] || ''}${t.reauth_minutes ? `, e não pergunta de novo por ${t.reauth_minutes} min` : ''}. ` +
          `Fecha após ${t.idle_minutes} min parado ou ${t.max_minutes} min no total, e tudo fica gravado. Imagens sem shell (distroless) não abrem terminal.`,
      ),
  );
  return { node };
};

EXTRA.terminalCard = () => {
  const box = h('div', {}, skeleton(3));
  const STRONG = { required: 2, if_enabled: 1, password: 0 };
  const paint = async () => {
    const d = await api('GET', '/api/terminal'),
      p = d.policy;
    const [onRow, on] = toggle(
      'Permitir terminal web',
      'Desligado por padrão. Cada aplicação também precisa ser liberada em Ações, Terminal.',
      p.enabled,
    );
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
      { class: 'note warn mt3', role: 'alert', hidden: true },
      h('b', {}, 'Atenção: você está afrouxando a proteção do terminal. '),
      p.tfa_warning,
      h('label', { class: 'opt' }, ok, 'Entendi o risco e quero mudar mesmo assim'),
      field('Confirme com a sua senha', pw),
    );
    const radios = h(
      'div',
      { role: 'radiogroup', 'aria-label': 'Exigência de verificação em duas etapas', class: 'mt2' },
      p.tfa_modes.map(m =>
        h(
          'label',
          { class: 'opt' },
          h('input', {
            type: 'radio',
            name: 'tfa_mode',
            value: m.id,
            checked: m.id === p.tfa_mode,
            onchange: () => {
              mode = m.id;
              weak.hidden = STRONG[mode] >= STRONG[p.tfa_mode];
            },
          }),
          h(
            'span',
            {},
            m.label,
            m.id === 'required' && h('span', { class: 'badge b-success ml2' }, 'padrão seguro'),
            m.id === 'password' && h('span', { class: 'badge b-warning ml2' }, 'menos seguro'),
          ),
        ),
      ),
    );
    const view = async s => {
      const r = await act(() => api('GET', `/api/terminal/sessions/${s.id}/text`));
      if (r)
        modal(
          `Gravação: ${s.container} (${s.user})`,
          h('pre', { class: 'log scroll' }, r.text || '(sem saída)' + (r.truncated ? '\n… (início omitido)' : '')),
          null,
        );
    };
    const save = async () => {
      const body: Record<string, any> = {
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
          return invalid(ok, 'Marque "Entendi o risco" para afrouxar a verificação');
        }
        body.confirm_weaker = true;
        body.password = pw.value;
      }
      if (await act(() => api('PUT', '/api/terminal', body), 'Salvo')) paint();
    };
    fill(
      box,
      onRow,
      h('h3', { class: 'mt4' }, 'Verificação em duas etapas (2FA) para abrir'),
      h('p', { class: 'hint m0' }, 'O shell enxerga os segredos da aplicação. Afrouxar pede a sua senha e fica registrado na auditoria.'),
      radios,
      weak,
      h(
        'div',
        { class: 'form mt4' },
        field('Não pedir de novo por (min)', grace, '', '0 pede sempre.'),
        field('Inatividade (min)', idle),
        field('Duração máxima (min)', max),
        field('Sessões simultâneas', ses),
        field('Guardar gravações (dias)', ret),
      ),
      h('div', { class: 'mt4' }, btn('Salvar', save, 'pri')),
      h('h3', { class: 'mt6 mb2' }, 'Sessões recentes'),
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
  paint().catch(e => fill(box, h('p', { class: 'muted' }, e.message)));
  const el = section('Terminal web', 'Abre um shell dentro do container pelo navegador, com gravação de tudo.', box);
  el.id = 'terminal-card';
  return el;
};
