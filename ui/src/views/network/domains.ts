/* Domínios com HTTPS: o proxy que recebe os acessos e o endereço de cada aplicação ou serviço. */
import { asError } from '../../core/errors';
import { act, api } from '../../core/api';
import { fill, h } from '../../core/dom';
import { invalid, named } from '../../core/form';
import { count } from '../../core/format';
import { render } from '../../core/router';
import { can } from '../../core/state';
import { dataTable } from '../../core/table';
import { alertBox, ask, badge, btn, empty, ext, field, item, menu, modal, section, skeleton } from '../../core/ui';
import { domainReport } from '../domain-check';
import { addressSection, lanSection } from './address';
import { takeDomain, tunnelSection } from './tunnel';

const input = (value, attrs) => h('input', { value: value ?? '', disabled: !can('admin'), ...attrs });
const may = r => can(r.kind === 'app' ? 'dev' : 'admin');
const save = (r, domain, port) =>
  r.kind === 'app' ? api('PATCH', '/api/apps/' + r.id, { domain }) : api('POST', `/api/services/${r.id}/domain`, { domain, port });

function proxySection(px) {
  const http = input(px.http_port, { type: 'number' }),
    https = input(px.https_port, { type: 'number' }),
    email = input(px.email, { type: 'email', placeholder: 'ti@empresa.com.br' });
  const apply = async () => {
    const body = { enabled: true, http_port: Number(http.value), https_port: Number(https.value), email: email.value };
    if (await act(() => api('PUT', '/api/proxy', body), px.enabled ? 'Proxy atualizado' : 'Proxy ligado')) render();
  };
  const stop = async () => {
    if (!(await ask('Desativar o proxy? Todos os domínios param de responder.'))) return;
    if (await act(() => api('PUT', '/api/proxy', { ...px, enabled: false }), 'Proxy desativado')) render();
  };
  return section(
    'Proxy',
    'Recebe quem digita um domínio, cuida do certificado HTTPS e entrega ao container certo.',
    h('p', {}, px.enabled ? badge(px.running ? 'success' : 'failed', px.running ? 'ligado' : 'parado') : badge('skipped', 'desligado')),
    h(
      'div',
      { class: 'form' },
      field('Porta HTTP', http),
      field('Porta HTTPS', https, '', 'Para abrir pela internet sem número no endereço, use 80 e 443.'),
      field(
        'E-mail do certificado',
        email,
        'full',
        "Contato da conta no Let's Encrypt. Se um certificado estiver para vencer, quem avisa é o painel. Domínios .localhost usam certificado local.",
      ),
    ),
    can('admin') &&
      h(
        'div',
        { class: 'row mt4' },
        btn(px.enabled ? 'Salvar proxy' : 'Ligar o proxy', apply, px.enabled ? '' : 'pri'),
        px.enabled && btn('Desativar', stop, 'ghost dan'),
      ),
  );
}

/** Dar ou trocar o domínio. `rows`: onde dá para pôr; com um só, a escolha não aparece. */
function edit(rows, px) {
  let r = rows[0];
  const domain = h('input', { value: r.domain, placeholder: 'app.suaempresa.com.br', inputmode: 'url', autocomplete: 'off' });
  const ports = h('div', { class: 'mt4' });
  let port: HTMLSelectElement | null = null;
  const paint = () => {
    port =
      r.ports.length > 1
        ? h(
            'select',
            {},
            r.ports.map(p => h('option', { value: p, selected: p === r.port }, String(p))),
          )
        : null;
    fill(
      ports,
      port && field('Porta da página, dentro do container', port, '', 'Este serviço tem mais de uma porta. Escolha a que abre a tela.'),
    );
  };
  const what = h(
    'select',
    { onchange: () => ((r = rows[+what.value]), paint()) },
    rows.map((x, i) => h('option', { value: i }, x.name + (x.kind === 'app' ? ' (aplicação)' : ' (catálogo)'))),
  );
  paint();
  named({ domain });
  modal(
    rows.length > 1 || !r.domain ? 'Dar um domínio' : 'Trocar o domínio de ' + r.name,
    h(
      'div',
      {},
      rows.length > 1 && field('O que vai abrir', what),
      field(
        'Domínio',
        domain,
        '',
        'O endereço precisa apontar para este servidor no provedor do domínio. Para testar aqui, termine com .localhost.',
      ),
      ports,
      !px.enabled &&
        h(
          'div',
          { class: 'mt4' },
          alertBox('warn', 'O proxy está desligado', 'O domínio fica salvo e passa a abrir quando ele for ligado.'),
        ),
    ),
    async () => {
      if (!domain.value.trim()) {
        return invalid(domain, 'Escreva o domínio');
      }
      if (!(await act(() => save(r, domain.value.trim(), port ? Number(port.value) : r.port || null), 'Domínio salvo'))) return false;
      render();
    },
    'Salvar domínio',
  );
}

async function clear(r) {
  if (!(await ask(`Remover o domínio ${r.domain}? O endereço para de abrir; ${r.name} continua no ar.`))) return;
  if (await act(() => save(r, '', null), 'Domínio removido')) render();
}

async function verify(r) {
  const out = h('div', { role: 'status' }, skeleton(3));
  modal('Verificar ' + r.domain, out);
  const base = r.kind === 'app' ? '/api/apps/' : '/api/services/';
  try {
    fill(out, domainReport(await api('GET', `${base}${r.id}/domain-check?domain=${encodeURIComponent(r.domain)}`)));
  } catch (e) {
    fill(out, alertBox('bad', 'Não foi possível verificar', asError(e).message));
  }
}

const CERT = { invalid: ['failed', 'com problema'], none: ['warning', 'ainda não emitido'], unreachable: ['warning', 'não respondeu'] };

function certificate(r) {
  if (r.tunnel) return 'da Cloudflare';
  if (r.internal) return 'local, só para teste';
  const kind = r.cluster ? 'do cluster' : 'automático',
    c = r.cert;
  if (!c) return kind;
  if (c.state !== 'ok') return [badge(...CERT[c.state]), h('div', { class: 'hint wrap' }, c.detail)];
  const days = Math.max(0, Math.floor((c.expires_at - Date.now() / 1000) / 86400)),
    left = `vence em ${count(days, 'dia', 'dias')}`;
  return [
    days <= 14 ? badge(days <= 3 ? 'failed' : 'warning', left) : left,
    h('div', { class: 'hint' }, `${kind}${c.issuer ? ', ' + c.issuer : ''}`),
  ];
}

function situation(r, px, tunnel) {
  if (tunnel.on && tunnel.taken[r.domain])
    return [badge('warning', 'não abre pelo túnel'), h('div', { class: 'hint wrap' }, `O DNS aponta para ${tunnel.taken[r.domain]}`)];
  if (r.cluster) return [badge('info', 'pelo cluster'), h('div', { class: 'hint' }, 'O Kubernetes atende este domínio')];
  if (!px.enabled) return [badge('warning', 'não abre'), h('div', { class: 'hint' }, 'O proxy está desligado')];
  if (!r.live)
    return [
      badge('warning', 'não abre'),
      h('div', { class: 'hint' }, r.kind === 'app' ? 'Ainda não foi publicada' : 'O serviço está desligado'),
    ];
  if (r.tunnel && !['healthy', 'degraded'].includes(tunnel.status))
    return [badge('warning', 'conectando'), h('div', { class: 'hint' }, 'O túnel ' + tunnel.word)];
  if (r.tunnel && px.running) return [badge('success', 'no ar'), h('div', { class: 'hint' }, 'pelo túnel')];
  return px.running ? badge('success', 'no ar') : [badge('failed', 'não abre'), h('div', { class: 'hint' }, 'O proxy parou')];
}

async function tabDomains() {
  const { proxy: px, tunnel, domains, free, panel, lan } = await api('GET', '/api/network/domains');
  const open = free.filter(may),
    add = open.length > 0 && btn('Dar um domínio', () => edit(open, px), px.enabled ? 'pri' : '', { icon: 'plus' });
  const site = r => `https://${r.domain}${px.https_port === 443 || r.cluster || r.tunnel ? '' : ':' + px.https_port}`;
  const list = dataTable({
    key: 'domains',
    rows: domains,
    order: [0, 'asc'],
    search: r => r.domain + ' ' + r.name,
    placeholder: 'Buscar domínio',
    columns: [
      {
        name: 'Domínio',
        sort: r => r.domain,
        cell: r => [
          ext(site(r), r.domain),
          (r.leads_to || r.locked) && h('div', { class: 'hint' }, r.leads_to ? 'leva a ' + r.leads_to : 'pede senha para abrir'),
        ],
      },
      {
        name: 'O que abre',
        sort: r => r.name,
        cell: r => [
          h('b', {}, r.name),
          h('div', { class: 'hint' }, { app: 'Aplicação', service: 'Instalado pelo catálogo', vault: 'Cofre de segredos' }[r.kind]),
        ],
      },
      { name: 'Certificado', sort: r => (r.cert && r.cert.expires_at) || 0, cell: certificate },
      { name: 'Situação', cell: r => situation(r, px, tunnel) },
      {
        name: '',
        cls: 'act',
        cell: r =>
          r.kind === 'vault'
            ? can('admin') && menu('Ações de ' + r.domain, item('#/vaults', 'Abrir em Cofres de segredos', null, { href: '#/vaults' }))
            : may(r) &&
              menu(
                'Ações de ' + r.domain,
                !r.internal && item('check', 'Verificar', () => verify(r)),
                tunnel.on &&
                  tunnel.taken[r.domain] &&
                  can('admin') &&
                  item('globe', 'Apontar para o túnel', () => takeDomain(r.domain, tunnel)),
                r.main === false
                  ? item('edit', 'Mudar na aplicação', null, { href: `#/apps/${r.id}/config` })
                  : [item('edit', 'Trocar', () => edit([r], px)), item('trash', 'Remover domínio', () => clear(r), { danger: true })],
              ),
      },
    ],
    none: empty(
      'Nenhum domínio ainda',
      open.length
        ? 'Dê um endereço próprio, com HTTPS, a uma aplicação ou a algo instalado pelo catálogo.'
        : 'Publique uma aplicação ou instale algo do catálogo para dar um domínio a ele.',
      add,
    ),
  });
  const proxy = h('div', { class: 'sections' }, tunnelSection(tunnel), proxySection(px), addressSection(panel), lanSection(lan));
  return {
    actions: [domains.length > 0 && add],
    body: h('div', { class: 'stack' }, px.enabled ? [list, proxy] : [proxy, list]),
    poll: tunnel.on && tunnel.status !== 'healthy',
  };
}

export { tabDomains };
