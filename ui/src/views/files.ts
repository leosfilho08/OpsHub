/* Os arquivos de uma pasta guardada: andar por ela, ver, baixar e enviar. */
import { asError } from '../core/errors';
import { act, api, upload } from '../core/api';
import { fill, h } from '../core/dom';
import { ago, bytes } from '../core/format';
import { icon } from '../core/icons';
import { ask, btn, drawer, empty, iconBtn, modal, toast } from '../core/ui';

const TEXT =
  /\.(txt|log|md|csv|tsv|json|ya?ml|toml|ini|conf|cfg|env|xml|html?|css|m?js|ts|py|php|rb|go|rs|java|sh|sql|properties|service)$|^[^.]+$|^\.[^.]+$/i;
const TEXT_MAX = 256 * 1024;

/** Abre a gaveta com as pastas de uma aplicação ('app') ou de um aplicativo do Catálogo ('service'). */
export async function browseFiles(kind, id) {
  const base = `/api/files/${kind}/${id}`,
    info = await act(() => api('GET', base));
  if (!info) return;
  const place = h('nav', { class: 'files-at', 'aria-label': 'Onde você está' }),
    list = h('div', { class: 'files', 'aria-live': 'polite' }),
    status = h('p', { class: 'hint', role: 'status' }),
    pick = h('input', { type: 'file', hidden: true, 'aria-label': 'Arquivo para enviar' });
  let root = info.roots.length === 1 ? info.roots[0] : null,
    path = '';

  const query = (where, more = {}) => new URLSearchParams({ root: root.id, path: where, ...more }).toString();
  const under = name => (path ? path + '/' + name : name);
  const label = r => r.label + (r.where ? ` em ${r.where}` : '');

  const open = async (r, where = '') => {
    const before = [root, path];
    [root, path] = [r, where];
    const found = r && (await act(() => api('GET', `${base}/list?${query(where)}`)));
    if (r && !found) return void ([root, path] = before);
    draw(found);
  };

  const view = async (name, size) => {
    if (size > TEXT_MAX || !TEXT.test(name)) return save(name);
    const r = await act(() => api('GET', `${base}/text?${query(under(name))}`));
    if (r) modal(name, h('pre', { class: 'log' }, r.text || '(vazio)'));
  };

  // O navegador baixa direto para o disco, sem guardar o arquivo inteiro na memória da página.
  const save = name => {
    h('a', { href: `${base}/download?${query(under(name))}`, download: '' }).click();
    toast('Preparando o arquivo para baixar');
  };

  const send = async (file, replace = false) => {
    if (file.size > info.max) return toast(`Este arquivo tem ${bytes(file.size)}, e aqui cabem até ${bytes(info.max)}`, true);
    if (!file.size) return toast('Este arquivo está vazio', true);
    try {
      await upload(`${base}/upload?${query(path, { name: file.name, ...(replace && { replace: '1' }) })}`, file, sent => {
        status.textContent =
          sent < file.size ? `Enviando: ${Math.floor((sent / file.size) * 100)}% de ${bytes(file.size)}` : 'Guardando na pasta…';
      });
      toast('Enviado');
      await open(root, path);
    } catch (e) {
      status.textContent = '';
      if (!(asError(e).data && asError(e).data.exists)) return toast(asError(e).message, true);
      if (await ask(`Trocar ${file.name}? Já existe um arquivo com esse nome, e o conteúdo dele será perdido.`, { ok: 'Trocar' }))
        await send(file, true);
    }
    status.textContent = '';
  };
  pick.onchange = () => {
    const f = pick.files![0];
    pick.value = '';
    if (f) send(f);
  };

  const step = (text, go, here) =>
    here ? h('b', { 'aria-current': 'location' }, text) : h('button', { type: 'button', class: 'linkish', onclick: go }, text);

  const row = f =>
    h(
      'div',
      { class: 'file' },
      icon(f.dir ? 'folder' : 'file'),
      h(
        'button',
        { type: 'button', class: 'linkish grow', onclick: () => (f.dir ? open(root, under(f.name)) : view(f.name, f.size)) },
        f.name,
      ),
      h('span', { class: 'hint' }, f.dir ? '' : f.link ? 'atalho' : bytes(f.size), h('span', { class: 'when' }, ago(f.at))),
      iconBtn('download', 'Baixar ' + f.name, () => save(f.name), 'sm'),
    );

  const draw = found => {
    const steps = path ? path.split('/') : [];
    fill(
      place,
      info.roots.length > 1 && step('Pastas', () => open(null), !root),
      root && step(label(root), () => open(root), !path),
      steps.map((x, i) => step(x, () => open(root, steps.slice(0, i + 1).join('/')), i === steps.length - 1)),
    );
    sendBtn.hidden = allBtn.hidden = !root;
    if (!root)
      return fill(
        list,
        info.roots.map(r =>
          h(
            'div',
            { class: 'file' },
            icon('folder'),
            h('button', { type: 'button', class: 'linkish grow', onclick: () => open(r) }, label(r)),
          ),
        ),
      );
    fill(
      list,
      found.items.length ? found.items.map(row) : empty('Pasta vazia', 'O que for enviado aparece aqui.'),
      found.more && h('p', { class: 'hint mt3' }, 'Só os primeiros 1.000 itens aparecem. Baixe a pasta para ver tudo.'),
    );
  };

  const sendBtn = btn('Enviar arquivo', () => pick.click(), 'pri', { icon: 'upload' }),
    allBtn = btn('Baixar a pasta', () => save(''), '', { icon: 'download' });
  drawer(
    'Arquivos de ' + info.owner,
    'Ver, baixar e enviar ficam registrados na Auditoria.',
    info.roots.length
      ? h('div', {}, place, list, status, pick)
      : empty('Ainda não há arquivos', 'As pastas são criadas na primeira publicação.'),
    { foot: info.roots.length > 0 && [allBtn, sendBtn] },
  );
  if (info.roots.length) await open(root);
}
