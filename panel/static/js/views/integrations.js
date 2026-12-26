/* Integrações: todas as contas e serviços de fora do OpsHub em um lugar só. Cada aba fica em views/integrations/. */
import { api } from '../core/api.js';
import { credentialState } from '../core/credential.js';
import { h } from '../core/dom.js';
import { count } from '../core/format.js';
import { icon } from '../core/icons.js';
import { EXTRA, can } from '../core/state.js';
import { badge, head, tabsNav } from '../core/ui.js';
import { aiTab } from './integrations/ai.js';
import { channelsTab } from './integrations/channels.js';
import { gitTab } from './integrations/git.js';
import { googleTab } from './integrations/google.js';
import { monitoringTab } from './integrations/monitoring.js';
import { registriesTab } from './integrations/registries.js';

// [id, nome, para que serve, só administrador?, conteúdo]
const TABS = [
  ['codigo', 'GitHub e GitLab', 'Status no commit, CI antes do deploy e prévias', false, gitTab],
  ['registries', 'Docker Hub e registries', 'Baixar imagens sem limite e guardar as versões publicadas', true, registriesTab],
  ['canais', 'Canais de aviso', 'Slack, Teams, Discord, WhatsApp, Telegram e e-mail', true, channelsTab],
  ['google', 'Login com o Google', 'Entrar no painel com a conta Google', true, googleTab],
  ['ia', 'Assistente de IA', 'Explica por que uma publicação falhou', true, aiTab],
  ['monitoramento', 'Grafana e Prometheus', 'De onde vêm os gráficos e as métricas', false, monitoringTab],
];
const ICON = {
  codigo: '#/github',
  registries: '#/docker',
  canais: 'chat',
  google: '#/access',
  ia: 'spark',
  monitoramento: '#/monitoring',
  cofres: '#/vaults',
};

const NONE = () => badge('skipped', 'não configurado');
const connected = names =>
  names.length ? badge('success', names.length > 1 ? count(names.length, 'conectado', 'conectados') : 'conectado') : NONE();

/** O que já está ligado em cada integração: [nomes, etiqueta]. Quem não responde fica sem etiqueta, e a tela continua. */
const STATE = {
  codigo: async () => {
    const st = (await api('GET', '/api/github')).settings,
      gl = st.gitlab || {};
    const on = [st.token_set && 'GitHub', gl.token_set && 'GitLab'].filter(Boolean),
      failed = [st.credential, gl.credential].find(c => c && c.saved && c.last_test && !c.last_test.ok && !c.last_test.soft);
    return [on, failed ? credentialState(failed) : connected(on)];
  },
  registries: async () => {
    const [hub, list] = await Promise.all([api('GET', '/api/dockerhub'), api('GET', '/api/secops/registries')]);
    const on = [hub.login && 'Docker Hub', ...list.map(r => r.name)].filter(Boolean);
    return [on, connected(on)];
  },
  canais: async () => {
    const nt = await api('GET', '/api/notifications');
    const on = [
        ...new Set(nt.webhooks.map(w => w.label)),
        nt.whatsapp.ready && 'WhatsApp',
        nt.telegram.ready && 'Telegram',
        nt.smtp_host && (nt.smtp_to ? 'E-mail' : 'E-mail só para senha e código de acesso'),
      ].filter(Boolean),
      failed = Object.values(nt.last || {}).some(l => l && !l.ok);
    return [on, failed ? badge('failed', 'último envio falhou') : connected(on)];
  },
  google: async () => {
    const g = (await api('GET', '/api/auth/settings')).google;
    return [[], g.active ? badge('success', 'ativo') : NONE()];
  },
  ia: async () => {
    const s = await api('GET', '/api/ai');
    return [[], s.provider && s.provider !== 'none' ? badge('success', 'em uso') : NONE()];
  },
  monitoramento: async () => {
    const st = await api('GET', '/api/settings');
    const on = [st.grafana_url && 'Grafana', st.prometheus_url && 'Prometheus'].filter(Boolean);
    return [on, on.length ? badge('info', 'endereço cadastrado') : NONE()];
  },
  cofres: async () => {
    const list = await api('GET', '/api/vaults');
    return [list.map(v => v.name), connected(list)];
  },
};

async function row([id, title, text], href) {
  const [names, tag] = await STATE[id]().catch(() => [[], null]);
  return h(
    'a',
    { class: 'it it-h', href },
    h('span', { class: 'logo-box' }, icon(ICON[id])),
    h('span', { class: 'grow' }, h('b', {}, title), h('span', { class: 'hint block' }, names.length ? names.join(', ') : text)),
    tag,
    icon('next'),
  );
}

async function allTab(tabs) {
  const rows = tabs.map(t => row(t, '#/integrations/' + t[0]));
  if (can('admin')) rows.push(row(['cofres', 'Cofres de segredos', 'Bitwarden, HashiCorp Vault e outros'], '#/vaults'));
  return h('div', { class: 'items' }, await Promise.all(rows));
}

EXTRA.views.integrations = async parts => {
  const tabs = TABS.filter(t => !t[3] || can('admin')),
    cur = tabs.find(t => t[0] === parts[1]);
  return {
    node: h(
      'div',
      {},
      head('Integrações', cur ? cur[2] : 'As contas e os serviços de fora que o OpsHub usa'),
      tabsNav(
        'Integrações',
        [['#/integrations', 'Todas'], ...tabs.map(t => ['#/integrations/' + t[0], t[1]])],
        cur ? '#/integrations/' + cur[0] : '#/integrations',
      ),
      await (cur ? cur[4]() : allTab(tabs)),
    ),
  };
};
