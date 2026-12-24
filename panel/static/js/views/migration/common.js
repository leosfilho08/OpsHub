/* Peças comuns às telas de migração. */
import { badge } from '../../core/ui.js';

export const MIG_ST = {
  ok: ['success', 'ok'],
  erro: ['failed', 'erro'],
  nao_suportado: ['warning', 'sem suporte no simulador'],
  pulado: ['warning', 'pulado'],
  manual: ['neutral', 'manual'],
  pendente: ['neutral', 'pendente'],
  executando: ['running', 'executando'],
  revertido: ['neutral', 'revertido'],
};

export const MIG_RUN = {
  planejado: ['neutral', 'planejado'],
  executando: ['running', 'executando'],
  ensaio: ['running', 'ensaio'],
  ensaio_ok: ['success', 'ensaio ok'],
  concluido: ['success', 'concluído'],
  concluido_com_ressalvas: ['warning', 'concluído com ressalvas'],
  falhou: ['failed', 'falhou'],
  revertido: ['neutral', 'revertido'],
};

export const simName = endpoint => (endpoint === 'embutido' ? 'simulador do painel' : endpoint);

export const migBadge = (map, k) => {
  const [c, t] = map[k] || ['neutral', k];
  return badge(c, t);
};
