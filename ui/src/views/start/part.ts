/* Guia: o formulário de uma parte do projeto (a única, ou o frontend, o backend…), já preenchido com o que o painel leu. */
import { h } from '../../core/dom';
import { named } from '../../core/form';
import { secret } from '../../core/secret';
import { isClient } from '../../core/state';
import { alertBox, btn, field, sel, segments, toggle } from '../../core/ui';

const DB = { postgres: 'PostgreSQL', mysql: 'MySQL', mariadb: 'MariaDB', mongo: 'MongoDB', redis: 'Redis' };
const TYPED = '',
  NEW_DB = 'banco',
  OTHER = 'parte:';

/** Valor sorteado no navegador: `laravel` segue o formato do APP_KEY, e os outros são 64 letras e números. */
const newKey = kind => {
  const bytes = crypto.getRandomValues(new Uint8Array(32));
  return kind === 'laravel'
    ? 'base64:' + btoa(String.fromCharCode(...bytes))
    : [...bytes].map(b => b.toString(16).padStart(2, '0')).join('');
};

const typedInput = e => {
  if (!e.secret) return h('input', { value: e.value, class: 'mono', autocomplete: 'off', placeholder: 'valor' });
  const box = secret({ label: e.key, placeholder: 'valor' });
  if (e.make) {
    box.value = newKey(e.make);
    box.append(btn('Gerar outra', () => (box.value = newKey(e.make)), 'sm'));
  }
  return box;
};

/** Uma variável: digitar o valor, criar o banco ou usar o endereço de outra parte. `others`: [[pasta, nome]] das outras partes. */
function envRow(e, others) {
  const input = typedInput(e),
    choices = [
      e.database && [NEW_DB, `Criar um banco ${DB[e.database]}`],
      ...(!e.database ? others.map(([path, name]) => [OTHER + path, 'Endereço de ' + name]) : []),
      [TYPED, 'Digitar o valor'],
    ].filter(Boolean);
  if (isClient() || choices.length === 1) {
    const hint = isClient() && e.database ? `Peça um banco ${DB[e.database]} para a equipe da plataforma e cole aqui o endereço.` : e.note;
    return { row: field(e.key, input, '', hint), read: () => ({ key: e.key, value: input.value.trim(), secret: e.secret }) };
  }
  const source = sel(choices, e.database ? NEW_DB : e.uses ? OTHER + e.uses : TYPED),
    box = h('div', { class: 'mt2' }, input);
  source.setAttribute('aria-label', 'De onde vem ' + e.key);
  const show = () => void (box.hidden = source.value !== TYPED);
  source.onchange = show;
  show();
  return {
    row: field(e.key, h('div', {}, source, box)),
    read: () =>
      source.value === NEW_DB
        ? { key: e.key, database: e.database }
        : source.value.startsWith(OTHER)
          ? { key: e.key, uses: source.value.slice(OTHER.length) }
          : { key: e.key, value: input.value.trim(), secret: e.secret },
  };
}

/** O que a pessoa precisa ver fica aberto; o que já serve como veio do projeto fica recolhido. */
function envBlock(rows) {
  const main = rows.filter(x => x.e.main).map(x => x.v.row),
    rest = rows.filter(x => !x.e.main).map(x => x.v.row);
  if (!rows.length) return false;
  if (!main.length || rest.length < 3) return h('div', { class: 'form mt3' }, main, rest);
  return [
    h('div', { class: 'form mt3' }, main),
    h(
      'details',
      { class: 'adv' },
      h('summary', {}, `Outras ${rest.length} variáveis, já com o valor do projeto`),
      h('div', { class: 'form' }, rest),
    ),
  ];
}

/** Banco num arquivo: sem uma pasta guardada, cada publicação apaga os dados. */
function fileDatabase(p) {
  if (!p.file_db) return { node: null, on: () => false };
  if (!p.keeps || isClient())
    return {
      node: alertBox(
        'warn',
        'Este projeto parece guardar dados em um arquivo (SQLite)',
        isClient()
          ? 'O arquivo é apagado a cada publicação. Peça um banco para a equipe da plataforma ou uma pasta guardada para ele.'
          : 'O arquivo é apagado a cada publicação. Depois de publicar, crie um volume em Configurar, Geral, e aponte o projeto para ela; ou use um banco PostgreSQL.',
      ),
      on: () => false,
    };
  const [row, input] = toggle(
    'Guardar o banco entre as publicações',
    `O projeto usa um arquivo (${p.keeps.split('/').pop()}). Desligado, os dados somem a cada publicação. Para muitas pessoas ao mesmo tempo, prefira o PostgreSQL.`,
    true,
  );
  return { node: row, on: () => input.checked };
}

/** Testes, migração e backup que o projeto já tem: vêm ligados, e nenhum teste sugerido impede a primeira publicação. */
function extras(p) {
  if (isClient()) return { rows: [], read: () => ({}) };
  const tests = p.tests.filter(t => !t.opens_app),
    m = p.migration,
    many = tests.length > 1;
  const [testRow, testOn] = tests.length
    ? toggle(
        'Rodar os testes a cada publicação',
        `${tests.map(t => t.name).join(', ')}. ${many ? 'Vão' : 'Vai'} para a aba Testes, onde dá para mudar.`,
        true,
      )
    : [];
  const [blockRow, blockOn] = tests.length ? toggle('Não publicar se um teste falhar', 'Desligado, o painel só avisa.', false) : [];
  const [migRow, migOn] =
    m && m.command
      ? toggle(
          `Atualizar o banco com ${m.tool} antes de publicar`,
          m.own_image
            ? `Roda ${m.command}. Ligue se a imagem do seu Dockerfile tiver essa ferramenta.`
            : `Roda ${m.command} na versão nova.`,
          !m.own_image,
        )
      : [];
  const [backupRow, backupOn] = m
    ? toggle(
        'Copiar o banco antes de publicar',
        m.at_start ? `O projeto atualiza o banco sozinho ao ligar (${m.tool}).` : 'Se a atualização der errado, dá para voltar.',
        true,
      )
    : [];
  if (testOn) testOn.onchange = () => (blockRow.hidden = !testOn.checked);
  return {
    rows: [testRow, blockRow, migRow, backupRow].filter(Boolean),
    read: () => ({
      tests: testOn && testOn.checked ? tests : [],
      block_tests: !!(blockOn && blockOn.checked),
      release_command: migOn && migOn.checked ? m.command : '',
      backup: !!(backupOn && backupOn.checked),
    }),
  };
}

const KIND_SAYS = {
  web: 'Atende pessoas ou outros programas por um endereço.',
  worker: 'Robô, fila ou rotina que fica ligada sem ter uma página para abrir.',
  compose: 'O painel sobe todos os serviços do arquivo.',
};

/** p: o que o painel leu da pasta; name: nome sugerido. Devolve { name, kindField, vars, extras, ports, read() }. */
function partForm(p, name, others = []) {
  const input = h('input', { value: name, autocomplete: 'off' }),
    port = h('input', { type: 'number', value: p.container_port, min: 1, max: 65535 }),
    health = h('input', { value: p.health_path, class: 'mono' }),
    rows = p.env.map(e => ({ e, v: envRow(e, others) })),
    fileDb = fileDatabase(p),
    more = extras(p);
  named({ name: input, container_port: port, health_path: health });
  let kind = p.kind;
  const ports = h(
    'details',
    { class: 'adv', open: !p.port_found && kind === 'web', hidden: kind !== 'web' },
    h('summary', {}, 'Porta e verificação'),
    h(
      'div',
      { class: 'form' },
      field(
        'Porta em que a aplicação escuta',
        port,
        '',
        p.port_found ? 'Encontrada no projeto.' : 'Não achei no projeto. Confira no seu código.',
      ),
      field('Caminho de verificação (health check)', health, '', 'Precisa responder 200 para a versão entrar no ar. A página inicial é /.'),
    ),
  );
  const setKind = v => {
    kind = v;
    ports.hidden = v !== 'web';
    say.textContent = KIND_SAYS[v];
  };
  const say = h('p', { class: 'hint mt2' }, KIND_SAYS[kind]);
  const kinds = [
    ['web', 'Site ou API'],
    !isClient() && ['worker', 'Programa em segundo plano'],
    p.compose && !isClient() && ['compose', 'Tudo do Docker Compose'],
  ].filter(Boolean);
  // só aparece quando há o que escolher: quem já foi reconhecido como site não precisa responder
  const kindField =
    kinds.length > 1 &&
    (p.stack || p.dockerfile) &&
    h('div', { class: 'mt4' }, h('p', { class: 'lbl' }, 'Como o projeto roda'), segments('Como o projeto roda', kinds, kind, setKind), say);
  return {
    name: input,
    path: p.path,
    kindField,
    nameField: field('Nome da aplicação', input, '', 'Minúsculas, números e hífen.'),
    vars: envBlock(rows),
    extras: (fileDb.node || more.rows.length > 0) && h('div', { class: 'mt4' }, fileDb.node, more.rows),
    ports,
    read: () => ({
      name: input.value.trim(),
      context_dir: p.path || p.context_dir,
      kind,
      container_port: Number(port.value),
      health_path: kind !== 'web' ? '/' : health.value.trim() || '/',
      keep: fileDb.on(),
      env: rows.map(x => x.v.read()).filter(e => e.value || e.database || e.uses),
      ...more.read(),
    }),
  };
}

export { partForm };
