/* Cofres de segredos: conectar um cofre que já existe ou instalar um aqui. */
import { act, api } from '../core/api';
import { fill, h } from '../core/dom';
import { ago } from '../core/format';
import { render } from '../core/router';
import { icon } from '../core/icons';
import { EXTRA } from '../core/state';
import { secret } from '../core/secret';
import { alertBox, ask, badge, btn, chk, copy, divider, drawer, ext, field, head, item, kv, mark, menu, modal, sel } from '../core/ui';

const REGIONS = [
  ['us', 'Nuvem do Bitwarden (bitwarden.com)'],
  ['eu', 'Nuvem do Bitwarden na Europa (bitwarden.eu)'],
  ['self', 'Servidor próprio (Bitwarden ou Vaultwarden)'],
];

// [parte, nome, rótulo, dica, opcional]. `config` aparece na tela; `secrets` vai cifrado e nunca volta.
const BITWARDEN_PLACE = [
  ['config', 'region', 'Onde o cofre está'],
  ['config', 'url', 'Endereço do servidor', 'https://cofre.exemplo.com.br'],
];
const KINDS = {
  bitwarden: {
    label: 'Bitwarden ou Vaultwarden',
    about:
      'Usa uma conta do gerenciador de senhas. Crie uma conta só para o painel e compartilhe com ela apenas o necessário, em vez de usar a sua conta pessoal.',
    fields: [
      ...BITWARDEN_PLACE,
      ['config', 'email', 'E-mail da conta', 'painel@exemplo.com.br'],
      ['secrets', 'password', 'Senha mestra'],
      ['config', 'client_id', 'Chave de API: client_id (opcional)', 'user.'],
      ['secrets', 'client_secret', 'Chave de API: client_secret (opcional)'],
    ],
    note: 'A chave de API é necessária quando a conta usa verificação em duas etapas e, em geral, na nuvem do Bitwarden. Ela fica em Configurações da conta, Segurança, Chaves.',
  },
  bwsm: {
    label: 'Bitwarden Secrets Manager',
    about: 'Feito para programas, sem senha mestra. O plano grátis da nuvem do Bitwarden inclui este produto. O painel só lê.',
    fields: [...BITWARDEN_PLACE, ['secrets', 'access_token', 'Token de acesso da conta de máquina', '0.']],
    note: 'No Secrets Manager, crie uma conta de máquina, dê a ela acesso de leitura ao projeto e gere um token de acesso.',
  },
  openbao: {
    label: 'OpenBao ou HashiCorp Vault',
    about: 'Cofres para equipes de infraestrutura. O painel usa o motor KV, versão 2.',
    fields: [
      ['config', 'url', 'Endereço', 'https://bao.exemplo.com.br:8200'],
      ['config', 'mount', 'Motor KV', 'secret'],
      ['config', 'prefix', 'Pasta (opcional)', 'opsteira'],
      ['config', 'namespace', 'Namespace (opcional)', ''],
      ['config', 'role_id', 'AppRole: role_id', ''],
      ['secrets', 'secret_id', 'AppRole: secret_id'],
      ['secrets', 'token', 'ou Token', 'use só se não houver AppRole'],
    ],
    note: 'Prefira AppRole: o painel renova o acesso sozinho. Um token comum para de funcionar quando vence.',
  },
};

/* Formulário único para criar e alterar. */
async function vaultForm(old?) {
  const apps = await api('GET', '/api/apps');
  const name = h('input', { value: old?.name || '', placeholder: 'cofre-da-equipe', disabled: !!old });
  const kind = sel(
    Object.entries(KINDS).map(([k, v]) => [k, v.label]),
    old?.kind || 'bitwarden',
    !!old,
  );
  const [devBox, dev] = chk('Desenvolvedores podem usar este cofre nas variáveis', old ? old.dev_use : true);
  const [copyBox, keep] = chk('Guardar no painel uma cópia cifrada do último valor usado', old ? old.keep_copy : true);
  const scope = apps.map(a => [a.id, ...chk(a.name, old?.app_ids.includes(a.id))]);
  const area = h('div');
  let inputs: any[] = [];
  const paint = () => {
    const k = KINDS[kind.value];
    if (!k) return fill(area, h('p', { class: 'muted' }, 'Este cofre é administrado pelo próprio painel.'));
    inputs = k.fields.map(([part, key, label, hint]) => {
      const saved = old?.filled?.includes(key);
      const input =
        key === 'region'
          ? sel(REGIONS, old?.config.region || 'us')
          : part === 'secrets'
            ? secret({ saved, placeholder: hint || '', label })
            : h('input', {
                autocomplete: 'off',
                value: old?.config[key] || '',
                placeholder: saved ? 'guardado; deixe vazio para manter' : hint || '',
              });
      return { part, key, input, box: field(label, input) };
    });
    const region = inputs.find(i => i.key === 'region'),
      url = inputs.find(i => i.key === 'url');
    if (region) {
      const toggle = () => (url!.box.hidden = region.input.value !== 'self');
      region.input.onchange = toggle;
      toggle();
    }
    fill(
      area,
      h('p', { class: 'muted mt4 mb4' }, k.about),
      h(
        'div',
        { class: 'form' },
        inputs.map(i => i.box),
      ),
      h('p', { class: 'hint mt3 mb4' }, k.note),
    );
  };
  kind.onchange = paint;
  if (old?.hosted) kind.value = '';
  paint();
  const values = part =>
    Object.fromEntries(inputs.filter(i => i.part === part).map(i => [i.key, i.key === 'url' && i.box.hidden ? '' : i.input.value.trim()]));
  drawer(
    old ? `Cofre ${old.name}` : 'Conectar um cofre',
    'O painel testa a conexão antes de salvar. As senhas ficam cifradas e não voltam a aparecer.',
    h(
      'div',
      {},
      !old && h('div', { class: 'form' }, field('Nome no painel', name), field('Tipo', kind)),
      area,
      devBox,
      copyBox,
      h('p', { class: 'hint' }, 'Com a cópia, reiniciar uma aplicação continua funcionando mesmo com o cofre fora do ar.'),
      apps.length > 0 &&
        h(
          'details',
          { class: 'adv', open: !!old?.app_ids.length },
          h('summary', {}, 'Limitar a algumas aplicações', h('span', { class: 'hint' }, 'nenhuma marcada: todas podem usar')),
          h(
            'div',
            { class: 'in' },
            scope.map(s => s[1]),
          ),
        ),
    ),
    {
      okLabel: old ? 'Testar e salvar' : 'Testar e conectar',
      onOk: async () => {
        const body = {
          name: name.value.trim(),
          kind: kind.value,
          config: values('config'),
          secrets: values('secrets'),
          dev_use: dev.checked,
          keep_copy: keep.checked,
          app_ids: scope.filter(s => s[2].checked).map(s => s[0]),
        };
        const r = await act(
          () => (old ? api('PUT', `/api/vaults/${old.id}`, body) : api('POST', '/api/vaults', body)),
          'Cofre conectado e testado',
        );
        if (!r) return false;
        render();
      },
    },
  );
}

const showAccount = (r, note?) =>
  drawer(
    'Conta do cofre',
    'Para entrar no site do cofre e nos aplicativos do Bitwarden.',
    h(
      'div',
      {},
      kv({ 'E-mail': h('span', { class: 'mono wrap' }, r.email), 'Senha mestra': h('span', { class: 'mono wrap' }, r.password) }),
      h(
        'div',
        { class: 'mt4 mb4' },
        btn('Copiar senha', () => copy(r.password, 'Senha copiada'), 'pri', { icon: 'copy' }),
      ),
      alertBox('warn', 'Guarde a senha também fora daqui', 'Sem ela, ninguém abre os segredos.'),
      note && h('p', { class: 'hint mt3' }, note),
    ),
  );

function installForm() {
  const name = h('input', { value: 'cofre' }),
    domain = h('input', { placeholder: 'cofre.exemplo.com.br (opcional)' });
  modal(
    'Instalar um cofre aqui',
    h(
      'div',
      {},
      h(
        'p',
        { class: 'muted' },
        'O painel instala o Vaultwarden, um servidor livre e leve que funciona com os aplicativos do Bitwarden (não é um produto da Bitwarden). Ele cria a conta, conecta o painel, fecha os cadastros e faz backup todo dia.',
      ),
      h('div', { class: 'form' }, field('Nome', name), field('Domínio', domain)),
      h(
        'p',
        { class: 'hint' },
        'Com um domínio, a equipe acessa o cofre pelo navegador e pelo celular, com HTTPS do proxy do painel. Sem domínio, o painel usa o cofre normalmente, mas o site dele só abre neste computador.',
      ),
      h('p', { class: 'hint' }, 'A primeira instalação baixa cerca de 100 MB.'),
    ),
    async () => {
      const r = await act(() => api('POST', '/api/vaults/install', { name: name.value, domain: domain.value }), 'Cofre instalado');
      if (!r) return false;
      await render();
      showAccount(r, r.note);
    },
    'Instalar',
  );
}

/** Itens de menu do cofre instalado pelo próprio painel. */
function hostedItems(v) {
  const run = async (action, body, msg) => {
    const r = await act(() => api('POST', `/api/vaults/${v.id}/hosted/${action}`, body || {}), msg);
    if (r) render();
    return r;
  };
  const setDomain = () => {
    const d = h('input', { value: v.hosted.domain, placeholder: 'cofre.exemplo.com.br' });
    modal(
      'Domínio do cofre',
      field('Domínio (vazio para tirar)', d),
      async () => !!(await run('domain', { domain: d.value }, 'Domínio salvo')),
    );
  };
  const reveal = async () => {
    if (!(await ask('Mostrar a senha mestra do cofre? Isso fica registrado na auditoria.'))) return;
    const r = await act(() => api('POST', `/api/vaults/${v.id}/hosted/reveal`, {}));
    if (r) showAccount(r);
  };
  const signups = async () => {
    const open = !v.hosted.signups;
    const warning = 'Abrir os cadastros? Quem alcançar o endereço do cofre poderá criar uma conta. Feche depois que a equipe entrar.';
    if (open && !(await ask(warning))) return;
    await run('signups', { open }, open ? 'Cadastros abertos' : 'Cadastros fechados');
  };
  return [
    v.hosted.update && item('upload', 'Atualizar versão', () => run('update', {}, 'Cofre atualizado')),
    item('eye', 'Ver conta e senha', reveal),
    item('user', v.hosted.signups ? 'Fechar cadastros' : 'Abrir cadastros', signups),
    item('globe', 'Mudar domínio', setDomain),
    item('#/backups', 'Fazer backup agora', () => run('backup', {}, 'Backup do cofre feito')),
  ];
}

async function removeVault(v) {
  if (!v.hosted) {
    if (await ask(`Remover a conexão com ${v.name}? O cofre e os segredos dele não são apagados.`))
      act(() => api('DELETE', `/api/vaults/${v.id}`), 'Conexão removida').then(render);
    return;
  }
  const [box, wipe] = chk('Apagar também os segredos guardados (não dá para desfazer)', false);
  modal(
    `Remover ${v.name}`,
    h('div', {}, h('p', { class: 'muted' }, 'O servidor do cofre será desligado. Os backups já feitos continuam na página Backups.'), box),
    async () => {
      if (!(await act(() => api('DELETE', `/api/vaults/${v.id}${wipe.checked ? '?delete_data=1' : ''}`), 'Cofre removido'))) return false;
      render();
    },
    'Remover',
  );
}

const usageLinks = usage => {
  if (!usage.length) return 'nenhuma variável ainda';
  const places = [...new Map<string, any>(usage.map(u => [u.where, u])).values()];
  return h(
    'div',
    { class: 'row' },
    places.map(u => h('a', { href: u.link }, `${u.where} (${usage.filter(x => x.where === u.where).length})`)),
  );
};

function whoCanUse(v, apps) {
  const names = v.app_ids.map(id => apps.find(a => a.id === id)?.name).filter(Boolean);
  return (
    (v.dev_use ? 'administradores e desenvolvedores' : 'só administradores') +
    (names.length ? `, em ${names.join(', ')}` : ', em qualquer aplicação')
  );
}

function vaultRow(v, apps) {
  const check = async () => {
    await act(() => api('POST', `/api/vaults/${v.id}/check`, {}));
    render();
  };
  return h(
    'section',
    { class: 'it', 'aria-label': 'Cofre ' + v.name },
    h(
      'div',
      { class: 'it-p row' },
      h('span', { class: 'logo-box' }, icon('#/vaults')),
      h(
        'div',
        { class: 'grow' },
        h('b', { class: 'block' }, v.name),
        h('span', { class: 'hint' }, v.hosted ? 'Vaultwarden instalado aqui' : v.kind_label),
      ),
      badge(v.last_ok ? 'success' : 'failed', v.last_ok ? 'conectado' : 'sem resposta'),
      menu(
        'Ações de ' + v.name,
        item('refresh', 'Testar conexão', check),
        item('edit', 'Alterar', () => vaultForm(v)),
        v.hosted && [divider(), hostedItems(v)],
        divider(),
        item('trash', 'Remover', () => removeVault(v), { danger: true }),
      ),
    ),
    h(
      'div',
      { class: 'it-b' },
      !v.last_ok &&
        h(
          'div',
          { class: 'mb4' },
          alertBox('bad', 'O cofre não respondeu', `${v.last_message}. A configuração continua salva.`, btn('Tentar de novo', check, 'sm')),
        ),
      kv({
        'Última verificação': ago(v.last_check) + (v.last_ok ? `: ${v.last_message}` : ''),
        ...(v.hosted && {
          Endereço: ext(v.hosted.url, v.hosted.url),
          Cadastros: v.hosted.signups ? mark('warn', 'abertos: feche quando a equipe terminar de entrar') : 'fechados',
          'Último backup': v.hosted.last_backup ? ago(v.hosted.last_backup) : 'ainda não houve',
        }),
        'Quem pode usar': whoCanUse(v, apps),
        'Cópia no painel': v.keep_copy ? 'sim, cifrada' : 'não',
        'Usado por': usageLinks(v.usage),
      }),
    ),
  );
}

const choice = (title, text, items, action) =>
  h(
    'div',
    { class: 'card' },
    h('h2', {}, title),
    h('p', { class: 'muted' }, text),
    h(
      'div',
      { class: 'stack mt4 mb4' },
      items.map(i => h('div', {}, mark('ok', i))),
    ),
    action,
  );

EXTRA.views.vaults = async () => {
  const [list, apps] = await Promise.all([api('GET', '/api/vaults'), api('GET', '/api/apps')]);
  const some = list.length > 0;
  const install = btn('Instalar um cofre aqui', installForm, some ? '' : 'pri'),
    connect = btn('Conectar um cofre', () => vaultForm(), 'pri', some ? { icon: 'plus' } : {});
  return {
    node: h(
      'div',
      {},
      head(
        'Cofres de segredos',
        'Senhas e chaves fora do painel: a variável aponta para o segredo e o valor é lido na hora de publicar',
        some && [install, connect],
      ),
      some
        ? h(
            'div',
            { class: 'items' },
            list.map(v => vaultRow(v, apps)),
          )
        : h(
            'div',
            { class: 'grid g2' },
            choice(
              'Ainda não tenho um cofre',
              'O painel instala um Vaultwarden neste servidor e deixa tudo pronto.',
              [
                'Funciona com os aplicativos do Bitwarden no navegador e no celular',
                'Usa pouca memória',
                'Conta criada, cadastros fechados e backup diário',
              ],
              install,
            ),
            choice(
              'Já uso um cofre',
              'Conecte o que a equipe já tem. Os segredos continuam lá.',
              ['Bitwarden, na nuvem ou em servidor próprio, e Vaultwarden', 'Bitwarden Secrets Manager', 'OpenBao e HashiCorp Vault'],
              connect,
            ),
          ),
    ),
  };
};
