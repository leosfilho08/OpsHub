/* Peças comuns às abas de DevSecOps. */
import { badge } from '../../core/ui.js';

export const SEVS = [
  ['critical', 'só críticas'],
  ['high', 'altas e críticas'],
  ['medium', 'médias ou piores'],
];

export const sevBadge = s =>
  badge(
    { critical: 'failed', high: 'failed', medium: 'warning', low: 'info', info: 'skipped' }[s] || 'skipped',
    { critical: 'crítica', high: 'alta', medium: 'média', low: 'baixa', info: 'info' }[s] || s,
  );

export const days = ts => Math.max(0, Math.ceil((ts - Date.now() / 1000) / 86400));
