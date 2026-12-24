/* Textos e números para leitura humana: datas, durações, tamanhos e rótulos de estado. */

const ICON = { success: '✓', failed: '✕', running: '●', warning: '!', skipped: '–', pending: '○', queued: '○', waiting: '⏸' };

const LABEL = {
  success: 'sucesso',
  failed: 'falhou',
  running: 'executando',
  warning: 'alerta',
  skipped: 'ignorado',
  pending: 'pendente',
  queued: 'na fila',
  waiting: 'aguardando aprovação',
  checked: 'validado',
  check_failed: 'validação falhou',
};

const ago = ts => {
  if (!ts) return '—';
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return 'agora há pouco';
  if (s < 3600) return Math.floor(s / 60) + ' min atrás';
  if (s < 86400) return Math.floor(s / 3600) + ' h atrás';
  return Math.floor(s / 86400) + ' d atrás';
};

const dur = (a, b) => {
  if (!a) return '—';
  const s = Math.round((b || Date.now() / 1000) - a);
  return s < 60 ? s + ' s' : Math.floor(s / 60) + ' min ' + (s % 60) + ' s';
};

const when = ts => (ts ? new Date(ts * 1000).toLocaleString('pt-BR') : '—');

const sha7 = s => (s || '').slice(0, 7) || '—';

const bytes = n =>
  n >= 2 ** 30
    ? (n / 2 ** 30).toFixed(1) + ' GB'
    : n >= 2 ** 20
      ? (n / 2 ** 20).toFixed(1) + ' MB'
      : n >= 1024
        ? Math.round(n / 1024) + ' KB'
        : (n || 0) + ' B';

const money = v => 'R$ ' + (Number(v) || 0).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

const safeLink = l => (/^#\/(?!.*\.\.)[A-Za-z0-9/_.-]{0,120}$/.test(l || '') ? l : '');

// Estado da aplicação calculado pelo servidor (panel/appstate.py): [classe do selo, texto, prioridade na visão geral]
const APP_STATE = {
  down: ['failed', 'fora do ar', 0],
  failed: ['failed', 'pipeline falhou', 0],
  waiting: ['warning', 'aguardando aprovação', 1],
  running: ['running', 'pipeline rodando', 2],
  checking: ['info', 'verificando', 3],
  live: ['success', 'no ar', 4],
  scheduled: ['success', 'agendada', 5],
  new: ['skipped', 'não publicada', 6],
};

/** Tem endereço para abrir no navegador? (worker e cron não têm) */
const hasUrl = a => a.kind === 'web' || a.kind === 'compose';

export { hasUrl, APP_STATE, ICON, LABEL, ago, bytes, dur, money, safeLink, sha7, when };
