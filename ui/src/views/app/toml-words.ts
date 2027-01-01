/* Sugestões do editor de código da pipeline: seções, chaves e valores aceitos, com o que cada um faz. tests/panel/test_pipedefaults.py confere com o painel. */
const YES = ['true', 'false'];

const SHARED = {
  deploy: {
    require_ci: ['esperar o CI do GitHub ou do GitLab', YES],
    approval: ['esperar um administrador aprovar', YES],
    backup: ['bancos e volumes, antes de publicar', YES],
  },
  security: { trivy: ['procurar vulnerabilidades na imagem', YES], trivy_block: ['vulnerabilidade crítica impede a publicação', YES] },
  test: {
    image: [
      'imagem em que os testes rodam',
      ['"node:22-alpine"', '"python:3.13-slim"', '"golang:1.24-alpine"', '"maven:3-eclipse-temurin-21"'],
    ],
    command: [
      'comando dos testes',
      ['"npm ci && npm test"', '"pip install -q -r requirements.txt pytest && pytest"', '"go test ./..."', '"mvn -q test"'],
    ],
  },
  release: { command: ['roda antes de publicar, como a migração do banco', ['"npm run migrate"', '"python manage.py migrate"']] },
  resources: { memory: ['limite por réplica', ['"256m"', '"512m"', '"1g"']], cpus: ['limite por réplica', ['"0.5"', '"1"', '"2"']] },
  stage: {
    name: ['nome da etapa', ['"lint"']],
    image: ['imagem em que a etapa roda', ['"node:22-alpine"', '"python:3.13-slim"', '"alpine:3"']],
    command: ['o que a etapa executa', ['"npm ci && npm run lint"']],
    allow_failure: ['falhar só avisa', YES],
  },
};

/** O que o opsteira.toml de uma aplicação aceita. */
const APP_WORDS = {
  ...SHARED,
  app: { port: ['porta do container', ['3000', '8080']], health_path: ['endereço que diz se está no ar', ['"/health"', '"/"']] },
  build: { context: ['pasta do código', ['"."']], dockerfile: ['caminho do Dockerfile', ['"Dockerfile"']] },
  security: { ...SHARED.security, policy: ['regras de segurança desta aplicação', ['"basic"', '"standard"', '"strict"']] },
  runtime: {
    read_only: ['disco do container só para leitura', YES],
    tmpfs: ['pastas temporárias em memória', ['["/tmp"]']],
    user: ['usuário dentro do container', ['"1000:1000"']],
    network_isolation: ['rede separada das outras aplicações', YES],
    pids_limit: ['máximo de processos', ['256']],
  },
  env: {},
};

/** O que a Pipeline padrão aceita. */
const DEFAULT_WORDS = {
  ...SHARED,
  deploy: {
    auto: ['publicar a cada commit', YES],
    window: ['dias e horas de publicar; vazio é a qualquer hora', ['"seg-sex 08:00-18:00"', '""']],
    ...SHARED.deploy,
    strategy: ['como a versão nova assume', ['"rolling"', '"canary"', '"bluegreen"']],
  },
  rollout: {
    steps: ['% do tráfego em cada passo', ['[10, 50]']],
    step_seconds: ['segundos por passo', ['30']],
    probes: ['requisições de teste por passo', ['20']],
    max_error_pct: ['acima disso a publicação é cancelada', ['5']],
    max_latency_ms: ['latência máxima (p95)', ['1500']],
    hold_seconds: ['observação final', ['30']],
  },
  rules: { locked: ['regras obrigatórias em todas as aplicações', ['["deploy.approval"]']] },
};

const SECTIONS = {
  app: 'porta e verificação de saúde',
  build: 'pasta e Dockerfile',
  deploy: 'liberação e publicação',
  env: 'variáveis comuns, nunca segredos',
  release: 'comando antes de publicar',
  resources: 'memória e CPU',
  rollout: 'troca gradual de tráfego',
  rules: 'o que nenhuma aplicação muda',
  runtime: 'proteções do container',
  security: 'vulnerabilidades',
  stage: 'etapa extra, pode repetir',
  test: 'testes',
};

/** Diz ao editor o que sugerir na posição do cursor. `words` é APP_WORDS ou DEFAULT_WORDS. */
const tomlWords = words => (before, above, asked) => {
  const title = [...above].reverse().find(l => l.trim().startsWith('['));
  const section = title && title.split('#')[0].replace(/[[\]\s]/g, '');
  const value = before.match(/^\s*([\w-]+)\s*=\s*([^\s#]*)$/);
  if (value) {
    const known = words[section]?.[value[1]];
    return known && { from: before.length - value[2].length, options: known[1].map(label => ({ label })), validFor: /^[^#]*$/ };
  }
  const word = before.match(/^\s*(\[{0,2}[\w-]*)$/);
  if (!word || (!word[1] && !asked)) return null;
  const from = before.length - word[1].length,
    titles = Object.keys(words)
      .sort()
      .map(name => ({ label: name === 'stage' ? '[[stage]]' : `[${name}]`, detail: SECTIONS[name] })),
    used = above.slice(above.lastIndexOf(title) + 1).map(l => l.split('=')[0].trim()),
    keys = Object.entries((!word[1].startsWith('[') && words[section]) || {})
      .filter(([k]) => !used.includes(k))
      .map(([k, [detail]]: [string, any]) => ({ label: k, detail, apply: `${k} = ` }));
  return { from, options: [...keys, ...titles], validFor: /^\[{0,2}[\w-]*\]{0,2}$/ };
};

export { APP_WORDS, DEFAULT_WORDS, tomlWords };
