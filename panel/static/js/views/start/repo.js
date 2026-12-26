/* Guia, etapa Conferir: a pessoa escolhe o repositório (ou cola o endereço), o servidor lê o projeto e a tela já vem preenchida. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { invalid, named } from '../../core/form.js';
import { go } from '../../core/router.js';
import { secret } from '../../core/secret.js';
import { can, isClient } from '../../core/state.js';
import { alertBox, btn, field, sel, segments, skeleton, toast } from '../../core/ui.js';
import { partForm } from './part.js';
import { repoPicker } from './repos.js';

const LANGUAGES = '#/pipeline/linguagens';

const found = r =>
  r.stack
    ? alertBox('ok', 'Projeto reconhecido: ' + r.stack.name, `Pelo arquivo ${r.stack.reason}. O painel monta a imagem sozinho.`)
    : r.dockerfile
      ? alertBox('ok', 'O projeto já tem um Dockerfile', 'O painel usa ele para montar a aplicação.')
      : alertBox('ok', 'O projeto usa Docker Compose', 'O painel sobe todos os serviços do arquivo.');

const unknown = r =>
  r.why_not
    ? alertBox('warn', r.why_not.title, r.why_not.text)
    : alertBox(
        'warn',
        'Não reconheci a tecnologia deste projeto',
        can('admin')
          ? 'Confira a branch. Se a linguagem é nova para o painel, cadastre-a uma vez e ela passa a valer para todas as aplicações. Um Dockerfile no repositório também resolve.'
          : 'Confira a branch ou acrescente um Dockerfile ao repositório. Um administrador também pode cadastrar a linguagem no painel.',
        !isClient() && h('a', { class: 'btn sm', href: LANGUAGES }, can('admin') ? 'Cadastrar a linguagem' : 'Ver as linguagens'),
      );

const partName = (base, path) =>
  `${base.slice(0, 26)}-${path.split('/').pop()}`
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 40);

const nameOf = p => (p.stack ? p.stack.name : p.dockerfile ? 'Dockerfile' : 'Docker Compose');

function repoStep(page) {
  const url = h('input', {
      placeholder: 'https://github.com/sua-conta/seu-projeto',
      inputmode: 'url',
      autocomplete: 'off',
    }),
    token = secret({ placeholder: 'opcional', label: 'Token de acesso' }),
    tokenBox = h(
      'details',
      { class: 'adv' },
      h('summary', {}, 'O repositório é privado'),
      field(
        'Token de acesso',
        token,
        '',
        'No GitHub: Settings, Developer settings, Fine-grained tokens, com leitura em Contents. Fica cifrado no painel.',
      ),
    ),
    out = h('div', { class: 'mt5', role: 'status' });
  named({ repo_url: url });
  let created = null; // aplicação de organização já criada: se uma etapa seguinte falhar, tentar de novo não cria outra

  const readBtn = btn('Ler o projeto', () => read(), 'pri');
  const picker = repoPicker(r => {
    url.value = r.url;
    read({ branch: r.branch });
    out.scrollIntoView({ block: 'nearest' });
  });
  const read = async (choice = {}) => {
    if (!url.value.trim()) {
      return invalid(url, 'Cole o endereço do repositório');
    }
    fill(out, skeleton(4));
    try {
      const r = await api('POST', '/api/repo/inspect', { repo_url: url.value, git_token: token.value, ...choice });
      url.value = r.repo_url;
      tokenBox.hidden = !token.value && picker.covers(r.repo_url);
      fill(out, r.found || !r.parts.length ? form(r) : project(r));
      readBtn.classList.toggle('pri', !r.found && !r.parts.length); // o botão principal passa a ser Publicar
    } catch (e) {
      tokenBox.hidden = false;
      if (e.data && e.data.kind === 'auth') tokenBox.open = true;
      fill(out, alertBox('bad', 'Não foi possível ler o repositório', e.message));
    }
  };

  const wherePicker = r => {
    const branch = sel(
        r.branches.map(b => [b, b]),
        r.branch,
      ),
      folder = sel([['.', 'Raiz do repositório'], ...r.folders.map(f => [f.path, `${f.path} (${f.name})`])], r.context_dir);
    branch.onchange = () => read({ branch: branch.value });
    folder.onchange = () => read({ branch: r.branch, context_dir: folder.value });
    return h(
      'div',
      { class: 'form mt4' },
      field('Branch', branch),
      (r.folders.length > 0 || r.context_dir !== '.') && field('Pasta do projeto', folder),
    );
  };

  const source = r => ({ repo_url: r.repo_url, branch: r.branch, git_token: token.value });

  // Quem é de uma organização cadastra só a aplicação; o resto é com a equipe da plataforma
  const publishForOrg = async (r, part) => {
    const { name, context_dir, container_port, health_path, env } = part.read(),
      body = { name, context_dir, container_port, health_path, dockerfile: 'Dockerfile', ...source(r) };
    if (!created) {
      const app = await act(() => api('POST', '/api/org/apps', body));
      if (!app) return;
      created = app.id;
      part.name.disabled = true;
    } else if (!(await act(() => api('PATCH', '/api/apps/' + created, body)))) return;
    if (env.length && !(await act(() => api('PUT', `/api/apps/${created}/env`, { set: env })))) return;
    if (await act(() => api('POST', `/api/apps/${created}/deploy`))) go('#/start/app/' + created);
  };

  const publish = async (r, parts, tag = '') => {
    const names = Object.fromEntries(parts.map(p => [p.path, p.name.value.trim()])),
      nameless = parts.find(p => !p.name.value.trim());
    if (nameless) {
      return invalid(nameless.name, 'Dê um nome para a aplicação');
    }
    if (isClient()) return publishForOrg(r, parts[0]);
    const body = parts
      .map(p => p.read())
      .map(p => ({
        ...p,
        env: p.env.map(e => (e.uses ? { ...e, uses: names[e.uses] || e.uses } : e)),
      }));
    const done = await act(() => api('POST', '/api/projects', { ...source(r), tag, parts: body }));
    if (!done) return;
    done.notes.forEach(n => toast(n));
    go(done.apps.length > 1 ? '#/start/projeto/' + done.apps.map(a => a.id).join('-') : '#/start/app/' + done.apps[0].id);
  };

  const form = r => {
    if (!r.found) return [unknown(r), wherePicker(r)];
    const part = partForm(r, r.name);
    return [
      found(r),
      h('div', { class: 'mt4' }, part.nameField),
      wherePicker(r),
      r.compose &&
        r.kind === 'web' &&
        !isClient() &&
        h(
          'div',
          { class: 'mt4' },
          segments(
            'Como o projeto roda',
            [
              ['web', 'Só a aplicação'],
              ['compose', 'Tudo do Docker Compose'],
            ],
            r.kind,
            part.setKind,
          ),
        ),
      part.vars &&
        h(
          'div',
          { class: 'mt6' },
          h('h2', {}, 'Variáveis que o projeto pede'),
          h('p', { class: 'hint' }, 'Vieram do projeto. O que ficar vazio não é cadastrado; dá para preencher depois.'),
          part.vars,
        ),
      part.extras,
      part.ports,
      h(
        'div',
        { class: 'row mt5' },
        btn('Publicar', () => publish(r, [part]), 'pri'),
      ),
    ];
  };

  // Vários projetos no mesmo repositório: publica o que estiver marcado, já com o endereço de um no outro
  const project = r => {
    if (isClient())
      return [
        alertBox(
          'info',
          'Há mais de um projeto neste repositório',
          'Escolha a pasta que você quer publicar. Depois dá para publicar as outras.',
        ),
        wherePicker(r),
      ];
    const suggested = Object.fromEntries(r.parts.map(p => [p.path, partName(r.name, p.path)])),
      parts = r.parts.map(p =>
        partForm(
          p,
          suggested[p.path],
          r.parts.filter(o => o !== p).map(o => [o.path, suggested[o.path]]),
        ),
      ),
      marks = r.parts.map(p => h('input', { type: 'checkbox', checked: true, 'aria-label': 'Publicar ' + p.path }));
    const chosen = () => parts.filter((_, i) => marks[i].checked);
    const send = btn(
      'Publicar tudo',
      () => {
        const list = chosen(),
          gone = new Set(parts.filter(p => !list.includes(p)).map(p => p.path));
        const lost = list.flatMap(p => p.read().env).find(e => gone.has(e.uses));
        if (lost) return toast(`${lost.key} usa o endereço de uma parte desmarcada. Marque a parte ou digite o valor.`, true);
        return publish(r, list, r.name);
      },
      'pri',
    );
    const paint = () => {
      const n = chosen().length;
      send.disabled = !n;
      send.textContent = n === parts.length ? 'Publicar tudo' : n === 1 ? 'Publicar 1 parte' : `Publicar ${n} partes`;
    };
    marks.forEach(m => (m.onchange = paint));
    return [
      alertBox(
        'ok',
        `Achei ${r.parts.length} projetos neste repositório`,
        'Cada um vira uma aplicação, com a mesma etiqueta. Desmarque o que não quiser publicar agora.',
      ),
      wherePicker(r),
      parts.map((p, i) =>
        h(
          'section',
          { class: 'card mt4' },
          h(
            'div',
            { class: 'row' },
            h('label', { class: 'opt' }, marks[i], h('b', {}, r.parts[i].path)),
            h('span', { class: 'muted' }, nameOf(r.parts[i])),
          ),
          h('div', { class: 'mt3' }, p.nameField),
          p.vars && h('details', { class: 'adv', open: true }, h('summary', {}, 'Variáveis'), p.vars),
          p.extras,
          p.ports,
        ),
      ),
      h('div', { class: 'row mt5' }, send),
      h('p', { class: 'hint mt3' }, 'As publicações saem duas de cada vez, para não pesar no servidor.'),
    ];
  };

  url.onkeydown = e => {
    if (e.key === 'Enter') read();
  };
  return page(
    1,
    'Usar o meu repositório',
    'O painel só lê o código. Nada muda no seu repositório.',
    picker.node,
    field('Endereço do repositório', url, '', 'Pode colar o endereço da página do projeto no navegador.'),
    tokenBox,
    h('div', { class: 'row mt4' }, readBtn, h('a', { class: 'btn ghost', href: '#/start' }, 'Voltar')),
    out,
  );
}

export { repoStep };
