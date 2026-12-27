/* Botão "Nova aplicação": a equipe vai para o cadastro completo; o Responsável por uma organização, para o guiado. */
import { h } from '../../core/dom';
import { orgCanCreate, staff } from '../../core/state';

/** main: falso quando a tela já tem uma ação mais urgente em azul. */
const newAppLink = (main = true) =>
  (staff('dev') || orgCanCreate()) &&
  h('a', { class: 'btn' + (main ? ' pri' : ''), href: staff('dev') ? '#/apps/new' : '#/start' }, 'Nova aplicação');

export { newAppLink };
