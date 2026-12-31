/* Trilha de auditoria: busca, exportação e tempo de guarda. */
import { act, api, download } from '../core/api';
import { fill, h } from '../core/dom';
import { invalid } from '../core/form';
import { when } from '../core/format';
import { icon } from '../core/icons';
import { actionName, codesLike } from './audit-names';
import { ask, btn, decorateTables, empty, field, head, item, menuBtn, modal, sel } from '../core/ui';

// no celular a lista vem aos poucos: cada registro ocupa várias linhas
const PHONE = matchMedia('(max-width: 900px)');
const pageSize = () => (PHONE.matches ? 30 : 200);

const PERIODS = [
  ['', 'Todo o período'],
  ['1', 'Últimas 24 horas'],
  ['7', 'Últimos 7 dias'],
  ['30', 'Últimos 30 dias'],
  ['90', 'Últimos 90 dias'],
  ['custom', 'Escolher as datas'],
];

const KEEP = [
  [0, 'Guardar tudo'],
  [90, '90 dias'],
  [180, '6 meses'],
  [365, '1 ano'],
  [730, '2 anos'],
  [1825, '5 anos'],
];

const AREAS = {
  acao: 'Correções assistidas',
  app: 'Aplicações',
  armazenamento: 'Armazenamento',
  auditoria: 'Auditoria',
  backup: 'Backups',
  banco: 'Bancos de dados',
  catalogo: 'Catálogo',
  cliente: 'Clientes (antigo)',
  cofre: 'Cofres',
  convite: 'Convites',
  deploy: 'Publicações',
  env: 'Variáveis',
  grupo_env: 'Grupos de variáveis',
  ia: 'Assistente de IA',
  infra: 'Infraestrutura',
  login: 'Entradas no painel',
  marca: 'Marca',
  migracao: 'Migração',
  organizacao: 'Organizações',
  notificacao: 'Avisos',
  notificacoes: 'Avisos (configuração)',
  painel: 'Painel',
  politica_senha: 'Política de senhas',
  seguranca: 'Segurança',
  senha: 'Senhas',
  servico: 'Serviços',
  servidor: 'Servidores',
  sessao: 'Sessões',
  usuario: 'Usuários',
};

const areaName = a => AREAS[a] || a.charAt(0).toUpperCase() + a.slice(1).replace(/_/g, ' ');
const plural = n => n.toLocaleString('pt-BR') + (n === 1 ? ' registro' : ' registros');
const keepName = d => (KEEP.find(([v]) => v === d) || [d, d + ' dias'])[1];
// Meia-noite do dia escolhido, no horário de quem está usando (e não em UTC).
const dayStart = (value, plusDays = 0) => {
  const d = new Date(value + 'T00:00:00');
  d.setDate(d.getDate() + plusDays);
  return d.getTime() / 1000;
};

/** No celular cada registro ocupa duas linhas; o detalhe e o IP abrem no botão ao lado. */
const openBtn = r => {
  const b = h(
    'button',
    {
      type: 'button',
      class: 'btn icon ghost',
      'aria-expanded': 'false',
      'aria-label': `Detalhes: ${actionName(r.action)}, ${when(r.ts)}`,
      onclick: () => b.setAttribute('aria-expanded', String(b.closest('tr')!.classList.toggle('open'))),
    },
    icon('down'),
  );
  return b;
};

const row = r =>
  h(
    'tr',
    {},
    h('td', { class: 'muted nowrap' }, when(r.ts)),
    h('td', {}, r.user),
    h('td', { title: 'Código: ' + r.action }, actionName(r.action)),
    h('td', {}, r.about || (r.target || '').replace('↔', ' e ')),
    h('td', { class: 'muted' + (r.detail ? '' : ' aud-0') }, r.detail),
    h('td', { class: 'muted' + (r.ip ? '' : ' aud-0') }, r.ip),
    h('td', { class: 'phone-only aud-b' }, (r.detail || r.ip) && openBtn(r)),
  );

function editRetention(info, onSaved) {
  const options = KEEP.some(([v]) => v === info.retention_days) ? KEEP : [...KEEP, [info.retention_days, keepName(info.retention_days)]];
  const days = sel(options, info.retention_days);
  modal(
    'Por quanto tempo guardar',
    h(
      'div',
      {},
      field('Guardar os registros por', days),
      h(
        'p',
        { class: 'muted' },
        'Com um prazo escolhido, o que passar dele é apagado sozinho. Os backups do painel feitos antes continuam com os registros antigos.',
      ),
    ),
    async () => {
      const plan = await act(() => api('GET', '/api/audit/retention?days=' + days.value));
      if (!plan) return false;
      const n = plan.would_delete;
      const warning = `Isso apaga ${plural(n)} agora, e não dá para desfazer. Se precisar deles, cancele e exporte antes. Continuar?`;
      if (n && !(await ask(warning))) return false;
      if (!(await act(() => api('PUT', '/api/audit/retention', { days: plan.days, confirm: n > 0 }), 'Tempo de guarda salvo')))
        return false;
      onSaved();
    },
    'Salvar',
  );
}

async function viewAudit() {
  let info = await api('GET', '/api/audit/info');
  let rows: any[] = [];
  const q = h('input', { type: 'search', placeholder: 'Pessoa, o que fez, aplicação ou IP' });
  const period = sel(PERIODS, '');
  const user = sel([['', 'Todos'], ...info.users.map(u => [u, u])], '');
  const area = sel([['', 'Todos'], ...info.areas.map(a => [a, areaName(a)]).sort((a, b) => a[1].localeCompare(b[1], 'pt-BR'))], '');
  const from = h('input', { type: 'date' }),
    to = h('input', { type: 'date' });
  const dates = h('div', { class: 'row', hidden: true }, field('De', from), field('Até', to));
  const body = h('tbody'),
    status = h('span', { class: 'muted', role: 'status' }),
    more = h('div', { class: 'row center mt3' });
  const table = h(
    'table',
    { class: 'audit' },
    h(
      'thead',
      {},
      h(
        'tr',
        {},
        ['Quando', 'Usuário', 'O que fez', 'Em quê', 'Detalhe', 'IP'].map(x => h('th', {}, x)),
        h('th', { class: 'phone-only' }),
      ),
    ),
    body,
  );
  const none = empty('Nenhum registro com esses filtros', 'Mude a busca ou o período.');
  const list = h('div', { class: 'dt mt4' }, h('div', { class: 'dt-w' }, table, none), more);

  const params = extra => {
    const p = { q: q.value.trim(), codes: codesLike(q.value).join(','), user: user.value, area: area.value, ...extra };
    if (period.value === 'custom') {
      if (from.value) p.since = dayStart(from.value);
      if (to.value) p.until = dayStart(to.value, 1); // o dia final entra inteiro
    } else if (period.value) p.since = Math.floor(Date.now() / 1000) - Number(period.value) * 86400;
    return new URLSearchParams(Object.entries(p).filter(([, v]) => v !== '' && v !== undefined) as [string, string][]);
  };
  const paint = hasMore => {
    fill(body, rows.map(row));
    decorateTables(list);
    table.hidden = !rows.length;
    none.hidden = rows.length > 0;
    status.textContent = plural(rows.length) + (hasMore ? ' na tela; há mais' : ' com esses filtros');
    fill(more, hasMore && btn('Carregar mais', () => load(true)));
  };
  let asked = 0;
  async function load(next?) {
    const mine = ++asked,
      size = pageSize();
    const page = await act(() => api('GET', '/api/audit?' + params({ limit: size, ...(next && { before: rows[rows.length - 1].id }) })));
    if (!page || mine !== asked) return; // chegou depois de um filtro mais novo
    rows = next ? rows.concat(page) : page;
    paint(page.length === size);
    paintFilters();
  }
  const save = format => {
    if (from.value && to.value && period.value === 'custom' && from.value > to.value)
      return invalid(from, 'A data inicial vem depois da final');
    const day = new Date().toLocaleDateString('sv-SE');
    return download('/api/audit/export?' + params({ format, tz: -new Date().getTimezoneOffset() }), `auditoria-${day}.${format}`);
  };

  // celular: os filtros ficam atrás de um botão, que diz quantos estão valendo
  const filters = h(
    'div',
    { class: 'form filters', id: 'audit-filters' },
    field('Período', period),
    field('Usuário', user),
    field('Assunto', area),
  );
  const panel = h('div', { class: 'filters-box' }, filters, dates);
  const toggle = h('button', {
    type: 'button',
    class: 'btn filters-btn',
    'aria-expanded': 'false',
    'aria-controls': 'audit-filters',
    onclick: () => toggle.setAttribute('aria-expanded', String(panel.classList.toggle('open'))),
  });
  function paintFilters() {
    const n = [period, user, area].filter(x => x.value).length;
    toggle.textContent = n ? `Filtros (${n})` : 'Filtros';
  }

  let timer: number | undefined;
  q.oninput = () => {
    clearTimeout(timer);
    timer = setTimeout(load, 300);
  };
  period.onchange = () => {
    dates.hidden = period.value !== 'custom';
    if (dates.hidden || from.value || to.value) load();
  };
  [user, area, from, to].forEach(x => (x.onchange = () => load()));

  const sub = h('span');
  const describe = () => {
    sub.textContent = `${plural(info.total)}${info.oldest ? ' desde ' + when(info.oldest).split(',')[0] : ''} · tempo de guarda: ${keepName(info.retention_days).toLowerCase()}`;
  };
  describe();
  const refresh = async () => {
    info = await api('GET', '/api/audit/info');
    describe();
    load();
  };
  await load();
  return {
    node: h(
      'div',
      {},
      head(
        'Auditoria',
        sub,
        btn('Tempo de guarda', () => editRetention(info, refresh), '', { icon: 'clock' }),
        menuBtn(
          'Exportar',
          item('download', 'Planilha (CSV)', () => save('csv')),
          item('download', 'JSON, para outros programas', () => save('json')),
        ),
      ),
      h('div', { class: 'filters-top' }, field('Buscar', q), toggle),
      panel,
      h('p', { class: 'hint mt3' }, status, '. A exportação leva todos os registros do filtro, não só os que estão na tela.'),
      list,
    ),
  };
}

export { viewAudit };
