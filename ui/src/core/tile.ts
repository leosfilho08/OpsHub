/* Cartão de uma lista: logo, nome, situação, dois fatos e a próxima ação. O cartão inteiro leva ao item. */
import type { Kid } from './types';
import { appLogo } from './app-logo';
import { h } from './dom';

interface Tile {
  name: string;
  href: string;
  logo?: string;
  /** Embaixo do nome: a tecnologia, o motor do banco. */
  kind: Kid;
  badge: Kid;
  /** [nome, valor] de cada fato. */
  facts: ([string, Kid] | false | null | undefined)[];
  tags?: Kid;
  /** Menu no canto, para quem não tem botão à vista: o cartão fica sem rodapé. */
  menu?: Kid;
  actions?: Kid;
}

export const tile = ({ name, href, logo, kind, badge, facts, tags, actions, menu }: Tile) =>
  h(
    'article',
    { class: 'tile' },
    h(
      'div',
      { class: 'tile-h' },
      appLogo(name, logo),
      h('div', { class: 'grow' }, h('h2', {}, h('a', { href, title: name }, name)), h('div', { class: 'hint clip' }, kind)),
      badge,
      menu,
    ),
    h(
      'dl',
      {},
      (facts.filter(Boolean) as [string, Kid][]).map(([label, value]) => h('div', {}, h('dt', {}, label), h('dd', {}, value))),
    ),
    actions && h('div', { class: 'tile-f' }, h('div', { class: 'grow' }, tags), actions),
  );
