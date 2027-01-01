/* Armazenamento: discos e pastas onde bancos e programas guardam dados. */
import { asError } from '../core/errors';
import { act, api } from '../core/api';
import { fill, h } from '../core/dom';
import { invalid, named, showInField } from '../core/form';
import { bytes, count, sentence } from '../core/format';
import { render } from '../core/router';
import { EXTRA, can } from '../core/state';
import { dataTable } from '../core/table';
import { alertBox, ask, badge, btn, divider, drawer, empty, field, head, item, mark, menu, meter, modal, toast } from '../core/ui';

const nameOf = path =>
  (path.split('/').filter(Boolean).pop() || 'disco')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 40)
    .padEnd(3, '0');

const diskText = p => (p.system_disk ? 'Disco do sistema' : p.device || p.mountpoint) + (p.free ? `, ${bytes(p.free)} livres` : '');
const UNMOUNTED =
  'Nenhum disco está montado neste caminho. Se você queria um disco separado, monte-o antes: a pasta ficaria no disco do sistema.';

/** Mostra a pasta que será criada com mais permissão e pede a senha do painel. `send(extra)` repete o pedido já autorizado. */
function authorize(plan, send) {
  const password = h('input', { type: 'password', autocomplete: 'current-password' });
  const close = modal(
    'Autorizar a criação da pasta',
    h(
      'form',
      {
        onsubmit: e => {
          e.preventDefault();
          e.target.closest('.card').querySelector('.modal-foot .pri').click();
        },
      },
      h('p', {}, `O painel não tem permissão para gravar em ${plan.parent}. Com a sua autorização, o Docker cria a pasta.`),
      h(
        'div',
        { class: 'kv mt4' },
        h('div', {}, 'Pasta nova'),
        h('div', { class: 'mono' }, plan.real),
        h('div', {}, 'Disco'),
        h('div', {}, diskText(plan)),
        h('div', {}, 'Dono da pasta'),
        h('div', {}, 'O mesmo usuário que roda o painel'),
      ),
      h('p', { class: 'hint mt4' }, 'Só o que falta nesse caminho é criado. Nada que já existe é alterado.'),
      plan.looks_unmounted && h('div', { class: 'mt4' }, alertBox('warn', 'O disco está montado?', UNMOUNTED)),
      h(
        'div',
        { class: 'mt4' },
        field('Sua senha da Opsteira', password, '', 'A senha com que você entra neste painel, não a do computador.'),
      ),
    ),
    async () => {
      if (!password.value) {
        return invalid(password, 'Digite a sua senha da Opsteira');
      }
      return (await send({ authorize: plan.real, password: password.value })) || false;
    },
    'Autorizar e criar',
  );
  return close;
}

/** Envia o pedido e trata as duas perguntas que o servidor pode devolver. Devolve true quando terminou. */
async function request(path, body, done) {
  try {
    await api('POST', path, body);
    done();
    return true;
  } catch (e) {
    const d = asError(e).data || {};
    if (d.need_system_disk && !d.plan.needs_permission) {
      const text = d.plan.looks_unmounted ? UNMOUNTED : 'Se ele encher, o computador inteiro pode parar.';
      if (await ask(`Usar o disco do sistema? ${text}`, { ok: 'Usar este disco' }))
        return request(path, { ...body, allow_system_disk: true }, done);
      return false;
    }
    // a janela de autorização já mostra o disco: aceitar ali vale para as duas coisas
    if (d.plan && d.plan.needs_permission && !body.password) {
      authorize(d.plan, extra => request(path, { ...body, allow_system_disk: true, ...extra }, done));
      return false;
    }
    if (!showInField(e)) toast(sentence(asError(e).message), true);
    return false;
  }
}

/** O que vai acontecer com a pasta escrita, antes de cadastrar. */
function preview(p) {
  if (p.problem) return mark('bad', sentence(p.problem));
  if (p.exists) return mark('ok', `A pasta já existe. ${diskText(p)}.`);
  if (p.looks_unmounted) return mark('warn', UNMOUNTED);
  return mark('ok', `A pasta não existe e a Opsteira vai criá-la${p.needs_permission ? ', com a sua autorização' : ''}. ${diskText(p)}.`);
}

/** `after` roda depois do cadastro; sem ele, a tela atual é atualizada. */
export async function addPlace(after?) {
  const [found, places] = await Promise.all([act(() => api('GET', '/api/storage/discover')), act(() => api('GET', '/api/storage'))]);
  const used = new Set((places || []).map(l => l.path)),
    disks = (found || []).filter(f => !f.blocked);
  // sugestão: o disco separado com mais espaço que ainda não foi cadastrado; sem ele, uma pasta no disco do sistema
  const roomy = f => f.system_disk || (f.device.startsWith('/dev/') && f.free > 10e9); // rede e partição pequena não são sugeridas
  const best = disks.filter(f => !used.has(f.suggestion) && roomy(f)).sort((a, b) => a.system_disk - b.system_disk || b.free - a.free)[0];
  const name = h('input', { placeholder: 'ssd1', autocomplete: 'off', oninput: () => (renamed = true) }),
    path = h('input', { placeholder: '/mnt/ssd1', class: 'mono', autocomplete: 'off', spellcheck: false }),
    says = h('div', { class: 'hint mt2 mb4', 'aria-live': 'polite' });
  named({ name });
  let renamed = false,
    timer,
    turn = 0;
  const look = async () => {
    const mine = ++turn,
      value = path.value.trim();
    if (!value) return fill(says);
    let out;
    try {
      out = preview(await api('POST', '/api/storage/check', { path: value }));
    } catch (e) {
      out = mark('bad', sentence(asError(e).message));
    }
    if (mine === turn) fill(says, out);
  };
  const changed = wait => {
    if (!renamed) name.value = path.value.trim() ? nameOf(path.value) : '';
    clearTimeout(timer);
    timer = setTimeout(look, wait);
  };
  path.oninput = () => {
    pick.value = '';
    changed(400);
  };
  const pick = h(
    'select',
    {
      onchange: () => {
        if (!pick.value) return;
        path.value = pick.value;
        changed(0);
      },
    },
    h('option', { value: '' }, disks.length ? 'Escolher um disco detectado' : 'Nenhum disco detectado'),
    disks.map(f =>
      h(
        'option',
        { value: f.suggestion },
        `${f.mountpoint}, ${f.fstype}, ${bytes(f.free)} livres de ${bytes(f.total)}${f.system_disk ? ' (disco do sistema)' : ''}`,
      ),
    ),
  );
  if (best) {
    pick.value = path.value = best.suggestion;
    changed(0);
  }
  const close = drawer(
    'Novo local de armazenamento',
    'Uma pasta deste computador. Se ela não existir, a Opsteira cria.',
    h(
      'div',
      {},
      field('Discos deste computador', pick),
      field('Pasta', path, '', 'Caminho completo. Os dados ficam na subpasta opsteira.'),
      says,
      field('Nome', name, '', 'Como este local aparece na hora de instalar.'),
    ),
    {
      okLabel: 'Cadastrar',
      onOk: async () => {
        await request('/api/storage', { name: name.value, path: path.value }, () => {
          close();
          toast('Local cadastrado');
          (after || render)();
        });
        return false; // quem fecha é o término, que pode vir da janela de autorização
      },
    },
  );
}

const createFolder = l =>
  request(`/api/storage/${l.id}/folder`, {}, () => {
    toast('Pasta criada');
    render();
  });

async function remove(l) {
  if (
    (await ask(`Remover o cadastro de ${l.name}? Os arquivos no disco não são apagados.`)) &&
    (await act(() => api('DELETE', '/api/storage/' + l.id), 'Cadastro removido'))
  )
    render();
}

const usage = l => (l.total ? (100 * (l.total - l.free)) / l.total : 0);

async function viewStorage() {
  const places = await api('GET', '/api/storage');
  const admin = can('admin');
  const add = () => btn('Novo local', () => addPlace(), 'pri', { icon: 'plus' });
  const table = dataTable({
    key: 'storage',
    rows: places,
    columns: [
      {
        name: 'Local',
        sort: l => l.name,
        cell: l => [
          h('div', { class: 'row' }, h('b', {}, l.name), l.system_disk && badge('warning', 'disco do sistema')),
          h('div', { class: 'hint mono wrap' }, l.path),
          !l.ok && h('div', {}, mark('bad', sentence(l.problem))),
          l.warning && h('div', {}, mark('warn', sentence(l.warning))),
        ],
      },
      {
        name: 'Disco',
        cell: l => (l.device ? [l.device, h('div', { class: 'hint' }, l.fstype)] : h('span', { class: 'muted' }, 'não encontrado')),
      },
      {
        name: 'Espaço',
        sort: usage,
        cell: l =>
          l.total > 0 && [
            `${bytes(l.free)} livres de ${bytes(l.total)}`,
            h('div', { class: 'mt2' }, meter(usage(l), 'Uso do disco de ' + l.name, usage(l) > 90 ? 'bad' : usage(l) > 80 ? 'warn' : '')),
          ],
      },
      {
        name: 'Em uso por',
        sort: l => l.in_use,
        cell: l => (l.in_use ? count(l.in_use, 'banco ou serviço', 'bancos ou serviços') : h('span', { class: 'muted' }, 'nada')),
      },
      {
        name: '',
        cls: 'act',
        cell: l =>
          admin &&
          menu(
            'Ações de ' + l.name,
            l.missing && [item('plus', 'Criar a pasta', () => createFolder(l)), divider()],
            item('trash', 'Remover cadastro', () => remove(l), {
              danger: true,
              disabled: l.in_use > 0,
              title: l.in_use ? 'Há dados neste local' : null,
            }),
          ),
      },
    ],
    none: empty('Nenhum local cadastrado', 'Escolha o disco ou a pasta onde os bancos e programas devem guardar dados.', admin && add()),
  });
  return {
    node: h(
      'div',
      {},
      head('Armazenamento', 'Discos e pastas onde bancos e programas guardam os dados', admin && places.length > 0 && add()),
      table,
    ),
  };
}

EXTRA.views.storage = viewStorage;
