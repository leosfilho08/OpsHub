/* Aba Ambientes: a versão no teste, a versão na produção, o que muda entre as duas e os ajustes da cópia de teste. */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { named } from '../../core/form';
import { APP_STATE, ago, count, sha7 } from '../../core/format';
import { icon } from '../../core/icons';
import { render } from '../../core/router';
import { EXTRA, can, isClient, staff } from '../../core/state';
import { alertBox, ask, badge, btn, empty, ext, field, item, mark, menuBtn, section, sel, toast, toggle } from '../../core/ui';
import { accessSection } from './domains';
import { changesList, promote, publish } from './publish';

const DB = [
  ['', 'Não criar banco'],
  ['postgres', 'PostgreSQL novo e vazio'],
  ['mysql', 'MySQL novo e vazio'],
  ['mariadb', 'MariaDB novo e vazio'],
  ['mongo', 'MongoDB novo e vazio'],
  ['redis', 'Redis novo'],
];
const RESULT = { success: ['ok', 'passaram'], warning: ['warn', 'com avisos'], failed: ['bad', 'falharam'] };
const result = (name, st) => mark((RESULT[st] || ['info'])[0], `${name}: ${(RESULT[st] || [0, 'não rodaram'])[1]}`);

/** Um ambiente: situação, versão no ar e o que dá para fazer nele. */
function envCard(title, e, note, ...actions) {
  const v = e.current,
    url = v && e.kind === 'web' && (e.domain_url || e.url);
  return h(
    'section',
    { class: 'card env' },
    h('div', { class: 'env-top' }, h('h2', {}, title), badge(APP_STATE[e.state][0], APP_STATE[e.state][1])),
    v
      ? h(
          'div',
          { class: 'env-version' },
          h('b', {}, v.commit_msg || 'sem mensagem'),
          h(
            'div',
            { class: 'hint' },
            h('span', { class: 'mono' }, sha7(v.commit_sha)),
            v.commit_author && ` · ${v.commit_author}`,
            ` · ${ago(v.finished_at)}`,
          ),
        )
      : h('p', { class: 'muted' }, 'Nada publicado ainda.'),
    v && h('div', { class: 'env-marks' }, result('Testes', v.tests), result('Segurança', v.security)),
    h(
      'div',
      { class: 'env-facts hint' },
      h('span', { class: 'mark' }, icon('branch'), e.branch),
      url && ext(url, url.replace(/^https?:\/\//, '')),
    ),
    note,
    h('div', { class: 'env-foot' }, actions),
  );
}

const inputs = (s, dis?) =>
  named({
    branch: h('input', { value: s.branch, class: 'mono', disabled: dis }),
    domain: h('input', { value: s.domain || '', placeholder: 'teste.empresa.com.br', disabled: dis }),
    memory: h('input', { value: s.memory, disabled: dis }),
    cpus: h('input', { value: s.cpus, disabled: dis }),
  });
const values = f => Object.fromEntries(Object.entries(f).map(([k, i]: [string, any]) => [k, i.value.trim()]));
const fields = f => [
  field('Branch', f.branch, '', 'A mesma da produção, ou outra só para testar, como develop.'),
  field('Endereço', f.domain, '', 'Vazio usa uma porta local. O endereço precisa apontar para este servidor.'),
  field('Memória', f.memory),
  field('CPUs', f.cpus),
];

function createForm(a, d) {
  const f = inputs(d.suggested),
    db = sel(DB, d.suggested.db),
    [copyRow, copy] = toggle('Copiar as variáveis da produção', 'As que apontam para um banco ficam de fora.', true);
  const create = async () => {
    const r = await act(
      () => api('POST', `/api/apps/${a.id}/environments/test`, { ...values(f), db: db.value, copy_env: copy.checked }),
      'Ambiente de teste criado',
    );
    if (!r) return;
    if (r.skipped.length) toast('Não copiadas, porque apontam para a produção: ' + r.skipped.join(', '));
    render();
  };
  return h(
    'div',
    { class: 'sections' },
    section(
      'Criar o ambiente de teste',
      'Uma cópia desta aplicação, com endereço e dados próprios. Os pushes passam a publicar nela, e você leva para a produção a versão que aprovar.',
      h('div', { class: 'form' }, fields(f)),
    ),
    section(
      'Dados',
      'O teste nunca usa o banco nem os arquivos da produção.',
      field('Banco próprio', db),
      copyRow,
      h(
        'p',
        { class: 'hint mt3' },
        'Confira depois as chaves de pagamento e de e-mail: copiadas, elas fazem cobranças e envios de verdade.',
      ),
    ),
    h(
      'div',
      { class: 'savebar' },
      h('span', { class: 'hint grow' }, 'A produção continua como está.'),
      btn('Criar e publicar no teste', create, 'pri', { 'data-save': true }),
    ),
  );
}

function settings(a, d) {
  const dis = !staff('dev'),
    f = inputs(d.test, dis),
    [gateRow, gate] = toggle(
      'Só publicar em produção o que passou pelo teste',
      'Um administrador ainda pode publicar direto numa urgência.',
      d.gate,
      {
        disabled: !staff('admin'),
      },
    );
  const save = async () => {
    if (await act(() => api('PATCH', `/api/apps/${a.id}/environments/test`, { ...values(f), gate: gate.checked }), 'Salvo')) render();
  };
  const remove = async () => {
    const also = d.test.database ? ` O banco ${d.test.database} também sai, e os dados dele continuam guardados no Docker.` : '';
    if (!(await ask(`Remover o ambiente de teste?${also} A produção não muda e volta a receber os pushes.`))) return;
    if (await act(() => api('DELETE', `/api/apps/${a.id}/environments/test`), 'Ambiente de teste removido')) render();
  };
  return h(
    'div',
    { class: 'sections mt6' },
    section(
      'Regra de publicação',
      'As etapas do teste são sempre as da produção. Aprovação, backup e troca gradual só valem na produção.',
      gateRow,
    ),
    section(
      'Ajustes do teste',
      'Valem a partir da próxima publicação no teste.',
      h('div', { class: 'form' }, fields(f)),
      d.test.database &&
        h(
          'p',
          { class: 'hint mt3' },
          'Banco próprio: ',
          isClient() ? d.test.database : h('a', { class: 'ul', href: '#/databases' }, d.test.database),
          '.',
        ),
    ),
    !dis && accessSection(d.test),
    !dis &&
      h(
        'div',
        { class: 'savebar' },
        staff('admin') && btn('Remover o teste', remove, 'dan'),
        h('span', { class: 'grow' }),
        btn('Salvar', save, 'pri'),
      ),
  );
}

/** Variáveis que existem em um ambiente só: a causa mais comum de "no teste funcionava". */
function varsNote(a, d) {
  const { only_test: test, only_production: prod } = d.vars;
  if (!test.length && !prod.length) return null;
  const line = (text, list, id, where) =>
    list.length > 0 &&
    h(
      'p',
      {},
      text + ' ',
      list.map((k, i) => [i ? ', ' : '', h('code', {}, k)]),
      '. ',
      h('a', { class: 'ul', href: `#/apps/${id}/env` }, where),
    );
  return section(
    'Variáveis diferentes',
    'Confira se a diferença é de propósito.',
    line('Só no teste:', test, a.id, 'Abrir variáveis da produção'),
    line('Só na produção:', prod, d.test.id, 'Abrir variáveis do teste'),
  );
}

EXTRA.handlers.environments = async a => {
  const d = await api('GET', `/api/apps/${a.id}/environments`),
    t = d.test,
    p = d.production;
  if (!t) {
    if (!d.available) return { node: empty('Sem ambiente de teste', d.reason) };
    return {
      node: staff('dev')
        ? createForm(a, d)
        : empty('Sem ambiente de teste', 'A equipe da plataforma pode criar uma cópia para testar cada versão antes da produção.'),
    };
  }
  const plan = d.plan,
    same = plan.done,
    ready = !!t.current && !same,
    n = plan.changes.length;
  const blocked = plan.checks.find(c => c.level === 'fail');
  const testCard = envCard(
    'Teste',
    t,
    null,
    can('dev') && btn('Publicar no teste', () => publish(a, t.id), ready ? '' : 'pri', { disabled: t.running_pipeline, icon: 'play' }),
    menuBtn(
      'Ver',
      item('#/apps', 'Página do teste', null, { href: `#/apps/${t.id}` }),
      item('logs', 'Logs do teste', null, { href: `#/apps/${t.id}/logs` }),
      item('key', 'Variáveis do teste', null, { href: `#/apps/${t.id}/env` }),
    ),
  );
  const prodCard = envCard(
    'Produção',
    p,
    same
      ? mark('ok', 'Mesma versão do teste')
      : ready && mark('info', n ? count(n, 'mudança esperando', 'mudanças esperando') : 'Há uma versão testada esperando'),
    can('dev') && ready && btn('Promover para a produção', () => promote(d.app_id), 'pri', { disabled: p.running_pipeline }),
    ready && blocked && h('span', { class: 'hint' }, blocked.title),
  );
  return {
    node: h(
      'div',
      {},
      h('div', { class: 'envs' }, testCard, h('span', { class: 'env-arrow', 'aria-hidden': 'true' }, icon('arrow')), prodCard),
      n > 0 && h('div', { class: 'mt6' }, h('h2', {}, 'O que vai para a produção'), changesList(plan.changes)),
      h('div', { class: 'sections mt6' }, varsNote(a, d)),
      settings(a, d),
    ),
    poll: t.running_pipeline || p.running_pipeline,
  };
};

/** Aviso no alto da página do ambiente de teste: de quem é a cópia e o próximo passo. */
export const testBanner = (_a, parent) =>
  h(
    'div',
    { class: 'mb4' },
    alertBox(
      'info',
      `Ambiente de teste de ${parent.name}`,
      parent.test_env.waiting
        ? 'Confira esta versão. Se estiver boa, leve a mesma imagem para a produção.'
        : 'A produção já está nesta versão.',
      parent.test_env.waiting && can('dev') && btn('Promover para a produção', () => promote(parent.id), 'sm'),
      h('a', { class: 'btn sm', href: `#/apps/${parent.id}/environments` }, 'Ver ambientes'),
    ),
  );
