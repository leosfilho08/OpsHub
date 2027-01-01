/* Aba Testes: escolher de onde vem um teste novo e o formulário para criar ou mudar um. */
import { act, api } from '../../core/api';
import { fill, h } from '../../core/dom';
import { codeField } from '../../core/editor';
import { icon } from '../../core/icons';
import { go } from '../../core/router';
import { secret } from '../../core/secret';
import { staff } from '../../core/state';
import { badge, btn, empty, field, iconBtn, mark, section, sel, skeleton, toast, toggle } from '../../core/ui';
import { edited } from '../../core/unsaved';
import { scheduleField } from '../ansible/schedule';
import { picks } from '../ansible/target';

// Testes prontos: [nome, o que faz, ícone]
const READY = {
  page: ['Páginas abrem', 'Abre cada endereço e confere se ele responde e mostra o texto esperado.', 'globe'],
  speed: ['Tempo de resposta', 'Faz 20 pedidos seguidos e compara os mais lentos com o seu limite.', 'clock'],
  links: ['Links quebrados', 'Segue os links da própria aplicação e aponta os que não abrem.', 'link'],
  load: ['Várias pessoas ao mesmo tempo', 'Até 20 pessoas usando juntas por até 30 segundos.', 'activity'],
  https: ['HTTPS válido', 'Confere o certificado do domínio e avisa antes de vencer.', 'lock'],
  browser: ['Abrir no navegador', 'Usa um Chromium de verdade e reprova quando há erro de JavaScript.', 'eye'],
};
const WHEN = {
  before: ['Antes de publicar', 'Barrar a publicação se falhar', 'A versão nova não vai ao ar. Desligado, a falha só vira um aviso.'],
  after: ['Depois de publicar', 'Voltar a versão anterior se falhar', 'A troca é desfeita sozinha. Desligado, a falha só vira um aviso.'],
  manual: ['Não rodar nas publicações'],
};
const MEMORY = [
  ['512m', '512 MB'],
  ['1g', '1 GB'],
  ['2g', '2 GB'],
  ['4g', '4 GB'],
];
let preset: Record<string, any> | null = null; // sugestão escolhida na tela anterior, usada uma vez só

const home = a => `#/apps/${a.id}/tests`;
const open = (a, kind, from?) => {
  preset = from || null;
  go(`${home(a)}/novo/${kind}`);
};

const choice = (name, title, text, onclick, tag?) =>
  h(
    'button',
    { type: 'button', class: 'it it-h', onclick },
    h('span', { class: 'logo-box' }, icon(name)),
    h('span', { class: 'grow' }, h('b', {}, title, tag && [' ', badge('info', tag)]), h('span', { class: 'hint block' }, text)),
    icon('next'),
  );

const suggestion = (a, kind, s, extra?) =>
  choice(
    'terminal',
    s.name,
    `${s.dir === '.' ? '' : s.dir + ': '}${s.reason}`,
    () => open(a, kind, { ...s, ...extra }),
    s.opens_app && 'abre a aplicação',
  );

/** Primeira etapa de um teste novo: do repositório, de outro repositório ou pronto. */
function chooseTest(a, d) {
  const found = h('div', { class: 'items' }, skeleton(2));
  api('POST', `/api/apps/${a.id}/tests/found`, {})
    .then(r =>
      fill(
        found,
        r.found.map(s => suggestion(a, 'app', s)),
        choice('edit', 'Escrever o comando', 'Para qualquer ferramenta: você escolhe a imagem e o comando.', () => open(a, 'app')),
      ),
    )
    .catch(e =>
      fill(
        found,
        h('div', { class: 'it' }, mark('warn', e.message)),
        choice('edit', 'Escrever o comando', 'Para qualquer ferramenta: você escolhe a imagem e o comando.', () => open(a, 'app')),
      ),
    );
  return h(
    'div',
    { class: 'sections' },
    h('p', { class: 'mb4' }, h('a', { class: 'ul', href: home(a) }, 'Todos os testes')),
    section('Do repositório desta aplicação', 'Os testes que o código já tem. Você confere o comando antes de salvar.', found),
    section(
      'De outro repositório',
      'Para quando os testes moram separados, como os de ponta a ponta.',
      h(
        'div',
        { class: 'items' },
        choice('branch', 'Usar outro repositório', 'O painel procura os testes no endereço que você informar.', () => open(a, 'git')),
      ),
    ),
    d.has_page &&
      section(
        'Prontos da Opsteira',
        'Não precisam de código: escolha e preencha.',
        h(
          'div',
          { class: 'items' },
          Object.entries(READY).map(([kind, [title, text, name]]) =>
            choice(name, title, text, () => open(a, kind), kind === 'https' && !d.domain && 'precisa de domínio'),
          ),
        ),
      ),
  );
}

/* ------------------------------------------------------------------ campos dos testes prontos: cada um devolve { node, read() } */
function pagesField(config) {
  const rows = h('div', { class: 'stack' });
  const add = (p = { path: '/', text: '' }) => {
    const path = h('input', { value: p.path, class: 'mono', placeholder: '/login', 'aria-label': 'Endereço da página' }),
      text = h('input', { value: p.text || '', placeholder: 'Texto que deve aparecer (opcional)', 'aria-label': 'Texto esperado' });
    const row = h(
      'div',
      { class: 'row page-row' },
      path,
      text,
      iconBtn('trash', 'Tirar esta página', () => rows.children.length > 1 && (row.remove(), edited(rows)), 'sm'),
    );
    row.read = () => ({ path: path.value, text: text.value });
    rows.append(row);
  };
  (config.pages || [{ path: '/', text: '' }]).forEach(add);
  return {
    node: h(
      'div',
      { class: 'fld' },
      h('label', {}, 'Páginas'),
      rows,
      btn('Outra página', () => add(), 'sm ghost mt2', { icon: 'plus' }),
    ),
    read: () => ({ pages: [...rows.children].map((r: any) => r.read()) }),
  };
}

const number = (value, min, max) => h('input', { type: 'number', value, min, max });
function readyFields(kind, c) {
  if (kind === 'page' || kind === 'browser') return pagesField(c);
  if (kind === 'https') {
    const days = number(c.days ?? 14, 1, 90);
    return {
      node: field('Avisar com quantos dias de antecedência', days, '', 'O teste falha quando o certificado vence antes disso.'),
      read: () => ({ days: days.value }),
    };
  }
  const path = h('input', { value: c.path || '/', class: 'mono' }),
    ms = number(c.max_ms ?? (kind === 'load' ? 1500 : 800), 10, 60000),
    max = number(c.max ?? 50, 1, 200),
    users = number(c.users ?? 10, 1, 20),
    seconds = number(c.seconds ?? 10, 3, 30),
    errors = number(c.max_errors ?? 1, 0, 50);
  const shown = {
    speed: [field('Página', path), field('Tempo máximo (ms)', ms, '', 'Vale para 95% dos pedidos.')],
    links: [field('Começar em', path), field('Quantos endereços conferir', max)],
    load: [
      field('Página', path),
      field('Pessoas ao mesmo tempo', users, '', 'Até 20, para não derrubar a aplicação.'),
      field('Por quantos segundos', seconds),
      field('Tempo máximo (ms)', ms, '', 'Vale para 95% dos pedidos.'),
      field('Erros tolerados (%)', errors),
    ],
  }[kind];
  return {
    node: h('div', { class: 'form' }, shown),
    read: () =>
      ({
        speed: { path: path.value, max_ms: ms.value },
        links: { path: path.value, max: max.value },
        load: { path: path.value, users: users.value, seconds: seconds.value, max_ms: ms.value, max_errors: errors.value },
      })[kind],
  };
}

/* ------------------------------------------------------------------ campos de um teste em container */
function codeFields(a, d, t, source) {
  const image = h('input', { value: t.image || '', class: 'mono', placeholder: 'node:22-alpine' }),
    dir = h('input', { value: t.dir || '.', class: 'mono', placeholder: '.' }),
    url = h('input', { value: t.repo_url || '', class: 'mono', placeholder: 'https://github.com/empresa/testes.git' }),
    branch = h('input', { value: t.branch || '', class: 'mono', placeholder: 'main', list: 'test-branches' }),
    token = secret({ saved: t.has_token, placeholder: 'só para repositório privado', label: 'Token de acesso' }),
    names = h('datalist', { id: 'test-branches' }),
    found = h('div', { class: 'mt3', role: 'status' });
  const command = codeField({ value: t.command || '', label: 'Comando do teste', lang: 'shell', height: 110, hint: 'npm ci && npm test' });
  const [opensRow, opens] = toggle(
    'O teste abre a aplicação',
    'Ele recebe o endereço na variável TEST_URL. Ligue para testes de ponta a ponta.',
    t.opens_app,
    { disabled: !d.has_page },
  );
  let keys = t.env_keys || [];
  const use = s => {
    image.value = s.image;
    dir.value = s.dir;
    command.write(s.command);
    opens.checked = s.opens_app && d.has_page;
    opens.dispatchEvent(new Event('change'));
    fill(found, mark('ok', `${s.name}: imagem e comando preenchidos. Confira antes de salvar.`));
  };
  const search = async () => {
    const body: Record<string, any> = { repo_url: url.value.trim(), branch: branch.value.trim(), id: t.id };
    if (token.value) body.token = token.value;
    fill(found, h('span', { class: 'muted' }, 'Procurando testes…'));
    const r = await api('POST', `/api/apps/${a.id}/tests/found`, body).catch(e => ({ error: e.message }));
    if (r.error) return fill(found, mark('bad', r.error));
    branch.value = r.branch;
    fill(
      names,
      r.branches.map(b => h('option', { value: b })),
    );
    fill(
      found,
      r.found.length
        ? h(
            'div',
            { class: 'items' },
            r.found.map(s =>
              choice(
                'terminal',
                s.name,
                `${s.dir === '.' ? '' : s.dir + ': '}${s.reason}`,
                () => use(s),
                s.opens_app && 'abre a aplicação',
              ),
            ),
          )
        : mark('info', 'Não reconheci nenhuma ferramenta de teste. Escreva a imagem e o comando abaixo.'),
    );
  };
  return {
    opens,
    node: [
      source === 'git' &&
        section(
          'Repositório dos testes',
          'O código da aplicação também vai junto, na pasta /app.',
          h('div', { class: 'form' }, h('div', { class: 'full' }, field('Endereço', url)), field('Branch', branch), field('Token', token)),
          names,
          h('div', { class: 'mt3' }, btn('Procurar testes', search, '', { icon: 'search' })),
          found,
        ),
      section(
        'O que rodar',
        'Num container só dele, com uma cópia do código. Nada do que ele grava chega à aplicação.',
        h(
          'div',
          { class: 'form' },
          field('Imagem', image, '', 'Onde o comando roda, com a linguagem já instalada.'),
          field('Pasta', dir, '', 'Ponto é a raiz do repositório.'),
        ),
        h('div', { class: 'fld mt4' }, h('label', {}, 'Comando'), command.node),
        h(
          'p',
          { class: 'hint mt2' },
          'Grave um relatório JUnit em $REPORT_DIR para ver caso a caso. Maven, Gradle, Go e Rust já funcionam sem isso.',
        ),
        h('div', { class: 'mt4' }, opensRow),
        d.test_env &&
          h('p', { class: 'hint mt2' }, 'Com ambiente de teste, um teste que abre a aplicação roda sempre nele, nunca na produção.'),
      ),
      d.variables.length > 0 &&
        section(
          'Variáveis',
          'O teste não recebe nenhuma variável da aplicação, a não ser as que você marcar. Os valores saem escondidos do log.',
          picks(
            d.variables.map(k => [k, k]),
            keys,
            list => (keys = list),
          ),
        ),
    ],
    read: () => ({
      source,
      image: image.value,
      dir: dir.value,
      command: command.read(),
      opens_app: opens.checked,
      env_keys: keys,
      ...(source === 'git' && { repo_url: url.value, branch: branch.value.trim() || 'main', ...(token.value && { token: token.value }) }),
    }),
  };
}

/** Formulário de um teste. `kind`: app, git ou um dos prontos. `old` é o teste que já existe. */
function testForm(a, d, old, kind, remove?) {
  const ready = READY[kind];
  if (!ready && !['app', 'git'].includes(kind))
    return empty(
      'Este tipo de teste não existe',
      'Volte e escolha um da lista.',
      h('a', { class: 'btn', href: home(a) + '/novo' }, 'Escolher'),
    );
  const t = old || { ...preset, blocking: true, minutes: 15, memory: '1g', moment: 'before', enabled: true, config: {} };
  preset = null;
  const name = h('input', { value: t.name || (ready ? ready[0] : ''), maxlength: 60, placeholder: 'Testes da API' });
  const what: any = ready ? readyFields(kind, t.config) : codeFields(a, d, t, kind);
  const minutes = number(t.minutes, 1, 60),
    memory = sel(MEMORY, t.memory),
    when = scheduleField(t.schedule, { label: 'Também rodar em um horário', never: 'Não' });
  const moments = () => {
    const noBefore = !d.candidate && (ready || what.opens.checked); // Compose não tem uma candidata para abrir antes de publicar
    return Object.entries(WHEN).filter(([v]) => v !== 'before' || !noBefore);
  };
  const moment = sel([], ''),
    [stopRow, stop] = toggle(' ', ' ', t.blocking);
  const drawMoment = () => {
    const keep = moment.value || t.moment;
    fill(
      moment,
      moments().map(([v, [label]]) => h('option', { value: v, selected: v === keep }, label)),
    );
    const [, title, hint] = WHEN[moment.value];
    stopRow.hidden = !title;
    if (title) fill(stopRow.lastElementChild!, h('b', {}, title), h('span', { class: 'hint block' }, hint));
  };
  moment.onchange = drawMoment;
  if (what.opens) what.opens.addEventListener('change', drawMoment);
  drawMoment();
  const [lockRow, lock] = toggle('Obrigatório', 'Só administradores mudam, desligam ou removem este teste.', t.locked);
  const save = async run => {
    const body = {
      name: name.value,
      ...(ready ? { source: 'ready', kind, config: what.read() } : what.read()),
      moment: moment.value,
      blocking: stop.checked,
      schedule: when.value(),
      minutes: minutes.value,
      memory: memory.value,
      ...(staff('admin') && { locked: lock.checked }),
    };
    if (when.missing()) return void toast('Escolha o horário do teste, ou marque «Não»', true);
    const r = await act(
      () => api(old ? 'PUT' : 'POST', `/api/apps/${a.id}/tests${old ? '/' + old.id : ''}`, body),
      run ? '' : 'Teste salvo',
    );
    if (!r) return;
    const started = run && (await act(() => api('POST', `/api/apps/${a.id}/tests/${r.id}/run`), 'Teste salvo e iniciado'));
    go(started ? `${home(a)}/resultado/${started.run}` : home(a));
  };
  return h(
    'div',
    { class: 'sections' },
    h(
      'p',
      { class: 'mb2' },
      h('a', { class: 'ul', href: old ? home(a) : home(a) + '/novo' }, old ? 'Todos os testes' : 'Escolher outro tipo'),
    ),
    section(
      old ? 'Mudar o teste' : 'Teste novo',
      ready ? ready[1] : 'Dê um nome que diga o que ele garante.',
      field('Nome', name),
      ready && h('div', { class: 'mt4' }, what.node),
    ),
    !ready && what.node,
    section(
      'Quando rodar',
      'Você também pode rodar a qualquer hora pelo botão.',
      field('Nas publicações', moment),
      h('div', { class: 'mt3' }, stopRow),
      h('div', { class: 'mt4' }, when.node),
    ),
    (!ready || kind === 'browser') &&
      section(
        'Limites',
        'Passou do limite, o teste é interrompido e conta como falha.',
        h('div', { class: 'form' }, field('Tempo máximo (minutos)', minutes), field('Memória', memory)),
      ),
    staff('admin') && section('Proteção', '', lockRow),
    h(
      'div',
      { class: 'savebar' },
      remove && btn('Remover', remove, 'dan'),
      h('span', { class: 'grow' }),
      btn('Salvar', () => save(false)),
      btn('Salvar e rodar', () => save(true), 'pri', { icon: 'play' }),
    ),
  );
}

export { chooseTest, testForm };
