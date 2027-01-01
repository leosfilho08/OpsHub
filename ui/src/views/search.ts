/* Busca rápida (Ctrl+K ou /): tudo o que dá para encontrar, conforme o perfil de quem está no painel.
   Os nomes vêm de uma vez do servidor (panel/search.py) e o filtro roda no navegador. Ação que muda algo sempre pergunta antes. */
import { act, api } from '../core/api';
import { isTyping } from '../core/dom';
import { APP_STATE, LABEL, engineName, hasUrl, sha7 } from '../core/format';
import { screens } from '../core/layout';
import { openPalette, prepare } from '../core/palette';
import { setPrefs } from '../core/prefs';
import { go } from '../core/router';
import { logout } from '../core/session';
import { EXTRA, S, can, isClient, orgCanCreate, staff } from '../core/state';
import { showOnly } from '../core/table';
import { ask, toast } from '../core/ui';
import { duplicateApp } from './app/duplicate';
import { publish, testFirst } from './app/publish';
import { hasEnvironments, hasTerminal, hasTests } from './app/sections';
import { installDialog } from './catalog/install';
import { create as createOrg } from './clients';
import { createDb, showLogs as dbLogs } from './databases';
import { showLogs as containerLogs } from './docker';
import { create as createGroup } from './env-groups';
import { createNetwork } from './network/networks';
import { addServer } from './servers';
import { addPlace } from './storage';

const team = () => !isClient();
const admin = () => staff('admin');

// Abas e ajustes com endereço próprio: [endereço, nome, onde fica, palavras que também encontram, quem vê, título do bloco na tela]
// tests/panel/test_search.py confere se cada endereço e cada bloco existe
const SPOTS: any[][] = [
  ['#/settings/conta', 'Senha', 'Minha conta', 'trocar alterar minha senha password', () => true, 'Senha'],
  [
    '#/settings/conta',
    'Verificação em duas etapas',
    'Minha conta',
    '2fa totp autenticador codigo celular',
    () => true,
    'Verificação em duas etapas',
  ],
  ['#/settings/conta', 'Sessões abertas', 'Minha conta', 'dispositivos conectados encerrar', () => true, 'Sessões abertas'],
  ['#/settings/conta', 'Tokens de API', 'Minha conta', 'chave token integracao pipeline externo', () => can('dev'), 'Tokens de API'],
  ['#/settings/conta', 'Aparência', 'Minha conta', 'tema claro escuro automatico cor', () => true, 'Aparência'],
  ['#/settings/acessibilidade', 'Acessibilidade', 'Configurações', 'tamanho texto fonte contraste mouse animacao dicas zoom', () => true],
  ['#/network', 'Portas', 'Rede', 'aberta exposta conflito firewall em uso localhost', team],
  ['#/network/redes', 'Redes', 'Rede', 'docker bridge ligar conectar containers criar', team],
  ['#/network/dominios', 'Domínios', 'Rede', 'certificado ssl tls https caddy proxy dns endereco site', team],
  ['#/network/ajustes', 'Ajustes da rede', 'Rede', 'faixa de portas reservadas', team],
  ['#/network/dominios', 'Endereço do painel', 'Rede, Domínios', 'url publica link webhook dominio', team, 'Endereço do painel'],
  ['#/network/dominios', 'Rede local', 'Rede, Domínios', 'ip maquina celular outro computador https certificado lan', team, 'Rede local'],
  [
    '#/settings/avisos',
    'Limites dos alertas',
    'Configurações, Avisos',
    'cpu memoria disco limiar aplicacao resposta lenta',
    team,
    'Limites dos alertas',
  ],
  [
    '#/settings/avisos',
    'Aviso de queda da Opsteira',
    'Configurações, Avisos',
    'fora do ar caiu healthchecks uptime kuma ping heartbeat externo',
    admin,
    'Se a própria Opsteira cair',
  ],
  [
    '#/backups/ajustes',
    'Cópia fora deste servidor',
    'Backups, Ajustes',
    'externa nuvem s3 aws r2 backblaze minio disco rede pasta servidor senha folha recuperacao',
    admin,
    'Cópia fora deste servidor',
  ],
  [
    '#/backups/ajustes',
    'Teste de restauração',
    'Backups, Ajustes',
    'ensaio conferir voltar recuperar mensal semanal automatico',
    admin,
    'Teste de restauração',
  ],
  [
    '#/network/dominios',
    'Publicar na internet a partir de casa',
    'Rede, Domínios',
    'tunel cloudflare cloudflared roteador porta fechada cgnat ip fixo ngrok expor fora',
    admin,
    'Publicar a partir de casa',
  ],
  ['#/integrations/monitoramento', 'Grafana e Prometheus', 'Integrações', 'monitoramento externo alertmanager endereco', team],
  ['#/integrations/codigo', 'GitHub e GitLab', 'Integrações', 'token repositorio git codigo ci', team],
  ['#/integrations/registries', 'Docker Hub', 'Integrações, Docker Hub e registries', 'limite pull login imagem', admin, 'Docker Hub'],
  [
    '#/integrations/registries',
    'Registries privados',
    'Integrações, Docker Hub e registries',
    'imagens ghcr harbor privado',
    admin,
    'Registries privados',
  ],
  ['#/integrations/registries', 'Cache de build', 'Integrações, Docker Hub e registries', 'camadas rapido', admin, 'Cache de build'],
  ['#/integrations/canais', 'Canais de aviso', 'Integrações', 'notificacoes alertas slack teams discord webhook', admin],
  ['#/integrations/canais', 'Telegram', 'Integrações, Canais de aviso', 'bot botfather mensagem celular', admin, 'Canais'],
  ['#/integrations/canais', 'WhatsApp', 'Integrações, Canais de aviso', 'meta mensagem celular', admin, 'Canais'],
  ['#/integrations/canais', 'E-mail', 'Integrações, Canais de aviso', 'smtp gmail servidor email', admin, 'Canais'],
  ['#/settings/avisos', 'O que avisar', 'Configurações, Avisos', 'eventos escolher avisos notificacoes', admin, 'O que avisar'],
  ['#/integrations/ia', 'Assistente de IA', 'Integrações', 'inteligencia artificial gemini claude openai chatgpt chave', admin],
  ['#/access/politica', 'Duas etapas e sessões', 'Acesso e login', 'politica seguranca 2fa autenticador obrigatorio', admin],
  ['#/settings/terminal', 'Terminal web', 'Configurações', 'shell console ssh', admin],
  ['#/settings/marca', 'Marca', 'Configurações', 'logo nome cor identidade personalizar', admin],
  ['#/settings/sobre', 'Sobre a Opsteira', 'Configurações', 'versao tecnologias stack manual github ajuda', () => true],
  ['#/access/google', 'Entrar com o Google', 'Acesso e login', 'oauth sso conta entrar', admin],
  ['#/access/convites', 'Convites', 'Acesso e login', 'convidar pessoa usuario', admin],
  ['#/access/senhas', 'Política de senhas', 'Acesso e login', 'tamanho minimo expirar', admin],
  ['#/access/captcha', 'Captcha no login', 'Acesso e login', 'robo turnstile recaptcha', admin],
  ['#/access/codigo', 'Código por e-mail', 'Acesso e login', 'duas etapas otp', admin],
  ['#/access/recuperacao', 'Recuperação de senha', 'Acesso e login', 'esqueci minha senha', admin],
  ['#/databases', 'Consultar um banco', 'Bancos de dados', 'sql select query tabelas ver dados', admin],
  ['#/databases', 'Importar um banco de fora', 'Bancos de dados', 'trazer dump sql arquivo migrar pg_dump mysqldump', admin],
  ['#/databases', 'Trocar a senha de um banco', 'Bancos de dados', 'rotacionar credencial', admin],
  ['#/databases', 'Voltar um banco no tempo', 'Bancos de dados', 'restaurar minuto exato pitr wal postgres apagou tabela desfazer', team],
  ['#/doctor', 'Atualização do painel', 'Diagnóstico', 'atualizar versao nova git pull update', admin, 'Atualização do painel'],
  [
    '#/doctor',
    'Instalar ferramentas que faltam',
    'Diagnóstico',
    'gitleaks semgrep trivy ansible tofu kubectl restic cosign opcional',
    admin,
    'Ferramentas',
  ],
  ['#/pipeline', 'Exigir aprovação em todas', 'Pipeline padrão', 'liberacao ci backup global geral aplicacoes', team, 'Liberação'],
  [
    '#/pipeline',
    'Regras obrigatórias',
    'Pipeline padrão',
    'cadeado travar trava bloquear obrigar politica todas aplicacoes',
    team,
    'Liberação',
  ],
  ['#/apps', 'Etiquetas das aplicações', 'Aplicações', 'tag marcador agrupar filtrar projeto', () => staff('dev')],
  ['#/pipeline', 'Horário para publicar', 'Pipeline padrão', 'janela dias horas madrugada fila fuso agendar deploy', team, 'Código'],
  ['#/pipeline', 'Etapas extras em todas', 'Pipeline padrão', 'lint global geral aplicacoes', team, 'Etapas extras'],
  [
    '#/pipeline',
    'Estratégia de publicação padrão',
    'Pipeline padrão',
    'canario blue-green global geral deploy',
    team,
    'Estratégia de publicação',
  ],
  ['#/pipeline/codigo', 'Código da pipeline padrão', 'Pipeline padrão', 'toml yaml escrever editor global geral', team],
  ['#/pipeline/aplicacoes', 'Quem segue a Pipeline padrão', 'Pipeline padrão', 'aplicacoes global herdar', team],
  ['#/catalog/installed', 'Instalados', 'Catálogo', 'servicos programas abrir', admin],
  ['#/catalog/sources', 'Fontes', 'Catálogo', 'lojas casaos portainer', admin],
  ['#/monitoring/logs', 'Buscar nos logs', 'Monitoramento', 'procurar log erro mensagem todas aplicacoes', () => can('dev') && !isClient()],
  ['#/monitoring/acessos', 'De onde vêm os acessos', 'Monitoramento', 'pais mapa globo mundo visitas visitantes trafego', team],
  ['#/monitoring/grafana', 'Grafana', 'Monitoramento', 'graficos dashboard', team],
  ['#/monitoring/prometheus', 'Prometheus', 'Monitoramento', 'metricas coleta', team],
  ['#/devsecops/apps', 'Segurança por aplicação', 'Regras de segurança', 'vulnerabilidades sbom', admin],
  ['#/devsecops/waivers', 'Exceções', 'Regras de segurança', 'ignorar vulnerabilidade waiver', admin],
  ['#/devsecops/seccomp', 'Perfis seccomp', 'Regras de segurança', 'syscall', admin],
  ['#/devsecops/posture', 'Postura e runtime', 'Regras de segurança', 'containers em execucao servidor', admin],
  ['#/ansible/modelos', 'Modelos', 'Ansible', 'tarefas agenda sequencia playbook', team],
  ['#/ansible/executar', 'Executar', 'Ansible', 'rodar playbook', team],
  ['#/ansible/servidores', 'Servidores do Ansible', 'Ansible', 'inventario hosts', team],
  ['#/ansible/repositorios', 'Playbooks', 'Ansible', 'git repositorios escrever editor codigo yaml', team],
  ['#/ansible/config', 'Configuração do Ansible', 'Ansible', 'perfil variaveis', team],
  ['#/ansible/segredos', 'Segredos do Ansible', 'Ansible', 'vault senha', team],
  ['#/ansible/versoes', 'Versões da configuração', 'Ansible', 'historico mudancas', team],
];

// Abas da aplicação: [endereço, nome, palavras, quem vê]
const APP_TABS: any[][] = [
  ['summary', 'Resumo', 'situacao endereco consumo inicio'],
  ['pipelines', 'Publicações', 'pipelines historico ci github gitlab'],
  ['logs', 'Logs', 'saida erro console', () => can('dev')],
  ['metrics', 'Métricas', 'cpu memoria consumo grafico'],
  ['env', 'Variáveis', 'ambiente env segredos configuracao'],
  ['versions', 'Versões', 'voltar rollback anterior'],
  ['commits', 'Commits', 'historico git mudancas autores'],
  ['tests', 'Testes', 'automaticos qualidade e2e playwright cypress jest pytest unidade carga https', hasTests],
  ['services', 'Serviços', 'compose containers', a => a.kind === 'compose'],
  ['jobs', 'Execuções', 'cron agenda', a => a.kind === 'cron'],
  ['dbs', 'Bancos', 'banco de dados vincular', team],
  ['environments', 'Ambientes', 'teste producao promover homologacao staging copia', hasEnvironments],
  ['previews', 'Prévias de Pull Request', 'preview pr copia temporaria', a => a.kind === 'web' && hasEnvironments(a)],
  ['terminal', 'Terminal', 'shell console', hasTerminal],
  ['config', 'Configurar', 'geral dominio replicas volumes repositorio ajustes', a => team() && a.environment !== 'test'],
  ['flow', 'Etapas da pipeline', 'configurar testes build aprovacao', a => team() && a.environment !== 'test'],
];
const CONTAINER = { running: 'no ar', paused: 'pausado', exited: 'parado', created: 'criado', restarting: 'reiniciando' };

const DATA: Record<string, any> = {
  user: '',
  at: 0,
  main: {},
  containers: [],
  catalog: [],
  catalogAt: 0,
  pending: 0,
  entries: [],
  byId: new Map(),
};
let opened: ReturnType<typeof openPalette> | null = null;

/** Vai até a tela e espera ela aparecer. */
async function arrive(hash) {
  go(hash);
  const main = document.getElementById('main');
  for (let i = 0; i < 100 && main!.dataset.keep !== location.hash; i++) await new Promise(r => setTimeout(r, 50));
  await new Promise(r => setTimeout(r, 80)); // core/a11y.js leva o foco ao título da tela nova; o próximo passo vem depois
  return main;
}

/** Abre a tela e mostra o bloco com esse título. Alguns blocos chegam depois da tela. */
async function show(hash, title) {
  const main = await arrive(hash);
  for (let i = 0; i < 30 && location.hash === hash; i++) {
    const el = [...main!.querySelectorAll('h2,h3,b')].find(x => x.textContent.trim() === title) as HTMLElement | undefined;
    if (el) {
      el.scrollIntoView({ block: 'center' });
      el.tabIndex = -1;
      el.focus({ preventScroll: true });
      el.classList.add('spot');
      return setTimeout(() => el.classList.remove('spot'), 2000);
    }
    await new Promise(r => setTimeout(r, 100));
  }
}

/** Abre uma lista já filtrada por um nome. */
const only = (hash, key, name) => () => {
  showOnly(key, name, hash);
  go(hash);
};
const form = (hash, open) => async () => {
  await arrive(hash);
  open();
};

async function deploy(a) {
  const where = testFirst(a) ? ' no ambiente de teste' : '';
  if (await ask(`Publicar ${a.name}${where} agora? O painel busca a versão mais nova da branch.`)) publish(a);
}
async function restart(a) {
  if (await ask(`Reiniciar ${a.name}? Ela pode ficar fora do ar por alguns segundos.`))
    act(() => api('POST', `/api/apps/${a.id}/restart`), 'Container reiniciado');
}

const pages = () =>
  screens().map(([href, title, sub, keys]) => ({ id: 'page:' + href, kind: 'Telas', title, sub, icon: href, keys, href, boost: 1.5 }));

const spots = () =>
  SPOTS.filter(s => s[4]()).map(([href, title, sub, keys, , block]) => ({
    id: `spot:${href}:${title}`,
    kind: 'Abas e ajustes',
    title,
    sub,
    keys,
    icon: '#/' + href.slice(2).split('/')[0],
    boost: 0.8,
    ...(block ? { run: () => show(href, block) } : { href }),
  }));

function actions() {
  const act_ = (id, title, ic, keys, how, sub?) => ({ id: 'do:' + id, kind: 'Ações', title, sub, icon: ic, keys, boost: 1, ...how });
  const theme = (v, name) =>
    act_('theme-' + v, 'Usar o tema ' + name, 'eye', 'aparencia modo dark light cor', {
      run: () => {
        setPrefs({ theme: v });
        toast('Tema ' + name);
      },
    });
  return [
    (staff('dev') || orgCanCreate()) &&
      act_(
        'app',
        'Nova aplicação',
        'plus',
        'criar cadastrar publicar site api projeto guia primeiro deploy passo a passo repositorio github',
        {
          href: '#/start',
        },
      ),
    staff('dev') &&
      act_('form', 'Nova aplicação pelo cadastro completo', 'edit', 'formulario dockerfile porta branch avancado', { href: '#/apps/new' }),
    staff('dev') &&
      act_('db', 'Novo banco de dados', 'plus', 'criar postgres mysql mariadb mongo redis', { run: form('#/databases', createDb) }),
    staff('dev') && act_('group', 'Novo grupo de variáveis', 'plus', 'criar comuns ambiente', { run: form('#/groups', createGroup) }),
    admin() && act_('server', 'Adicionar servidor', 'plus', 'novo maquina ssh', { run: form('#/servers', addServer) }),
    admin() &&
      act_('place', 'Novo local de armazenamento', 'plus', 'criar disco pasta local dados hd ssd', {
        run: form('#/storage', () => addPlace()),
      }),
    admin() && act_('net', 'Criar rede', 'plus', 'nova docker ligar containers', { run: form('#/network/redes', createNetwork) }),
    admin() && act_('org', 'Nova organização', 'plus', 'criar cliente empresa', { run: form('#/clients', createOrg) }),
    theme('light', 'claro'),
    theme('dark', 'escuro'),
    theme('auto', 'automático'),
    act_('logout', 'Sair do painel', 'logout', 'logout desconectar encerrar sessao', { run: () => logout() }),
  ].filter(Boolean);
}

function appItems(a, here) {
  const state = (APP_STATE[a.state] || ['', a.state])[1],
    near = here === a.id ? 4 : 0, // já estou nesta aplicação: "logs" é o log dela
    base = '#/apps/' + a.id;
  const inside = (id, title, ic, keys, how, boost = 0.5) => ({
    id: `app:${a.id}:${id}`,
    kind: 'Dentro das aplicações',
    title,
    sub: a.name,
    icon: ic,
    keys,
    boost: boost + near,
    ...how,
  });
  return [
    {
      id: 'app:' + a.id,
      kind: 'Aplicações',
      title: a.name,
      sub: [state, a.domain || a.branch].filter(Boolean).join(' · '),
      icon: '#/apps',
      keys: `${a.repo_url} ${a.tags.join(' ')} ${a.environment === 'test' ? 'teste homologacao' : a.preview_of ? 'preview previa' : ''} aplicacao`,
      href: base,
      boost: 2,
    },
    ...APP_TABS.filter(t => !t[3] || t[3](a)).map(([tab, name, keys]) =>
      inside(tab, `${name} de ${a.name}`, tab === 'logs' ? 'logs' : '#/apps', keys, { href: `${base}/${tab}`, sub: 'Aba da aplicação' }),
    ),
    a.published &&
      hasUrl(a) &&
      /^https?:/.test(a.url || '') &&
      inside('open', `Abrir ${a.name} no navegador`, 'globe', 'site endereco url visitar', { href: a.url, external: true, sub: a.url }),
    can('dev') &&
      !a.running_pipeline &&
      inside('deploy', `Publicar ${a.name}`, 'play', 'deploy agora lancar nova versao', {
        run: () => deploy(a),
        sub: 'Pergunta antes de publicar',
      }),
    staff('dev') &&
      !a.preview_of &&
      inside('duplicate', `Duplicar ${a.name}`, 'copy', 'copiar clonar configuracao', {
        run: () => duplicateApp(a),
        sub: 'Mostra o que vai junto',
      }),
    can('dev') &&
      a.published &&
      a.kind !== 'cron' &&
      !a.running_pipeline &&
      inside('restart', `Reiniciar ${a.name}`, 'refresh', 'restart container', {
        run: () => restart(a),
        sub: 'Pergunta antes de reiniciar',
      }),
    ...a.env.map(key => ({
      id: `env:${a.id}:${key}`,
      kind: 'Variáveis',
      title: key,
      sub: a.name,
      icon: '#/groups',
      keys: 'variavel ambiente',
      href: base + '/env',
      boost: -1,
    })),
  ].filter(Boolean);
}

function build() {
  const d = DATA.main,
    here = Number((location.hash.match(/^#\/apps\/(\d+)/) || [])[1]);
  const each = (list, make) => (list || []).map(make);
  const items = [
    ...pages(),
    ...actions(),
    ...spots(),
    ...each(d.apps, a => appItems(a, here)).flat(),
    ...each(d.databases, b => [
      {
        id: 'db:' + b.id,
        kind: 'Bancos de dados',
        title: b.name,
        sub: engineName(b.engine),
        icon: '#/databases',
        keys: 'banco database',
        run: () => (location.hash = '#/databases/' + b.id),
        boost: 1,
      },
      can('dev') && {
        id: 'dblog:' + b.id,
        kind: 'Bancos de dados',
        title: 'Logs de ' + b.name,
        sub: 'Abre aqui mesmo',
        icon: 'logs',
        run: () => dbLogs(b),
        boost: -1,
      },
    ])
      .flat()
      .filter(Boolean),
    ...DATA.containers
      .flatMap(c => [
        {
          id: 'ctr:' + c.name,
          kind: 'Containers',
          title: c.name,
          sub: [CONTAINER[c.state] || c.state, c.image].join(' · '),
          icon: '#/docker',
          keys: `${c.owner} container docker`,
          run: only('#/docker', 'docker', c.name),
        },
        can('dev') && {
          id: 'ctrlog:' + c.name,
          kind: 'Containers',
          title: 'Logs de ' + c.name,
          sub: 'Abre aqui mesmo',
          icon: 'logs',
          keys: 'container docker',
          run: () => containerLogs(c),
          boost: -1.5,
        },
      ])
      .filter(Boolean),
    ...each(d.servers, s => ({
      id: 'srv:' + s.id,
      kind: 'Servidores',
      title: s.name,
      sub: s.host,
      icon: '#/servers',
      keys: 'servidor maquina',
      run: only('#/servers', 'servers', s.name),
      boost: 0.5,
    })),
    ...each(d.services, s => ({
      id: 'svc:' + s.id,
      kind: 'Instalados pelo catálogo',
      title: s.title || s.name,
      sub: s.domain || s.name,
      icon: '#/catalog',
      keys: s.name + ' servico programa instalado',
      href: '#/catalog/installed',
      boost: 1,
    })),
    ...each(d.groups, g => ({
      id: 'grp:' + g.id,
      kind: 'Variáveis',
      title: g.name,
      sub: g.description || 'Grupo de variáveis comuns',
      icon: '#/groups',
      keys: g.env.join(' ') + ' grupo variaveis comuns',
      run: only('#/groups', 'env-groups', g.name),
    })),
    ...each(d.clients, c => ({
      id: 'org:' + c.id,
      kind: 'Organizações',
      title: c.name,
      icon: '#/clients',
      keys: 'organizacao cliente empresa',
      href: '#/clients/' + c.id,
      boost: 0.5,
    })),
    ...each(d.users, u => ({
      id: 'usr:' + u.username,
      kind: 'Pessoas',
      title: u.username,
      sub: u.email,
      icon: 'user',
      keys: 'usuario pessoa conta',
      run: only('#/users', 'users', u.username),
    })),
    ...each(d.infra, w => ({
      id: 'inf:' + w.id,
      kind: 'Infraestrutura como código',
      title: w.name,
      icon: '#/infra',
      keys: 'workspace terraform opentofu',
      href: '#/infra/' + w.id,
    })),
    ...each(d.tasks, t => ({
      id: 'ans:' + t.id,
      kind: 'Modelos do Ansible',
      title: t.name,
      sub: t.description,
      icon: '#/ansible',
      keys: 'modelo tarefa playbook',
      run: only('#/ansible/modelos', 'ansible-tasks', t.name),
    })),
    ...each(d.vaults, v => ({
      id: 'vlt:' + v.id,
      kind: 'Cofres de segredos',
      title: v.name,
      icon: '#/vaults',
      keys: 'cofre senhas',
      run: () => show('#/vaults', v.name),
    })),
    ...each(d.deployments, p => ({
      id: 'dep:' + p.id,
      kind: 'Publicações',
      title: `Publicação #${p.id} de ${p.app}`,
      sub: [LABEL[p.status] || p.status, p.msg && p.msg.split('\n')[0]].filter(Boolean).join(' · '),
      icon: 'activity',
      keys: `${p.sha ? sha7(p.sha) : ''} ${p.author || ''} deploy publicacao commit`,
      href: `#/apps/${p.app_id}/pipelines/${p.id}`,
      boost: -2,
    })),
    ...DATA.catalog.map(i => ({
      id: 'cat:' + i.id,
      kind: 'Instalar do catálogo',
      title: i.title,
      sub: [i.category, i.source].filter(Boolean).join(' · '),
      icon: '#/catalog',
      keys: 'instalar catalogo',
      run: () => installDialog(i),
      boost: -2,
    })),
  ];
  const last = recents();
  items.forEach(it => {
    if (last.includes(it.id)) it.boost = (it.boost || 0) + 1;
  });
  DATA.entries = prepare(items);
  DATA.byId = new Map(items.map(it => [it.id, it]));
}

// ── recentes: só o código do item, por pessoa; o nome vem da lista atual, então o que ela não pode mais ver some ──
const store = () => 'tb_found:' + S.user!.username;
function recents() {
  try {
    const list = JSON.parse(localStorage.getItem(store()) || '[]');
    return Array.isArray(list) ? list : [];
  } catch {
    return [];
  }
}
function remember(it) {
  if (it.id === 'do:logout') return;
  try {
    localStorage.setItem(store(), JSON.stringify([it.id, ...recents().filter(x => x !== it.id)].slice(0, 8)));
  } catch {
    /* navegação privada: fica sem os recentes */
  }
}

/** Com o campo vazio: por onde a pessoa costuma ir. */
function start() {
  const get = id => DATA.byId.get(id),
    last = recents().map(get).filter(Boolean).slice(0, 4),
    here = (location.hash.match(/^#\/apps\/(\d+)/) || [])[1],
    pick = ids => ids.map(get).filter(it => it && !last.includes(it));
  const apps = (DATA.main.apps || [])
    .filter(a => String(a.id) !== here)
    .sort((a, b) => (APP_STATE[a.state] || [0, 0, 9])[2] - (APP_STATE[b.state] || [0, 0, 9])[2]);
  const inHere = here && get('app:' + here);
  return [
    inHere && ['Em ' + inHere.title, pick(['logs', 'metrics', 'env', 'deploy', 'open'].map(t => `app:${here}:${t}`))],
    ['Recentes', last],
    ['Aplicações', pick(apps.map(a => 'app:' + a.id)).slice(0, 4)],
    ['Telas', pick(['page:#/', 'page:#/apps', 'page:#/docker', 'page:#/monitoring', 'page:#/org', 'page:#/inbox']).slice(0, 4)],
    ['Ações', pick(['do:app', 'do:start', 'do:db']).slice(0, 3)],
  ]
    .filter(g => g && g[1].length)
    .map(([name, items]) => [name, items, items.length]);
}

function load() {
  if (DATA.user !== S.user!.username)
    Object.assign(DATA, { user: S.user!.username, at: 0, catalogAt: 0, main: {}, containers: [], catalog: [] });
  const who = DATA.user,
    now = Date.now();
  const get = (path, keep) => {
    DATA.pending++;
    api('GET', path)
      .then(r => who === DATA.user && keep(r))
      .catch(() => {}) // sem a lista, as telas e as ações continuam na busca
      .finally(() => {
        DATA.pending--;
        if (!S.user) return;
        build();
        if (opened) opened.refresh();
      });
  };
  if (now - DATA.at > 5000) {
    DATA.at = now;
    get('/api/search', r => (DATA.main = r));
    if (team()) get('/api/search/containers', r => (DATA.containers = r));
  }
  if (admin() && now - DATA.catalogAt > 600000) {
    DATA.catalogAt = now;
    get('/api/search/catalog', r => (DATA.catalog = r));
  }
}

EXTRA.search = opts => {
  if (!S.user || opened || !document.getElementById('main')) return;
  load();
  build();
  opened = openPalette({
    groups: start,
    entries: () => DATA.entries,
    busy: () => DATA.pending > 0,
    onPick: remember,
    onClose: () => (opened = null),
    ...opts,
  });
};

document.addEventListener('keydown', e => {
  if (!S.user || e.altKey || e.isComposing) return;
  const el = document.activeElement,
    combo = (e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === 'k',
    slash = e.key === '/' && !e.ctrlKey && !e.metaKey && !isTyping(el);
  if ((!combo && !slash) || el!.closest('.xterm')) return; // no terminal, Ctrl+K é do próprio terminal
  if (combo) e.preventDefault(); // senão o navegador leva para a busca dele
  if (opened) return combo ? void opened.close() : undefined;
  if (document.querySelector('.modal')) return; // há um formulário aberto: não troca de tela por cima dele
  e.preventDefault();
  EXTRA.search();
});
