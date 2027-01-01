/* Rede, Domínios: o endereço público do painel, usado em links de e-mail, avisos, webhooks e login com o Google. */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { render } from '../../core/router';
import { can } from '../../core/state';
import { alertBox, btn, copy, ext, field, iconBtn, kv, section, segments } from '../../core/ui';

/** O mesmo painel no IP da máquina, para o celular e os outros computadores da casa ou da empresa. */
export function lanSection({ on, ip, ips, chosen, url, grafana, why, fingerprint, apps }) {
  const put = async (body, done) => {
    if (await act(() => api('PUT', '/api/network/lan', body), done)) render();
  };
  const turn = want => put({ on: want }, want ? 'Aberto na rede local' : 'Fechado na rede local');
  const pick = h(
    'select',
    { onchange: () => put({ ip: pick.value }, 'IP salvo') },
    h('option', { value: '' }, 'Automático' + (chosen ? '' : ` (${ip})`)),
    ips.map(i => h('option', { value: i, selected: i === chosen }, i)),
  );
  const line = address =>
    h(
      'span',
      { class: 'row nw' },
      ext(address, address),
      iconBtn('copy', 'Copiar endereço', () => copy(address), 'sm'),
    );
  return section(
    'Rede local',
    'Abre o painel e as aplicações pelo IP desta máquina, por HTTPS, para o celular e os outros computadores da mesma rede.',
    on && url
      ? [
          kv({ Painel: line(url), ...(grafana && { Grafana: line(grafana) }) }),
          can('admin') && [
            h(
              'div',
              { class: 'fld mt4' },
              h('label', {}, 'Aplicações sem escolha própria'),
              segments(
                'Aplicações sem escolha própria',
                [
                  ['1', 'Na rede'],
                  ['0', 'Só nesta máquina'],
                ],
                apps ? '1' : '0',
                v => put({ apps: v === '1' }, 'Escolha salva'),
              ),
              h(
                'div',
                { class: 'hint' },
                'Cada aplicação pode ter a sua, em Configurar, Geral. Quem está na rede abre todas as que estiverem na rede.',
              ),
            ),
            (ips.length > 1 || chosen) && field('IP usado', pick, '', 'Esta máquina está em mais de uma rede.'),
          ],
          h('p', { class: 'hint mt3' }, 'Bancos de dados, Prometheus e Alertmanager continuam só nesta máquina.'),
          h(
            'details',
            { class: 'more mt3' },
            h('summary', {}, 'Tirar o aviso de segurança do navegador'),
            h(
              'p',
              { class: 'mt0' },
              'A conexão já é cifrada. O navegador avisa porque o certificado foi criado por este painel, e não por uma empresa conhecida. Para ele confiar, instale o certificado uma vez em cada aparelho:',
            ),
            h(
              'ul',
              {},
              h('li', {}, 'Windows: abra o arquivo, Instalar certificado, e escolha "Autoridades de Certificação Raiz Confiáveis".'),
              h('li', {}, 'Mac: abra o arquivo e, em Acesso às Chaves, marque "Sempre Confiar".'),
              h('li', {}, 'iPhone: abra o arquivo no Safari, instale o perfil em Ajustes e ligue em Geral, Sobre, Ajustes de Confiança.'),
              h('li', {}, 'Android: nas configurações do aparelho, em Segurança, escolha instalar um certificado de CA.'),
              h('li', {}, 'Linux e Firefox: importe em Certificados, Autoridades, nas configurações do navegador.'),
            ),
            h('p', { class: 'hint' }, 'Confira se a impressão digital (SHA-256) é esta: ', h('code', { class: 'wrap' }, fingerprint)),
            h('a', { class: 'btn', href: '/certificado.crt', download: 'opsteira.crt' }, 'Baixar o certificado'),
          ),
        ]
      : why
        ? alertBox('warn', 'Não dá para abrir na rede local', why[0].toUpperCase() + why.slice(1) + '.')
        : h('p', { class: 'mt0' }, 'Hoje o painel só abre nesta máquina. O endereço na rede será ', h('code', {}, ip), '.'),
    can('admin') &&
      (on || !why) &&
      h('div', { class: 'mt4' }, on ? btn('Fechar na rede local', () => turn(false)) : btn('Abrir na rede local', () => turn(true))),
  );
}

export function addressSection({ url, local }) {
  const input = h('input', {
    value: url,
    placeholder: 'https://painel.empresa.com.br',
    inputmode: 'url',
    autocomplete: 'off',
    disabled: !can('admin'),
  });
  const save = async () => {
    if (await act(() => api('PUT', '/api/notifications', { public_url: input.value }), 'Endereço salvo')) render();
  };
  return section(
    'Endereço do painel',
    'Aparece nos links de e-mails e avisos, recebe os webhooks do GitHub e do GitLab e serve para o login com o Google.',
    field('Endereço público', input),
    !url && h('div', { class: 'mt3' }, alertBox('warn', 'Sem endereço, os avisos chegam sem botões e os webhooks não funcionam')),
    local &&
      h(
        'div',
        { class: 'mt3' },
        alertBox(
          'warn',
          `${url} só abre no próprio computador do painel`,
          'No celular ou em outra máquina, os links não vão funcionar. Use o domínio ou o IP da rede.',
        ),
      ),
    can('admin') && h('div', { class: 'mt4' }, btn('Salvar endereço', save, 'pri')),
  );
}
