/* Textos e números para leitura humana: datas, durações, tamanhos e rótulos de estado. */

const ROLE = { admin: 'Administrador', dev: 'Desenvolvedor', viewer: 'Só leitura' };

const LABEL = {
  success: 'sucesso',
  failed: 'falhou',
  running: 'executando',
  warning: 'alerta',
  skipped: 'pulada',
  cancelled: 'cancelado',
  pending: 'pendente',
  queued: 'na fila',
  waiting: 'aguardando aprovação',
  checked: 'validado',
  check_failed: 'validação falhou',
  always: 'sempre roda',
  on: 'ligada',
  off: 'desligada',
  maybe: 'se houver teste',
};

/** Publicação que deu certo, mas com alguma etapa em aviso. `warnings` vem do servidor; com as etapas à mão, elas bastam. */
const warned = d => d.status === 'success' && (d.warnings || (d.stages || []).filter(s => s.status === 'warning' && !s.known).length) > 0;
/** O estado de uma publicação para cor e ícone, e o mesmo em palavras. */
const outcome = d => (warned(d) ? 'warning' : d.status);
const outcomeText = d => (warned(d) ? 'sucesso com avisos' : d.status === 'cancelled' ? 'cancelada' : LABEL[d.status] || d.status);

/** Limite de memória como o Docker escreve (512m, 1g) em palavras de gente. */
const memText = v => {
  const m = /^(\d+(?:\.\d+)?)\s*([kmg])b?$/i.exec(String(v ?? '').trim());
  return m ? `${m[1].replace('.', ',')} ${m[2].toUpperCase()}B` : String(v ?? '');
};

const ago = ts => {
  if (!ts) return '—';
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return 'agora há pouco';
  if (s < 3600) return Math.floor(s / 60) + ' min atrás';
  if (s < 86400) return Math.floor(s / 3600) + ' h atrás';
  const days = Math.floor(s / 86400);
  return days + (days === 1 ? ' dia atrás' : ' dias atrás');
};

const dur = (a, b?) => {
  if (!a) return '—';
  const s = Math.round((b || Date.now() / 1000) - a);
  return s < 60 ? s + ' s' : Math.floor(s / 60) + ' min ' + (s % 60) + ' s';
};

const when = ts => (ts ? new Date(ts * 1000).toLocaleString('pt-BR') : '—');

/** Endereço do repositório sem o https:// e sem o .git, e só o nome dele */
const repoPath = url => (url || '').replace(/^\w+:\/\/(www\.)?/, '').replace(/\.git$/, '');
const repoName = url => repoPath(url).split(/[/:]/).filter(Boolean).pop() || '';

const sha7 = s => (s || '').slice(0, 7) || '—';

/** Número no formato daqui: 4.5 vira "4,5" */
const num = (v, digits = 1) => (Number(v) || 0).toLocaleString('pt-BR', { maximumFractionDigits: digits });

const pct = (v, digits = 1) => num(v, digits) + '%';

/** Quantidade com a palavra certa: count(1, 'erro', 'erros') */
const count = (n: number, ...[one, many]: string[]) => `${num(n, 0)} ${n === 1 ? one : many}`;

/** Textos do servidor que chegam em minúscula, usados sozinhos numa linha */
const sentence = t => (typeof t === 'string' ? t.charAt(0).toUpperCase() + t.slice(1) : t);

const ENGINES = { postgres: 'PostgreSQL', mysql: 'MySQL', mariadb: 'MariaDB', mongo: 'MongoDB', redis: 'Redis' };
const engineName = e => ENGINES[e] || e;

const UNIT = {
  second: ['segundo', 'segundos'],
  minute: ['minuto', 'minutos'],
  hour: ['hora', 'horas'],
  day: ['dia', 'dias'],
  week: ['semana', 'semanas'],
  month: ['mês', 'meses'],
  year: ['ano', 'anos'],
};
const HEALTH = { healthy: 'saudável', unhealthy: 'sem saúde', 'health: starting': 'iniciando' };

/** Situação que o Docker escreve em inglês: "Up 5 minutes (healthy)" vira "há 5 minutos, saudável" */
function dockerStatus(text) {
  const time = String(text || '').match(/(\d+|About an?|Less than a) (second|minute|hour|day|week|month|year)s?/),
    code = String(text || '').match(/^(?:Exited|Restarting) \((\d+)\)/),
    health = String(text || '').match(/\((healthy|unhealthy|health: starting)\)/);
  const n = time && (Number(time[1]) || 1);
  return [
    code && code[1] !== '0' && 'código de erro ' + code[1],
    time && 'há ' + (time[1].startsWith('Less') ? 'menos de ' : '') + count(n, ...UNIT[time[2]]),
    health && HEALTH[health[1]],
  ]
    .filter(Boolean)
    .join(', ');
}

const bytes = n =>
  n >= 2 ** 30
    ? num(n / 2 ** 30) + ' GB'
    : n >= 2 ** 20
      ? num(n / 2 ** 20) + ' MB'
      : n >= 1024
        ? Math.round(n / 1024) + ' KB'
        : (n || 0) + ' B';

const money = v => 'R$ ' + (Number(v) || 0).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

const safeLink = l => (/^#\/(?!.*\.\.)[A-Za-z0-9/_.-]{0,120}$/.test(l || '') ? l : '');

// Estado da aplicação calculado pelo servidor (panel/appstate.py): [classe do selo, texto, prioridade na visão geral]
const APP_STATE = {
  down: ['failed', 'fora do ar', 0],
  failed: ['failed', 'publicação falhou', 0],
  waiting: ['warning', 'aguardando aprovação', 1],
  running: ['running', 'publicando', 2],
  checking: ['info', 'verificando', 3],
  live: ['success', 'no ar', 4],
  scheduled: ['success', 'agendada', 5],
  stopped: ['skipped', 'parada', 6],
  new: ['skipped', 'não publicada', 7],
};

/** Tem endereço para abrir no navegador? (worker e cron não têm) */
const hasUrl = a => a.kind === 'web' || a.kind === 'compose';

export {
  hasUrl,
  APP_STATE,
  ENGINES,
  LABEL,
  ROLE,
  ago,
  bytes,
  count,
  dockerStatus,
  dur,
  engineName,
  memText,
  money,
  num,
  outcome,
  outcomeText,
  pct,
  repoName,
  repoPath,
  sentence,
  safeLink,
  sha7,
  warned,
  when,
};
