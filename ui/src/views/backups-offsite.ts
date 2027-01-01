/* Backups: a cópia cifrada fora deste servidor (nuvem compatível com S3, outro servidor ou pasta de outro disco). */
import { act, api, saveText } from '../core/api';
import { h } from '../core/dom';
import { ago, bytes, count, when } from '../core/format';
import { render } from '../core/router';
import { secret } from '../core/secret';
import { alertBox, ask, badge, btn, drawer, empty, ext, field, item, kv, menu, modal, section, segments, sel, toast } from '../core/ui';

const KINDS = [
  ['s3', 'Nuvem (S3)'],
  ['server', 'Outro servidor'],
  ['folder', 'Pasta'],
];
// [nome, endereço, região, onde criar as chaves]
const CLOUDS = [
  [
    'AWS S3',
    'https://s3.sa-east-1.amazonaws.com',
    'sa-east-1',
    'https://docs.aws.amazon.com/pt_br/IAM/latest/UserGuide/id_credentials_access-keys.html',
  ],
  ['Cloudflare R2', 'https://ID-DA-CONTA.r2.cloudflarestorage.com', 'auto', 'https://developers.cloudflare.com/r2/api/tokens/'],
  [
    'Backblaze B2',
    'https://s3.us-west-004.backblazeb2.com',
    'us-west-004',
    'https://www.backblaze.com/docs/cloud-storage-s3-compatible-app-keys',
  ],
];
const FILE_KIND = { database: 'banco', volume: 'volume', service: 'serviço', panel: 'painel' };
const LETTERS = 'abcdefghjkmnpqrstuvwxyz23456789'; // sem as que se confundem no papel

function newPassphrase() {
  const values = [...crypto.getRandomValues(new Uint32Array(24))].map(n => LETTERS[n % LETTERS.length]);
  return values.join('').match(/.{4}/g)!.join('-');
}

async function downloadKit() {
  const r = await act(() => api('POST', '/api/offsite/kit'));
  if (r) saveText('folha-de-recuperacao.txt', r.text);
}

const offerKit = () =>
  modal(
    'Guarde a folha de recuperação',
    h(
      'div',
      {},
      h('p', {}, 'Ela traz o endereço, as chaves e a senha da cópia. É o único jeito de abrir as cópias se este servidor for perdido.'),
      h('p', { class: 'muted' }, 'Guarde fora daqui: em um gerenciador de senhas ou impressa. Dá para baixar de novo nesta tela.'),
    ),
    downloadKit,
    'Baixar folha',
  );

function form(o) {
  const old = o.config || {};
  let kind = old.kind || 's3';
  const input = (value, placeholder, more) => h('input', { value: value ?? '', placeholder, autocomplete: 'off', ...more });
  const mono = { class: 'mono' };
  const endpoint = input(old.endpoint, 'https://s3.sa-east-1.amazonaws.com', { ...mono, inputmode: 'url' }),
    region = input(old.region, 'sa-east-1', mono),
    bucket = input(old.bucket, 'meu-bucket', mono),
    prefix = input(old.prefix ?? 'opsteira', 'opsteira', mono),
    access = input(old.access_key, 'AKIA…', mono),
    key = secret({ saved: o.has_secret, placeholder: 'chave secreta', label: 'Chave secreta' }),
    server =
      o.servers.length > 0 &&
      sel(
        o.servers.map(s => [s.id, `${s.name} (${s.host})`]),
        old.server_id,
      ),
    remote = input(old.kind === 'server' ? old.path : 'opsteira-backup', 'opsteira-backup', mono),
    folder = input(old.kind === 'folder' ? old.path : '', '/mnt/backup-externo/opsteira', mono),
    keep = input(o.keep || 14, '14', { type: 'number', min: 1, max: 365 }),
    pass = secret({ saved: o.on, placeholder: 'pelo menos 12 letras ou números', label: 'Senha da cópia' });
  const parts = {
    s3: h(
      'div',
      { class: 'stack' },
      h(
        'p',
        { class: 'row' },
        h('span', { class: 'muted' }, 'Preencher para'),
        CLOUDS.map(([name, url, reg]) =>
          h('button', { type: 'button', class: 'btn sm', onclick: () => ((endpoint.value = url), (region.value = reg)) }, name),
        ),
      ),
      field('Endereço do serviço', endpoint, '', 'Também serve MinIO e outros que falam S3.'),
      h('div', { class: 'grid g2' }, field('Região', region), field('Bucket', bucket)),
      field('Pasta no bucket', prefix, '', 'Use uma pasta para cada instalação da Opsteira.'),
      field('Chave de acesso', access),
      field('Chave secreta', key),
      h(
        'p',
        { class: 'hint' },
        'Crie uma chave só para isto, com acesso só a este bucket. Como criar: ',
        CLOUDS.flatMap(([name, , , doc], i) => [i > 0 && ' · ', ext(doc, name)]),
      ),
    ),
    server: h(
      'div',
      { class: 'stack' },
      server
        ? field('Servidor', server, '', 'O painel usa a mesma chave SSH que já usa para falar com ele.')
        : alertBox('warn', 'Nenhum outro servidor cadastrado', [
            'Cadastre um em ',
            h('a', { href: '#/servers' }, 'Infraestrutura, Servidores'),
            '.',
          ]),
      field('Pasta no servidor', remote, '', 'Sem barra no começo, fica na pasta do usuário SSH.'),
    ),
    folder: h('div', {}, field('Pasta', folder, '', 'De um disco externo ou de rede já montada neste computador.')),
  };
  const show = k => {
    kind = k;
    for (const [name, node] of Object.entries(parts)) node.hidden = name !== k;
  };
  show(kind);
  const body = h(
    'div',
    { class: 'stack' },
    field('Onde guardar', segments('Onde guardar', KINDS, kind, show)),
    Object.values(parts),
    field(
      'Senha da cópia',
      h(
        'div',
        { class: 'pass-row' },
        pass,
        btn('Gerar', () => {
          pass.value = newPassphrase();
          if (!pass.classList.contains('show')) pass.querySelector('button')!.click();
        }),
      ),
      '',
      'Os arquivos saem daqui cifrados com ela. Sem a senha, ninguém abre as cópias.',
    ),
    field('Quantas cópias guardar de cada item', keep),
  );
  const values = () => ({
    kind,
    keep: Number(keep.value),
    passphrase: pass.value,
    ...(kind === 's3' && {
      endpoint: endpoint.value,
      region: region.value,
      bucket: bucket.value,
      prefix: prefix.value,
      access_key: access.value,
      secret_key: key.value,
    }),
    ...(kind === 'server' && { server_id: server ? Number(server.value) : 0, path: remote.value }),
    ...(kind === 'folder' && { path: folder.value }),
  });
  drawer('Cópia fora deste servidor', 'Antes de salvar, o painel grava, lê e apaga um arquivo de teste no lugar escolhido.', body, {
    okLabel: 'Testar e salvar',
    onOk: async () => {
      const sent = values();
      if (!(await act(() => api('PUT', '/api/offsite', sent), 'Cópia ligada. O primeiro envio já começou'))) return false;
      render();
      if (!o.on || sent.passphrase || sent.secret_key) offerKit();
    },
  });
}

async function showFiles() {
  const r = await act(() => api('GET', '/api/offsite/files'));
  if (!r) return;
  const bring = f => async () => {
    if (!(await act(() => api('POST', '/api/offsite/fetch', { file: f.file })))) return;
    toast('Trazendo o arquivo. Ele aparece no histórico quando chegar');
    close();
    render();
  };
  const row = f =>
    h(
      'tr',
      {},
      h('td', {}, h('b', {}, f.name), h('div', { class: 'hint' }, `${FILE_KIND[f.kind]} · ${when(f.created_at)}`)),
      h('td', { class: 'nowrap' }, bytes(f.size)),
      h('td', { class: 'act' }, f.here ? h('span', { class: 'muted' }, 'está aqui') : btn('Trazer', bring(f), 'sm')),
    );
  const close = drawer(
    'Cópias guardadas fora',
    r.files.length ? `${count(r.files.length, 'arquivo', 'arquivos')}, ${bytes(r.total)} no total` : '',
    r.files.length
      ? h('table', {}, h('tbody', {}, r.files.map(row)))
      : empty('Nenhuma cópia ainda', 'O primeiro envio acontece logo depois do próximo backup.'),
  );
}

const turnOff = async () => {
  const yes = await ask('Desligar a cópia fora do servidor? O que já está guardado lá não é apagado.', { ok: 'Desligar' });
  if (yes && (await act(() => api('DELETE', '/api/offsite'), 'Cópia desligada'))) render();
};
const sendNow = async () => (await act(() => api('POST', '/api/offsite/send'), 'Envio iniciado')) && render();
const dropOld = async () => {
  const yes = await ask('Desligar a cópia antiga? Os arquivos que já estão na pasta não são apagados.', { ok: 'Desligar' });
  if (yes && (await act(() => api('PUT', '/api/security/policy', { backup_copy_to: '' }), 'Cópia antiga desligada'))) render();
};

function status(o) {
  if (o.running === 'send') return badge('running', o.doing ? `enviando ${o.doing}` : 'enviando');
  if (o.running === 'fetch') return badge('running', 'trazendo de volta');
  if (o.error) return badge('failed', 'com erro');
  if (!o.last_at) return badge('info', 'ligada, nada enviado ainda');
  return badge('success', 'em dia');
}

export function offsiteSection(o) {
  const old =
    o.old_folder &&
    alertBox(
      o.on ? 'info' : 'warn',
      'A cópia antiga continua ligada',
      `Ela leva só o backup do painel, sem cifra, para ${o.old_folder}.`,
      btn('Desligar a antiga', dropOld, 'sm'),
    );
  const about = 'O último backup de cada banco, volume, serviço e do próprio painel vai cifrado para outro lugar.';
  if (!o.on)
    return section(
      'Cópia fora deste servidor',
      about,
      alertBox(
        'warn',
        'Desligada',
        'Se este computador for perdido, os backups vão junto.',
        btn('Ligar cópia', () => form(o), 'pri'),
      ),
      old,
    );
  return section(
    'Cópia fora deste servidor',
    about,
    o.error && alertBox('bad', 'O último envio falhou', `${o.error}. O painel tenta de novo sozinho.`),
    o.same_disk &&
      alertBox('warn', 'A pasta fica no mesmo disco dos backups', 'Se o disco falhar, as duas cópias somem. Monte outro disco nela.'),
    kv({
      Situação: status(o),
      Onde: o.where,
      'Última cópia': o.last_at ? ago(o.last_at) : 'ainda não houve',
      'Falta enviar': o.pending ? count(o.pending, 'item', 'itens') : 'nada',
      Guarda: count(o.keep, 'cópia de cada item', 'cópias de cada item'),
    }),
    h(
      'div',
      { class: 'row mt4' },
      btn('Enviar agora', sendNow, '', { disabled: !!o.running }),
      btn('Ver cópias', showFiles),
      btn('Folha de recuperação', downloadKit, '', { icon: 'download' }),
      menu(
        'Mais ações da cópia',
        item('edit', 'Mudar lugar ou senha', () => form(o)),
        item('stop', 'Desligar', turnOff, { danger: true }),
      ),
    ),
    old,
  );
}
