/* Guia, etapa Conferir: a pessoa cola o endereço, o servidor lê o projeto e a tela já vem preenchida. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { go } from '../../core/router.js';
import { secret } from '../../core/secret.js';
import { isClient, staff } from '../../core/state.js';
import { alertBox, btn, field, sel, segments, skeleton, toast, toggle } from '../../core/ui.js';

const DB = { postgres: 'PostgreSQL', mysql: 'MySQL', mariadb: 'MariaDB', mongo: 'MongoDB', redis: 'Redis' };

const found = r =>
  r.stack
    ? alertBox('ok', 'Projeto reconhecido: ' + r.stack.name, `Pelo arquivo ${r.stack.reason}. O painel monta a imagem sozinho.`)
    : r.dockerfile
      ? alertBox('ok', 'O projeto já tem um Dockerfile', 'O painel usa ele para montar a aplicação.')
      : alertBox('ok', 'O projeto usa Docker Compose', 'O painel sobe todos os serviços do arquivo.');

const unknown = r =>
  r.folders.length
    ? alertBox(
        'info',
        'Há mais de um projeto neste repositório',
        'Escolha abaixo a pasta que você quer publicar. Depois dá para publicar as outras.',
      )
    : alertBox(
        'warn',
        'Não reconheci a tecnologia deste projeto',
        'O painel reconhece Node.js, Python, Java, Go, sites em HTML, Dockerfile e Docker Compose. Confira a branch ou acrescente um Dockerfile ao repositório.',
      );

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
  let created = null; // aplicação já criada: se uma etapa seguinte falhar, tentar de novo não cria outra

  const readBtn = btn('Ler o projeto', () => read(), 'pri');
  const read = async (choice = {}) => {
    if (!url.value.trim()) {
      toast('Cole o endereço do repositório', true);
      return url.focus();
    }
    fill(out, skeleton(4));
    try {
      const r = await api('POST', '/api/repo/inspect', { repo_url: url.value, git_token: token.value, ...choice });
      url.value = r.repo_url;
      fill(out, form(r));
      readBtn.classList.toggle('pri', !r.found); // o botão principal passa a ser Publicar
    } catch (e) {
      if (e.data && e.data.kind === 'auth') tokenBox.open = true;
      fill(out, alertBox('bad', 'Não foi possível ler o repositório', e.message));
    }
  };

  const form = r => {
    const name = h('input', { value: r.name, autocomplete: 'off' }),
      port = h('input', { type: 'number', value: r.container_port, min: 1, max: 65535 }),
      health = h('input', { value: r.health_path, class: 'mono' }),
      branch = sel(
        r.branches.map(b => [b, b]),
        r.branch,
      ),
      folder = sel([['.', 'Raiz do repositório'], ...r.folders.map(f => [f.path, `${f.path} (${f.name})`])], r.context_dir);
    branch.onchange = () => read({ branch: branch.value });
    folder.onchange = () => read({ branch: r.branch, context_dir: folder.value });
    const where = h(
      'div',
      { class: 'form mt4' },
      field('Branch', branch),
      (r.folders.length > 0 || r.context_dir !== '.') && field('Pasta do projeto', folder),
    );
    if (!r.found) return [unknown(r), where];

    let kind = r.kind;
    const ports = h(
      'details',
      { class: 'adv', open: !r.port_found && kind !== 'compose', hidden: kind === 'compose' },
      h('summary', {}, 'Porta e verificação'),
      h(
        'div',
        { class: 'form' },
        field(
          'Porta em que a aplicação escuta',
          port,
          '',
          r.port_found ? 'Encontrada no projeto.' : 'Não achei no projeto. Confira no seu código.',
        ),
        field(
          'Caminho de verificação (health check)',
          health,
          '',
          'Precisa responder 200 para a versão entrar no ar. A página inicial é /.',
        ),
      ),
    );
    // Variáveis que o projeto declara no .env.example
    const db = !isClient() && staff('dev') && r.env.find(e => e.database),
      [dbRow, dbOn] = db
        ? toggle(`Criar um banco ${DB[db.database]} para esta aplicação`, `O painel cria o banco e preenche ${db.key}.`, true)
        : [];
    const vars = r.env.map(e => {
      const input = e.secret
        ? secret({ label: e.key, placeholder: 'valor' })
        : h('input', { value: e.value, class: 'mono', autocomplete: 'off' });
      const hint = isClient() && e.database ? `Peça um banco ${DB[e.database]} para a equipe da plataforma e cole aqui o endereço.` : '';
      return { ...e, input, row: field(e.key, input, '', hint) };
    });
    const paintDb = () => vars.forEach(v => (v.row.hidden = !!(db && v.key === db.key && dbOn.checked)));
    if (db) dbOn.onchange = paintDb;
    paintDb();
    const [testRow, testOn] = r.test
      ? toggle('Rodar os testes antes de publicar', `Com ${r.test.command}. Se falharem, nada é publicado.`, false)
      : [];

    const publish = async () => {
      const body = {
        name: name.value.trim(),
        repo_url: r.repo_url,
        branch: r.branch,
        git_token: token.value,
        context_dir: r.context_dir,
        dockerfile: 'Dockerfile',
        container_port: Number(port.value),
        health_path: kind === 'compose' ? '/' : health.value.trim() || '/',
        ...(!isClient() && { kind, ...(testOn && testOn.checked && { test_image: r.test.image, test_command: r.test.command }) }),
      };
      if (!body.name) {
        toast('Dê um nome para a aplicação', true);
        return name.focus();
      }
      if (!created) {
        const app = await act(() => api('POST', isClient() ? '/api/org/apps' : '/api/apps', body));
        if (!app) return;
        created = { id: app.id };
        name.disabled = true;
      } else if (!(await act(() => api('PATCH', '/api/apps/' + created.id, body)))) return;
      if (db && dbOn.checked && !created.db) {
        const base = (body.name + '-db').slice(0, 40).replace(/-+$/, '');
        const d = await act(() => api('POST', '/api/databases', { name: base, engine: db.database }));
        if (!d) return;
        if (!(await act(() => api('POST', `/api/apps/${created.id}/databases`, { database_id: d.id, env_name: db.key })))) return;
        created.db = d.id;
      }
      const set = vars
        .filter(v => !v.row.hidden && v.input.value.trim())
        .map(v => ({ key: v.key, value: v.input.value.trim(), secret: v.secret }));
      if (set.length && !(await act(() => api('PUT', `/api/apps/${created.id}/env`, { set })))) return;
      if (await act(() => api('POST', `/api/apps/${created.id}/deploy`))) go('#/start/app/' + created.id);
    };

    return [
      found(r),
      h('div', { class: 'mt4' }, field('Nome da aplicação', name, '', 'Minúsculas, números e hífen.')),
      where,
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
            kind,
            v => {
              kind = v;
              ports.hidden = v === 'compose';
            },
          ),
        ),
      vars.length > 0 &&
        h(
          'div',
          { class: 'mt6' },
          h('h2', {}, 'Variáveis que o projeto pede'),
          h('p', { class: 'hint' }, 'Vieram do .env.example. O que ficar vazio não é cadastrado; dá para preencher depois.'),
          dbRow,
          h(
            'div',
            { class: 'form mt3' },
            vars.map(v => v.row),
          ),
        ),
      testRow && h('div', { class: 'mt5' }, testRow),
      ports,
      h('div', { class: 'row mt5' }, btn('Publicar', publish, 'pri')),
    ];
  };

  url.onkeydown = e => {
    if (e.key === 'Enter') read();
  };
  return page(
    1,
    'Usar o meu repositório',
    'O painel só lê o código. Nada muda no seu repositório.',
    field('Endereço do repositório', url, '', 'Pode colar o endereço da página do projeto no navegador.'),
    tokenBox,
    h('div', { class: 'row mt4' }, readBtn, h('a', { class: 'btn ghost', href: '#/start' }, 'Voltar')),
    out,
  );
}

export { repoStep };
