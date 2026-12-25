/* Lugares do painel citados em textos: "Configurações, Avisos" vira link para lá, e `comando` vira código.
   O servidor escreve os nomes do mesmo jeito; tests/panel/test_places.py confere se todos existem. */
import { h } from './dom.js';
import { can, isClient } from './state.js';

// nome no texto: [endereço, quem pode abrir]
const PLACES = {
  'Configurações, Minha conta': ['#/settings/conta', 'viewer'],
  'Configurações, Acessibilidade': ['#/settings/acessibilidade', 'viewer'],
  'Configurações, Plataforma': ['#/settings/plataforma', 'viewer'],
  'Configurações, Avisos': ['#/settings/avisos', 'admin'],
  'Configurações, Assistente de IA': ['#/settings/ia', 'admin'],
  'Configurações, Segurança e acesso': ['#/settings/seguranca', 'admin'],
  'Configurações, Marca': ['#/settings/marca', 'admin'],
  'Regras de segurança, Exceções': ['#/devsecops/waivers', 'admin'],
  'Regras de segurança, Registries': ['#/devsecops/registries', 'admin'],
  'Rede, Redes': ['#/network/redes', 'viewer'],
  'Rede, Domínios': ['#/network/dominios', 'viewer'],
  'Rede, Ajustes': ['#/network/ajustes', 'viewer'],
  'Verificações automáticas': ['#/checks', 'viewer'],
  'Pipeline padrão': ['#/pipeline', 'viewer'],
  'GitHub e GitLab': ['#/github', 'viewer'],
  'Acesso e login': ['#/access', 'admin'],
  'Cofres de segredos': ['#/vaults', 'admin'],
  'Variáveis comuns': ['#/groups', 'viewer'],
  'Catálogo, Instalados': ['#/catalog/installed', 'admin'],
};
const RX = new RegExp('(' + Object.keys(PLACES).join('|') + '|`[^`]+`)');

function piece(part) {
  if (part.length > 2 && part.startsWith('`') && part.endsWith('`')) return h('code', {}, part.slice(1, -1));
  const place = PLACES[part];
  return place && !isClient() && can(place[1]) ? h('a', { class: 'ul', href: place[0] }, part) : part;
}

/** Texto com os lugares e os comandos já montados. Aceita qualquer conteúdo; só mexe em texto puro. */
const linked = text => (typeof text === 'string' ? text.split(RX).filter(Boolean).map(piece) : text);

export { linked, PLACES };
