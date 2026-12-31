/* Os endereços de uma aplicação e a senha pedida para abrir o site. */
import { asError } from '../../core/errors';
import { act, api } from '../../core/api';
import { fill, h } from '../../core/dom';
import { when } from '../../core/format';
import { invalid, named } from '../../core/form';
import { render } from '../../core/router';
import { can } from '../../core/state';
import { alertBox, ask, badge, btn, ext, field, iconBtn, modal, section, segments, sel, skeleton } from '../../core/ui';
import { edited } from '../../core/unsaved';
import { domainReport } from '../domain-check';

const address = (value, label, placeholder = 'app.suaempresa.com.br') =>
  h('input', { value, placeholder, 'aria-label': label, inputmode: 'url', autocomplete: 'off', disabled: !can('dev') });

// O par que a pessoa quase sempre quer: www para quem não tem, e sem www para quem tem.
const pair = main => (!main ? '' : main.startsWith('www.') ? main.slice(4) : 'www.' + main);

function domainSection(a) {
  const main = address(a.domain || '', 'Domínio principal'),
    rows = h('div', { class: 'addresses' }),
    out = h('div', { class: 'mt4', role: 'status' });
  named({ domain: main });

  const verify = async value => {
    if (!value) return invalid(main, 'Informe o domínio antes de verificar, por exemplo app.suaempresa.com.br');
    fill(out, skeleton(3));
    try {
      fill(out, domainReport(await api('GET', `/api/apps/${a.id}/domain-check?domain=` + encodeURIComponent(value))));
    } catch (e) {
      fill(out, alertBox('bad', 'Não foi possível verificar', asError(e).message));
    }
  };

  const add = (domain = '', redirect = true) => {
    const name = address(domain, 'Outro endereço', 'www.suaempresa.com.br'),
      what = sel(
        [
          ['1', 'Leva ao principal'],
          ['', 'Abre o mesmo site'],
        ],
        redirect ? '1' : '',
        !can('dev'),
        'O que este endereço faz',
      );
    const row = h(
      'div',
      { class: 'row' },
      h('div', { class: 'grow' }, name),
      what,
      iconBtn('check', 'Verificar este endereço', () => verify(name.value.trim())),
      can('dev') && iconBtn('trash', 'Tirar este endereço', () => (row.remove(), edited(rows))),
    );
    row.read = () => ({ domain: name.value.trim(), redirect: !!what.value });
    rows.append(row);
    return name;
  };
  a.other_domains.forEach(x => add(x.domain, x.redirect));

  const suggest = () => {
    const typed = main.value.trim().toLowerCase(),
      used = [...rows.children].map((r: any) => r.read().domain);
    const other = pair(typed);
    add(used.includes(other) || /\.localhost$/.test(typed) ? '' : other).focus();
    edited(rows);
  };
  const save = async () => {
    const others = [...rows.children].map((r: any) => r.read()).filter(x => x.domain);
    if (await act(() => api('PUT', `/api/apps/${a.id}/domains`, { domain: main.value.trim(), others }), 'Endereços salvos')) render();
  };

  return section(
    'Domínio e HTTPS',
    'O certificado é automático com o proxy ligado. Cada endereço precisa apontar para este servidor no provedor do domínio.',
    field('Domínio principal', main, '', 'Vazio tira o domínio e os outros endereços.'),
    rows,
    h(
      'div',
      { class: 'row mt4' },
      can('dev') && btn('Salvar', save, 'pri'),
      can('dev') && btn('Outro endereço', suggest, '', { icon: 'plus' }),
      btn('Verificar', () => verify(main.value.trim())),
    ),
    out,
  );
}

function setPassword(a) {
  const user = h('input', { value: a.access_user || 'visita', autocomplete: 'off' }),
    password = h('input', { type: 'password', autocomplete: 'new-password' });
  named({ user, password });
  modal(
    'Senha para abrir ' + a.name,
    h(
      'div',
      {},
      h('p', {}, 'O navegador pede o usuário e a senha antes de mostrar o site.'),
      field('Usuário', user),
      field('Senha', password, '', 'De 8 a 72 caracteres. O painel guarda só um resumo dela, então anote.'),
    ),
    async () => {
      const body = { user: user.value.trim(), password: password.value };
      if (!body.user) return invalid(user, 'Escreva um usuário');
      if (!(await act(() => api('PUT', `/api/apps/${a.id}/access`, body), 'Senha salva'))) return false;
      render();
    },
    'Salvar senha',
  );
}

function accessSection(a) {
  const on = !!a.access_user;
  const remove = async () => {
    if (!(await ask(`Remover a senha? Quem tiver o endereço vai abrir ${a.name} sem se identificar.`))) return;
    if (await act(() => api('PUT', `/api/apps/${a.id}/access`, { user: '' }), 'O site não pede mais senha')) render();
  };
  return section(
    'Senha para abrir o site',
    'Boa para um ambiente de teste que ainda não é para todos.',
    h('p', {}, on ? badge('success', 'pede senha') : badge('skipped', 'aberto'), on && [' Usuário ', h('b', {}, a.access_user)]),
    !a.domain && h('p', { class: 'hint' }, 'A senha é pedida no endereço da aplicação. Cadastre um domínio antes.'),
    on &&
      h(
        'p',
        { class: 'hint' },
        'Vale para os endereços acima. Uma API que usa o cabeçalho Authorization não funciona junto com esta senha.',
      ),
    can('dev') &&
      (a.domain || on) &&
      h(
        'div',
        { class: 'row mt4' },
        btn(on ? 'Trocar a senha' : 'Pedir senha', () => setPassword(a)),
        on && btn('Remover a senha', remove, 'ghost dan'),
      ),
  );
}

function maintenanceSection(a) {
  const on = !!a.maintenance_at,
    text = h(
      'textarea',
      { rows: 2, maxlength: 400, placeholder: 'Estamos fazendo uma melhoria e voltamos em breve.' },
      a.maintenance_text || '',
    );
  named({ text });
  const save = async (turn, done) => {
    if (await act(() => api('PUT', `/api/apps/${a.id}/maintenance`, { on: turn, text: text.value.trim() }), done)) render();
  };
  return section(
    'Modo manutenção',
    'O visitante vê um aviso com a sua marca no lugar do site. A aplicação continua rodando, e você pode publicar normalmente.',
    h('p', {}, on ? [badge('warning', 'ligado'), ' desde ' + when(a.maintenance_at)] : badge('skipped', 'desligado')),
    a.domain
      ? field('Recado para o visitante', text, '', 'Diga quando o site volta, se souber.')
      : h('p', { class: 'hint' }, 'O aviso aparece no endereço da aplicação. Cadastre um domínio antes.'),
    can('dev') &&
      a.domain &&
      h(
        'div',
        { class: 'row mt4' },
        on
          ? [
              btn('Tirar da manutenção', () => save(false, 'O site voltou'), 'pri'),
              btn('Salvar o recado', () => save(true, 'Recado salvo')),
            ]
          : btn('Pôr em manutenção', () => save(true, 'O site está em manutenção')),
      ),
  );
}

/** Sem domínio, a aplicação abre pelo IP da máquina: aqui se escolhe se os outros aparelhos da rede também entram. */
function lanSection(a) {
  const { choice, default: open, panel, on, why } = a.lan;
  const save = async v => {
    if (await act(() => api('PUT', `/api/apps/${a.id}/lan`, { choice: v }), 'Acesso salvo')) render();
  };
  const now = !panel
    ? [
        'O painel ainda não está na rede local, então a aplicação só abre nesta máquina. ',
        h('a', { href: '#/network/dominios' }, 'Abrir em Rede, Domínios'),
      ]
    : why
      ? `Só nesta máquina: ${why}.`
      : on
        ? ['Abre em ', ext(a.url, a.url), ' quando está publicada. Por http:// também responde.']
        : 'Só abre nesta máquina.';
  return section(
    'Rede local',
    'Quem está na mesma rede pode abrir a aplicação pelo IP desta máquina, sem domínio.',
    h('p', { class: 'mt0' }, now),
    can('admin') &&
      segments(
        'Acesso pela rede local',
        [
          ['', `Escolha geral (${open ? 'na rede' : 'só nesta máquina'})`],
          ['1', 'Na rede'],
          ['0', 'Só nesta máquina'],
        ],
        choice,
        save,
      ),
  );
}

export { accessSection, domainSection, lanSection, maintenanceSection };
