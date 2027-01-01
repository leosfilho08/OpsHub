/* Publicar na internet a partir de casa: o túnel da Cloudflare, do primeiro passo até desligar. */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { count } from '../../core/format';
import { render } from '../../core/router';
import { secret } from '../../core/secret';
import { can } from '../../core/state';
import { alertBox, ask, badge, btn, drawer, ext, field, kv, section, sel, toast } from '../../core/ui';

const LOOK = { healthy: 'success', degraded: 'warning', inactive: 'info', down: 'failed' };

const step = (n: number, title: string, ...body) =>
  h('li', {}, h('h3', { class: 'm0' }, `${n}. ${title}`), h('div', { class: 'mt2' }, body));

function openGuide() {
  const key = secret({ label: 'Chave da Cloudflare', placeholder: 'cole aqui' }),
    picked = h('div', { class: 'mt3', role: 'status' });
  let zone: HTMLSelectElement | null = null;
  const check = async () => {
    const names = await act(() => api('POST', '/api/tunnel/zones', { token: key.value }));
    if (!names) return;
    zone = sel(
      names.map(n => [n, n]),
      names[0],
    );
    picked.replaceChildren(
      field('Seu domínio', zone, '', 'As aplicações usam este domínio ou um nome antes dele, como loja.' + names[0] + '.'),
      alertBox('ok', 'A chave funciona', `${count(names.length, 'domínio encontrado', 'domínios encontrados')}. Agora é só ligar.`),
    );
  };
  drawer(
    'Publicar a partir de casa',
    'Uns 10 minutos, uma vez só. O plano grátis da Cloudflare basta.',
    h(
      'ol',
      { class: 'howto' },
      step(
        1,
        'Tenha um domínio na Cloudflare',
        h(
          'p',
          {},
          'Crie a conta e adicione o seu domínio. Se ele foi comprado em outro lugar, como o Registro.br, troque lá os servidores DNS pelos que a Cloudflare mostrar.',
        ),
        ext('https://dash.cloudflare.com/sign-up', 'Abrir a Cloudflare'),
      ),
      step(
        2,
        'Crie uma chave para a Opsteira',
        h('p', {}, 'Em “Create Token”, escolha “Create Custom Token” e dê estas três permissões:'),
        kv({ Account: 'Cloudflare Tunnel, Edit', 'Zone ': 'DNS, Edit', Zone: 'Zone, Read' }),
        h('p', { class: 'mt3' }, ext('https://dash.cloudflare.com/profile/api-tokens', 'Abrir a página das chaves')),
      ),
      step(3, 'Cole a chave aqui', field('Chave', key), h('div', { class: 'mt3' }, btn('Conferir a chave', check)), picked),
    ),
    {
      okLabel: 'Ligar o túnel',
      onOk: async () => {
        if (!zone) {
          toast('Confira a chave antes de ligar', true);
          return false;
        }
        if (!(await act(() => api('POST', '/api/tunnel', { token: key.value, zone: zone!.value }), 'Túnel ligado'))) return false;
        render();
      },
    },
  );
}

async function turnOff(t) {
  const names = t.hosts.length ? ` Estes endereços param de abrir pela internet: ${t.hosts.join(', ')}.` : '';
  if (!(await ask(`Desligar o túnel?${names} As aplicações continuam no ar neste computador.`, { ok: 'Desligar' }))) return;
  const r = await act(() => api('DELETE', '/api/tunnel'), 'Túnel desligado');
  if (r && r.left.length) toast('Ficou na Cloudflare, e precisa ser apagado lá: ' + r.left.join(', '), true);
  if (r) render();
}

/** O domínio já apontava para outro lugar: só troca com a pessoa mandando. */
export async function takeDomain(domain, t) {
  const yes = await ask(
    `Hoje ${domain} aponta para ${t.taken[domain]}. Trocar faz o domínio abrir a aplicação deste computador, e o que está no outro endereço deixa de abrir por ele.`,
    { ok: 'Trocar o DNS' },
  );
  if (yes && (await act(() => api('POST', '/api/tunnel/take', { domain }), 'Domínio apontado para o túnel'))) render();
}

export function tunnelSection(t) {
  const about = 'Um túnel da Cloudflare leva os visitantes até este computador. Não precisa de IP fixo nem de abrir portas no roteador.';
  if (!t.on)
    return section(
      'Publicar a partir de casa',
      about,
      h('p', {}, badge('skipped', 'desligado')),
      h('p', { class: 'hint' }, 'Os acessos passam pela Cloudflare, que limita cada envio de arquivo a 100 MB no plano grátis.'),
      can('admin') && h('div', { class: 'mt4' }, btn('Começar', openGuide)),
    );
  const taken = Object.keys(t.taken);
  return section(
    'Publicar a partir de casa',
    about,
    t.error && alertBox('bad', 'Não consegui atualizar a Cloudflare', t.error),
    taken.length > 0 &&
      alertBox(
        'warn',
        count(taken.length, 'domínio ainda aponta', 'domínios ainda apontam') + ' para outro lugar',
        `${taken.join(', ')}. Para usar aqui, escolha “Apontar para o túnel” no menu do domínio, na lista acima.`,
      ),
    t.deep.length > 0 &&
      alertBox(
        'warn',
        'Nome longo demais para o certificado grátis',
        `${t.deep.join(', ')}: use só um nome antes do domínio, como app.${t.zones[0]}.`,
      ),
    h(
      'div',
      { class: 'mt4' },
      kv({
        Situação: badge(LOOK[t.status] || 'info', t.word),
        'Domínios da conta': t.zones.join(', '),
        'No ar pelo túnel': t.hosts.length ? t.hosts.join(', ') : 'nenhum ainda: dê a uma aplicação um endereço com um destes domínios',
      }),
    ),
    can('admin') &&
      h(
        'div',
        { class: 'mt4' },
        btn('Desligar o túnel', () => turnOff(t), 'ghost dan'),
      ),
  );
}
