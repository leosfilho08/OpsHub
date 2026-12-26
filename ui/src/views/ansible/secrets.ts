/* Ansible: aba Segredos. */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { count } from '../../core/format';
import { render } from '../../core/router';
import { secret } from '../../core/secret';
import { dataTable } from '../../core/table';
import { alertBox, ask, badge, btn, copy, divider, drawer, field, item, menu } from '../../core/ui';

// vêm de outro serviço, então não dá para o painel inventar um valor
const FROM_OUTSIDE = ['panel_repo_token', 'panel_api_token', 'backup_s3_access_key', 'backup_s3_secret_key', 'k3s_token'];
const SHOW_FOR = 30000;

function showValue(s, value, note, timed?) {
  const close = drawer(
    s.label,
    note,
    h(
      'div',
      {},
      h('div', { class: 'keybox mono' }, value),
      h(
        'div',
        { class: 'mt3' },
        btn('Copiar', () => copy(value), 'pri', { icon: 'copy' }),
      ),
    ),
  );
  if (timed) setTimeout(close, SHOW_FOR);
}

function edit(s) {
  const input = secret({ saved: s.set, placeholder: 'cole ou digite o valor', label: s.label });
  drawer(
    s.set ? 'Substituir: ' + s.label : 'Definir: ' + s.label,
    s.help,
    field('Valor', input, '', 'Letras, números e símbolos seguros, sem espaço, aspas, $, crase ou barra invertida. É guardado cifrado.'),
    {
      okLabel: 'Guardar',
      onOk: async () => {
        if (!input.value) return false;
        if (!(await act(() => api('PUT', '/api/ansible/secrets', { set: { [s.key]: input.value } }), 'Segredo guardado'))) return false;
        render();
      },
    },
  );
}

async function generate(s) {
  if (s.set && !(await ask('Já existe um valor. Gerar um novo substitui o atual. Continuar?'))) return;
  const r = await act(() => api('POST', '/api/ansible/secrets/generate', { key: s.key }));
  if (!r) return;
  render();
  showValue(s, r.value, 'Anote agora: o valor já está guardado e não volta a aparecer sozinho.');
}

async function reveal(s) {
  if (!(await ask('Mostrar o valor? Fica registrado na auditoria.'))) return;
  const r = await act(() => api('GET', '/api/ansible/secrets/' + s.key));
  if (r) showValue(s, r.value, 'Esta janela fecha sozinha em 30 segundos.', true);
}

async function clear(s) {
  if (!(await ask(`Apagar o segredo "${s.label}"? O Ansible deixa de receber este valor.`))) return;
  if (await act(() => api('PUT', '/api/ansible/secrets', { clear: [s.key] }), 'Apagado')) render();
}

export async function tabSegredos(cfg) {
  const missing = cfg.secrets.filter(s => s.required && !s.set);
  return {
    node: h(
      'div',
      {},
      missing.length > 0 &&
        h(
          'div',
          { class: 'mb5' },
          alertBox(
            'warn',
            `${missing.length === 1 ? 'Falta' : 'Faltam'} ${count(missing.length, 'segredo obrigatório', 'segredos obrigatórios')}`,
            missing.map(s => s.label).join(', '),
          ),
        ),
      dataTable({
        key: 'ansible-secrets',
        rows: cfg.secrets,
        size: 25,
        search: s => s.label + ' ' + s.help,
        placeholder: 'Buscar segredo',
        columns: [
          {
            name: 'Segredo',
            sort: s => s.label,
            cell: s => [h('b', { class: 'block' }, s.label), h('span', { class: 'hint' }, s.help)],
          },
          {
            name: 'Estado',
            sort: s => (s.set ? 2 : s.required ? 0 : 1),
            cell: s =>
              s.set ? badge('success', 'definido') : badge(s.required ? 'failed' : 'skipped', s.required ? 'obrigatório' : 'opcional'),
          },
          {
            name: '',
            cls: 'act',
            cell: s =>
              cfg.can_edit && [
                btn(s.set ? 'Substituir' : 'Definir', () => edit(s), 'sm'),
                menu(
                  'Mais ações de ' + s.label,
                  !FROM_OUTSIDE.includes(s.key) && item('refresh', 'Gerar valor forte', () => generate(s)),
                  s.set && item('eye', 'Mostrar o valor', () => reveal(s)),
                  s.set && [divider(), item('trash', 'Apagar', () => clear(s), { danger: true })],
                ),
              ],
          },
        ],
      }),
      h(
        'details',
        { class: 'adv mt4' },
        h('summary', {}, 'Como os segredos são protegidos'),
        h(
          'ul',
          { class: 'muted' },
          [
            'Ficam cifrados no banco do painel e nunca entram em histórico de versões, log, linha de comando ou variável de ambiente.',
            'Na execução viram um arquivo temporário que só o painel lê, apagado ao terminar. O log tem os valores mascarados.',
            'Mostrar um valor exige administrador e fica na auditoria (só o nome, nunca o valor).',
          ].map(x => h('li', {}, x)),
        ),
      ),
    ),
    poll: false,
  };
}
