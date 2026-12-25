/* Botão "Nova aplicação": a equipe vai para o cadastro completo; o Responsável por uma organização, para o guiado. */
import { h } from '../../core/dom.js';
import { orgCanCreate, staff } from '../../core/state.js';

const newAppLink = () =>
  (staff('dev') || orgCanCreate()) && h('a', { class: 'btn pri', href: staff('dev') ? '#/apps/new' : '#/start' }, 'Nova aplicação');

export { newAppLink };
