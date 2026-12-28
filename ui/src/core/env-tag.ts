/* Etiqueta do ambiente: produção, teste ou prévia de um PR. Sem cor de propósito, porque cor aqui só diz estado. */
import type { App } from './types';
import { h } from './dom';

export const ENVIRONMENTS = { prod: 'Produção', test: 'Teste', preview: 'Prévia de PR' };

export const envOf = (a: App): keyof typeof ENVIRONMENTS => (a.environment === 'test' ? 'test' : a.preview_of ? 'preview' : 'prod');

export const envTag = (a: App) => {
  const env = envOf(a);
  return h(
    'span',
    { class: 'env env-' + env },
    h('span', { class: 'sr-only' }, 'ambiente: '),
    env === 'preview' && a.pr_number ? 'Prévia do PR #' + a.pr_number : ENVIRONMENTS[env],
  );
};
