/* Lugares do painel citados em textos: "Configurações, Avisos" vira link para lá, e `comando` vira código.
   O servidor escreve os nomes do mesmo jeito; tests/panel/test_places.py confere se todos existem. */
import type { Kid } from './types';
import { h } from './dom';
import { can, isClient } from './state';

// nome no texto: [endereço, quem pode abrir]
const PLACES: Record<string, any> = {
  'Configurações, Minha conta': ['#/settings/conta', 'viewer'],
  'Configurações, Acessibilidade': ['#/settings/acessibilidade', 'viewer'],
  'Configurações, Avisos': ['#/settings/avisos', 'viewer'],
  'Configurações, Terminal web': ['#/settings/terminal', 'admin'],
  'Configurações, Marca': ['#/settings/marca', 'admin'],
  'Configurações, Sobre': ['#/settings/sobre', 'viewer'],
  'Regras de segurança, Exceções': ['#/devsecops/waivers', 'admin'],
  'Rede, Redes': ['#/network/redes', 'viewer'],
  'Rede, Domínios': ['#/network/dominios', 'viewer'],
  'Rede, Ajustes': ['#/network/ajustes', 'viewer'],
  'Verificações automáticas': ['#/checks', 'viewer'],
  'Pipeline padrão': ['#/pipeline', 'viewer'],
  'Integrações, GitHub e GitLab': ['#/integrations/codigo', 'viewer'],
  'Integrações, Docker Hub e registries': ['#/integrations/registries', 'admin'],
  'Integrações, Canais de aviso': ['#/integrations/canais', 'admin'],
  'Integrações, Assistente de IA': ['#/integrations/ia', 'admin'],
  'Integrações, Grafana e Prometheus': ['#/integrations/monitoramento', 'viewer'],
  'Acesso e login': ['#/access', 'admin'],
  'Cofres de segredos': ['#/vaults', 'admin'],
  'Variáveis comuns': ['#/groups', 'viewer'],
  'Backups, Ajustes': ['#/backups/ajustes', 'admin'],
  'Catálogo, Instalados': ['#/catalog/installed', 'admin'],
};
const RX = new RegExp('(' + Object.keys(PLACES).join('|') + '|`[^`]+`)');

function piece(part: string) {
  if (part.length > 2 && part.startsWith('`') && part.endsWith('`')) return h('code', {}, part.slice(1, -1));
  const place = PLACES[part];
  return place && !isClient() && can(place[1]) ? h('a', { class: 'ul', href: place[0] }, part) : part;
}

/** Texto com os lugares e os comandos já montados. Aceita qualquer conteúdo; só mexe em texto puro. */
const linked = (text: Kid): Kid => (typeof text === 'string' ? text.split(RX).filter(Boolean).map(piece) : text);

export { linked, PLACES };
