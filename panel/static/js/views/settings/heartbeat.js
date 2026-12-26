/* Configurações, Avisos: quem avisa quando o próprio OpsHub cai. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { ago, count } from '../../core/format.js';
import { render } from '../../core/router.js';
import { secret } from '../../core/secret.js';
import { alertBox, ask, badge, btn, ext, field, kv, modal, section, sel } from '../../core/ui.js';

const minutes = n => `A cada ${count(n, 'minuto', 'minutos')}`;

function form(o) {
  const url = secret({ saved: o.on, placeholder: 'https://hc-ping.com/…', label: 'Endereço das visitas' }),
    every = sel(
      o.choices.map(n => [n, minutes(n)]),
      o.every,
    );
  modal(
    'Aviso de queda do OpsHub',
    h(
      'div',
      {},
      h(
        'ol',
        { class: 'howto' },
        h(
          'li',
          {},
          'Crie uma conta grátis no ',
          ext('https://healthchecks.io', 'Healthchecks.io'),
          ', ou um monitor do tipo Push no Uptime Kuma, se ele roda em outro computador.',
        ),
        h('li', {}, 'Lá, escolha quem recebe o aviso e o mesmo intervalo daqui, com alguns minutos de folga.'),
        h('li', {}, 'Copie o endereço que o serviço mostra e cole abaixo.'),
      ),
      field('Endereço das visitas', url, '', 'Vale como senha: quem tem o endereço consegue fingir que o painel está no ar.'),
      field('De quanto em quanto tempo', every),
    ),
    async () => {
      const body = { url: url.value.trim(), every: Number(every.value) };
      if (!(await act(() => api('PUT', '/api/heartbeat', body), 'Aviso de queda ligado'))) return false;
      render();
    },
    'Testar e ligar',
  );
}

async function turnOff() {
  if (!(await ask('Desligar o aviso de queda? Pause também o monitor no serviço de fora, senão ele vai achar que o OpsHub caiu.'))) return;
  if (await act(() => api('DELETE', '/api/heartbeat'), 'Aviso de queda desligado')) render();
}

export function heartbeatSection(o) {
  const about = 'Com o painel fora do ar, nenhum canal daqui funciona. Um serviço de fora percebe a falta dele e avisa.';
  if (!o.on)
    return section(
      'Se o próprio OpsHub cair',
      about,
      alertBox(
        'warn',
        'Ninguém avisa se o painel sair do ar',
        'Leva uns cinco minutos para ligar, e é grátis.',
        btn('Ligar aviso', () => form(o), 'pri'),
      ),
    );
  return section(
    'Se o próprio OpsHub cair',
    about,
    o.error && alertBox('bad', 'A última visita falhou', o.error),
    kv({
      Situação: badge(o.error ? 'failed' : 'success', o.error ? 'com falha' : 'ligado'),
      'Quem avisa': o.where,
      Visitas: minutes(o.every).toLowerCase(),
      Última: o.last ? ago(o.last) : 'ainda não houve desde que o painel ligou',
    }),
    h(
      'div',
      { class: 'row mt4' },
      btn('Mudar', () => form(o)),
      btn('Desligar', turnOff, 'ghost dan'),
    ),
  );
}
