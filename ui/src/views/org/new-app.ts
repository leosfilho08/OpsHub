/* Botão "Nova aplicação": abre o guia de quatro etapas. O cadastro completo é uma das escolhas dele. */
import { h } from '../../core/dom';
import { orgCanCreate, staff } from '../../core/state';

/** main: falso quando a tela já tem uma ação mais urgente em azul. */
const newAppLink = (main = true) =>
  (staff('dev') || orgCanCreate()) && h('a', { class: 'btn' + (main ? ' pri' : ''), href: '#/start' }, 'Nova aplicação');

export { newAppLink };
