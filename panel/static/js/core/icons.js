/* Ícones do menu. Cada tela pode registrar o seu em IC. */
import { svg } from './dom.js';

const IC = {
  '#/infra': 'M12 2l9 5v10l-9 5-9-5V7z M12 12l9-5 M12 12v10 M12 12L3 7',
  '#/clients':
    'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2 M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M22 21v-2a4 4 0 0 0-3-3.9 M16 3.1a4 4 0 0 1 0 7.8',
  '#/': 'M3 3h7v9H3z M14 3h7v5h-7z M14 12h7v9h-7z M3 16h7v5H3z',
  '#/apps': 'M21 8l-9-5-9 5v8l9 5 9-5z M3 8l9 5 9-5 M12 13v8',
  '#/diagram': 'M6 3h5v5H6z M13 16h5v5h-5z M3 16h5v5H3z M8.5 8v4h7v4 M8.5 12v4',
  '#/docker': 'M12 3l9 5-9 5-9-5z M3 13l9 5 9-5',
  '#/databases': 'M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3z M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6 M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3',
  '#/backups': 'M3 4h18v4H3z M5 8v12h14V8 M10 12h4',
  '#/groups': 'M21 2l-9.6 9.6 M15.5 7.5l3 3 M7.5 21a5.5 5.5 0 1 1 3.9-9.4',
  '#/servers': 'M3 4h18v6H3z M3 14h18v6H3z M7 7h.01 M7 17h.01',
  '#/monitoring': 'M22 12h-4l-3 9L9 3l-3 9H2',
  '#/checks': 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z M8.5 12l2.5 2.5L16 9.5',
  '#/security': 'M5 11h14v10H5z M8 11V7a4 4 0 0 1 8 0v4',
  '#/vaults': 'M4 4h16v15H4z M6 19v2 M18 19v2 M12 9a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z M12 14v2 M7 8v7',
  '#/github': 'M6 3v12 M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M18 9a9 9 0 0 1-9 9',
  '#/doctor': 'M22 11.1V12a10 10 0 1 1-5.9-9.1 M22 4L12 14l-3-3',
  '#/inbox': 'M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9 M13.7 21a2 2 0 0 1-3.4 0',
  '#/ansible': 'M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18v3h3l6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z',
  '#/audit': 'M8 6h13 M8 12h13 M8 18h13 M3 6h.01 M3 12h.01 M3 18h.01',
  '#/users':
    'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2 M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M22 21v-2a4 4 0 0 0-3-3.9 M16 3.1a4 4 0 0 1 0 7.8',
  '#/settings': 'M4 21v-7 M4 10V3 M12 21v-9 M12 8V3 M20 21v-5 M20 12V3 M1 14h6 M9 8h6 M17 16h6',
  a11y: 'M12 3a1.6 1.6 0 1 0 0 3.2A1.6 1.6 0 0 0 12 3z M4 9l8 1.5L20 9 M12 10.5V15 M12 15l-3.5 6 M12 15l3.5 6',
  more: 'M4 6h16 M4 12h16 M4 18h16',
};

const icon = k => {
  const s = svg('svg', {
    viewBox: '0 0 24 24',
    width: 22,
    height: 22,
    fill: 'none',
    stroke: 'currentColor',
    'stroke-width': 1.8,
    'stroke-linecap': 'round',
    'stroke-linejoin': 'round',
    'aria-hidden': 'true',
  });
  s.append(svg('path', { d: IC[k] || IC.more }));
  return s;
};

export { IC, icon };
