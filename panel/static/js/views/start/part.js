/* Guia: o formulário de uma parte do projeto (a única, ou o frontend, o backend…), já preenchido com o que o painel leu. */
import { h } from '../../core/dom.js';
import { named } from '../../core/form.js';
import { secret } from '../../core/secret.js';
import { isClient } from '../../core/state.js';
import { field, sel, toggle } from '../../core/ui.js';

const DB = { postgres: 'PostgreSQL', mysql: 'MySQL', mariadb: 'MariaDB', mongo: 'MongoDB', redis: 'Redis' };
const TYPED = '',
  NEW_DB = 'banco',
  OTHER = 'parte:';

const typedInput = e =>
  e.secret ? secret({ label: e.key, placeholder: 'valor' }) : h('input', { value: e.value, class: 'mono', autocomplete: 'off' });

/** Uma variável: digitar o valor, criar o banco ou usar o endereço de outra parte. `others`: [[pasta, nome]] das outras partes. */
function envRow(e, others) {
  const input = typedInput(e),
    choices = [
      e.database && [NEW_DB, `Criar um banco ${DB[e.database]}`],
      ...(!e.database ? others.map(([path, name]) => [OTHER + path, 'Endereço de ' + name]) : []),
      [TYPED, 'Digitar o valor'],
    ].filter(Boolean);
  if (isClient() || choices.length === 1) {
    const hint = isClient() && e.database ? `Peça um banco ${DB[e.database]} para a equipe da plataforma e cole aqui o endereço.` : '';
    return { row: field(e.key, input, '', hint), read: () => ({ key: e.key, value: input.value.trim(), secret: e.secret }) };
  }
  const source = sel(choices, e.database ? NEW_DB : e.uses ? OTHER + e.uses : TYPED),
    box = h('div', { class: 'mt2' }, input);
  source.setAttribute('aria-label', 'De onde vem ' + e.key);
  source.onchange = () => (box.hidden = source.value !== TYPED);
  source.onchange();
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

/** p: o que o painel leu da pasta; name: nome sugerido. Devolve { name, blocks, setKind(tipo), read() }. */
function partForm(p, name, others = []) {
  const input = h('input', { value: name, autocomplete: 'off' }),
    port = h('input', { type: 'number', value: p.container_port, min: 1, max: 65535 }),
    health = h('input', { value: p.health_path, class: 'mono' }),
    vars = p.env.map(e => envRow(e, others)),
    more = extras(p);
  named({ name: input, container_port: port, health_path: health });
  let kind = p.kind;
  const ports = h(
    'details',
    { class: 'adv', open: !p.port_found && kind !== 'compose', hidden: kind === 'compose' },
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
  return {
    name: input,
    path: p.path,
    nameField: field('Nome da aplicação', input, '', 'Minúsculas, números e hífen.'),
    vars:
      vars.length > 0 &&
      h(
        'div',
        { class: 'form mt3' },
        vars.map(v => v.row),
      ),
    extras: more.rows.length > 0 && h('div', { class: 'mt4' }, more.rows),
    ports,
    setKind: v => {
      kind = v;
      ports.hidden = v === 'compose';
    },
    read: () => ({
      name: input.value.trim(),
      context_dir: p.path || p.context_dir,
      kind,
      container_port: Number(port.value),
      health_path: kind === 'compose' ? '/' : health.value.trim() || '/',
      env: vars.map(v => v.read()).filter(e => e.value || e.database || e.uses),
      ...more.read(),
    }),
  };
}

export { partForm };
