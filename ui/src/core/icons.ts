/* Ícones: um conjunto só, de traço, na grade de 24. O menu usa o endereço da tela como nome; as telas usam os nomes de baixo. */
import { svg } from './dom';

const IC: Record<string, string> = {
  // menu
  '#/': 'M3 3h7v9H3z M14 3h7v5h-7z M14 12h7v9h-7z M3 16h7v5H3z',
  '#/inbox': 'M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9 M13.7 21a2 2 0 0 1-3.4 0',
  '#/apps': 'M21 8l-9-5-9 5v8l9 5 9-5z M3 8l9 5 9-5 M12 13v8',
  '#/pipeline': 'M5 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M19 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M8 12h8 M12 9v6',
  '#/docker': 'M12 3l9 5-9 5-9-5z M3 13l9 5 9-5',
  '#/network':
    'M12 3a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z M5 16a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z M19 16a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z M12 8v4 M5 16v-4h14v4',
  '#/databases': 'M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3z M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6 M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3',
  '#/backups': 'M3 4h18v4H3z M5 8v12h14V8 M10 12h4',
  '#/catalog': 'M4 4h6v6H4z M14 4h6v6h-6z M4 14h6v6H4z M17 14v6 M14 17h6',
  '#/servers': 'M3 4h18v6H3z M3 14h18v6H3z M7 7h.01 M7 17h.01',
  '#/storage': 'M6 5h12l4 8v6H2v-6z M2 13h20 M6 16h.01 M10 16h.01',
  '#/diagram': 'M9 3h6v5H9z M3 16h6v5H3z M15 16h6v5h-6z M12 8v4 M6 16v-4h12v4',
  '#/infra': 'M8 7l-5 5 5 5 M16 7l5 5-5 5 M14 4l-4 16',
  '#/groups': 'M8 4H7a2 2 0 0 0-2 2v4l-2 2 2 2v4a2 2 0 0 0 2 2h1 M16 4h1a2 2 0 0 1 2 2v4l2 2-2 2v4a2 2 0 0 1-2 2h-1',
  '#/ansible': 'M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18v3h3l6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z',
  '#/migration': 'M7 18a4.5 4.5 0 0 1-.5-9A6 6 0 0 1 18 8.5a4.8 4.8 0 0 1-.5 9.5 M12 21v-8 M9 15.5l3-3 3 3',
  '#/monitoring': 'M22 12h-4l-3 9L9 3l-3 9H2',
  '#/checks': 'M9 4H5v17h14V4h-4 M9 2.5h6v4H9z M8.5 14l2.5 2.5 4.5-5',
  '#/security': 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z M8.5 12l2.5 2.5L16 9.5',
  '#/vaults': 'M4 4h16v15H4z M6 19v2 M18 19v2 M12 9a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z M12 14v2 M7 8v7',
  '#/devsecops': 'M5 11h14v10H5z M8 11V7a4 4 0 0 1 8 0v4 M12 15v2',
  github:
    'M9 19c-5 1.5-5-2.5-7-3m14 6v-3.87a3.37 3.37 0 0 0-.94-2.61c3.14-.35 6.44-1.54 6.44-7A5.44 5.44 0 0 0 20 4.77 5.07 5.07 0 0 0 19.91 1S18.73.65 16 2.48a13.38 13.38 0 0 0-7 0C6.27.65 5.09 1 5.09 1A5.07 5.07 0 0 0 5 4.77a5.44 5.44 0 0 0-1.5 3.78c0 5.42 3.3 6.61 6.44 7A3.37 3.37 0 0 0 9 18.13V22',
  gitlab:
    'M22.65 14.39L12 22.13 1.35 14.39a.84.84 0 0 1-.3-.94l1.22-3.78 2.44-7.51A.42.42 0 0 1 4.82 2a.43.43 0 0 1 .58 0 .42.42 0 0 1 .11.18l2.44 7.49h8.1l2.44-7.51A.42.42 0 0 1 18.6 2a.43.43 0 0 1 .58 0 .42.42 0 0 1 .11.18l2.44 7.51L23 13.45a.84.84 0 0 1-.35.94z',
  opsteira: 'M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z',
  '#/integrations': 'M9 3v5 M15 3v5 M6 8h12v4a6 6 0 0 1-12 0z M12 18v3',
  '#/github': 'M6 3v12 M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M18 9a9 9 0 0 1-9 9',
  '#/org': 'M4 21V5l8-2v18 M12 8h8v13 M2 21h20 M7 8h2 M7 12h2 M7 16h2 M15 12h2 M15 16h2',
  '#/clients': 'M4 21V5l8-2v18 M12 8h8v13 M2 21h20 M7 8h2 M7 12h2 M7 16h2 M15 12h2 M15 16h2',
  '#/audit': 'M8 6h13 M8 12h13 M8 18h13 M3 6h.01 M3 12h.01 M3 18h.01',
  '#/users':
    'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2 M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M22 21v-2a4 4 0 0 0-3-3.9 M16 3.1a4 4 0 0 1 0 7.8',
  '#/access': 'M15 3h5v18h-5 M10 17l5-5-5-5 M15 12H3',
  '#/settings': 'M4 21v-7 M4 10V3 M12 21v-9 M12 8V3 M20 21v-5 M20 12V3 M1 14h6 M9 8h6 M17 16h6',
  '#/doctor': 'M5 3v5a5 5 0 0 0 10 0V3 M10 13v3a5 5 0 0 0 10 0v-2 M20 10a2 2 0 1 0 0 4 2 2 0 0 0 0-4z',

  // ações
  plus: 'M12 5v14 M5 12h14',
  grid: 'M4 4h6v6H4z M14 4h6v6h-6z M4 14h6v6H4z M14 14h6v6h-6z',
  rows: 'M4 6h16 M4 12h16 M4 18h16',
  search: 'M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14z M20 20l-4-4',
  more: 'M4 6h16 M4 12h16 M4 18h16',
  dots: 'M5 12h.01 M12 12h.01 M19 12h.01',
  edit: 'M4 20h4L19 9l-4-4L4 16z M13 7l4 4',
  folder: 'M3 6h6l2 2h10v11H3z',
  file: 'M6 3h8l4 4v14H6z M14 3v4h4',
  trash: 'M4 7h16 M9 7V4h6v3 M6 7l1 14h10l1-14 M10 11v6 M14 11v6',
  copy: 'M9 9h11v11H9z M15 9V4H4v11h5',
  download: 'M12 3v12 M7 10l5 5 5-5 M4 20h16',
  upload: 'M12 16V4 M7 9l5-5 5 5 M4 20h16',
  external: 'M14 4h6v6 M20 4l-9 9 M18 14v6H4V6h6',
  refresh: 'M20 11a8 8 0 0 0-14-4L3 10 M3 4v6h6 M4 13a8 8 0 0 0 14 4l3-3 M21 20v-6h-6',
  play: 'M7 4l13 8-13 8z',
  pause: 'M8 5v14 M16 5v14',
  stop: 'M6 6h12v12H6z',
  undo: 'M9 14L4 9l5-5 M4 9h10a6 6 0 0 1 0 12h-3',
  link: 'M10 14a4 4 0 0 0 6 .5l3-3a4 4 0 0 0-6-6l-1.5 1.5 M14 10a4 4 0 0 0-6-.5l-3 3a4 4 0 0 0 6 6l1.5-1.5',
  unlink: 'M9 5V2 M5 9H2 M15 19v3 M19 15h3 M10 17l-1 1a4 4 0 0 1-6-6l1-1 M14 7l1-1a4 4 0 0 1 6 6l-1 1',
  eye: 'M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7z M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
  image: 'M4 5h16v14H4z M4 16l5-5 4 4 3-3 4 4 M15.5 9.5h.01',
  eyeoff:
    'M3 3l18 18 M10.6 5.1A10 10 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-3.2 4 M6.5 6.6A17 17 0 0 0 2 12s3.6 7 10 7a9.8 9.8 0 0 0 5-1.4 M9.9 9.9a3 3 0 0 0 4.2 4.2',
  logs: 'M4 5h16v14H4z M8 10l3 2.5L8 15 M13 15h3',
  power: 'M12 3v9 M6.5 7a8 8 0 1 0 11 0',
  logout: 'M9 3H4v18h5 M14 17l5-5-5-5 M19 12H9',
  settings: 'M4 7h9 M17 7h3 M4 17h3 M11 17h9 M15 9a2 2 0 1 0 0-4 2 2 0 0 0 0 4z M9 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4z',
  filter: 'M4 6h16 M7 12h10 M10 18h4',
  clock: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z M12 7v5l3 2',
  history: 'M3 12a9 9 0 1 0 3-6.7L3 8 M3 3v5h5 M12 7v5l3 2',
  expand: 'M4 9V4h5 M20 9V4h-5 M4 15v5h5 M20 15v5h-5',
  shrink: 'M9 4v5H4 M15 4v5h5 M9 20v-5H4 M15 20v-5h5',
  lock: 'M6 11h12v9H6z M8.5 11V8a3.5 3.5 0 0 1 7 0v3',
  unlock: 'M6 11h12v9H6z M8.5 11V8a3.5 3.5 0 0 1 6.8-1.2',
  tag: 'M3 12V4a1 1 0 0 1 1-1h8l9 9-9 9z M8 8h.01',
  key: 'M8 19a5 5 0 1 0 0-10 5 5 0 0 0 0 10z M12 10.5L20 3 M16 7l3 3',
  mail: 'M3 5h18v14H3z M3 7l9 6 9-6',
  chat: 'M4 4h16v12H9l-5 4z',
  phone: 'M7 2h10v20H7z M11 18h2',
  send: 'M21 3L3 10.5l7 3 3 7.5z M21 3L10 13.5',
  user: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M4 21a8 8 0 0 1 16 0',
  shield: 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z',
  home: 'M4 11l8-7 8 7 M6 9.5V20h12V9.5 M10 20v-6h4v6',
  globe: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z M3 12h18 M12 3c5 5 5 13 0 18 M12 3c-5 5-5 13 0 18',
  terminal: 'M4 5h16v14H4z M8 10l3 2.5L8 15 M13 15h3',
  spark: 'M12 3l2 6.5L20.5 12 14 14l-2 7-2-7-6.5-2L10 9.5z',
  activity: 'M22 12h-4l-3 9L9 3l-3 9H2',
  branch: 'M6 3v12 M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M18 9a9 9 0 0 1-9 9',
  a11y: 'M12 3a1.6 1.6 0 1 0 0 3.2A1.6 1.6 0 0 0 12 3z M4 9l8 1.5L20 9 M12 10.5V15 M12 15l-3.5 6 M12 15l3.5 6',
  panel: 'M3 4h18v16H3z M9 4v16',

  // direção e estado
  down: 'M6 9l6 6 6-6',
  updown: 'M8 9l4-4 4 4 M8 15l4 4 4-4',
  next: 'M9 6l6 6-6 6',
  back: 'M15 6l-6 6 6 6',
  arrow: 'M5 12h14 M13 6l6 6-6 6',
  check: 'M5 12.5l4.5 4.5L19 7',
  x: 'M6 6l12 12 M18 6L6 18',
  circle: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z',
  minus: 'M6 12h12',
  ok: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z M8 12.5l2.7 2.7L16 9.5',
  bad: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z M12 7.5v5.5 M12 16.5h.01',
  warn: 'M12 4L2.5 20h19z M12 10v4.5 M12 17.3h.01',
  info: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z M12 11v5.5 M12 7.7h.01',
};

// ícone de cada estado de etapa, verificação ou item
const STATE_ICON: Record<string, string> = {
  success: 'check',
  ok: 'check',
  checked: 'check',
  failed: 'x',
  check_failed: 'x',
  warning: 'warn',
  running: 'refresh',
  waiting: 'pause',
  queued: 'clock',
  pending: 'clock',
  skipped: 'minus',
  cancelled: 'minus',
  always: 'check',
  on: 'check',
  off: 'minus',
  maybe: 'clock',
};

const icon = (name: string, size?: number) => {
  const s = svg('svg', {
    viewBox: '0 0 24 24',
    width: size || 18,
    height: size || 18,
    fill: 'none',
    stroke: 'currentColor',
    'stroke-width': name === 'dots' ? 2.6 : 1.7,
    'stroke-linecap': 'round',
    'stroke-linejoin': 'round',
    'aria-hidden': 'true',
    'data-i': name,
  });
  s.append(svg('path', { d: IC[name] || IC.info }));
  return s;
};

const stateIcon = (status: string, size?: number) => icon(STATE_ICON[status] || 'clock', size);

/* Cor de cada item do menu. A mesma cor volta no celular, para a pessoa achar pelo lugar e pela cor; os tons estão em tokens.css. */
const TINT: Record<string, string> = {
  '#/': 'blue',
  '#/inbox': 'pink',
  '#/apps': 'indigo',
  '#/databases': 'orange',
  '#/catalog': 'pink',
  '#/pipeline': 'purple',
  '#/groups': 'teal',
  '#/vaults': 'teal',
  '#/monitoring': 'green',
  '#/backups': 'blue',
  '#/diagram': 'purple',
  '#/security': 'green',
  '#/checks': 'green',
  '#/devsecops': 'green',
  '#/audit': 'gray',
  '#/servers': 'indigo',
  '#/docker': 'blue',
  '#/network': 'teal',
  '#/storage': 'orange',
  '#/ansible': 'purple',
  '#/infra': 'purple',
  '#/migration': 'purple',
  '#/org': 'blue',
  '#/users': 'blue',
  '#/clients': 'blue',
  '#/access': 'blue',
  '#/integrations': 'pink',
};

/** Ícone branco em um quadradinho colorido, para o menu. */
const tile = (href: string) => {
  const box = document.createElement('span');
  box.className = 'ni ' + (TINT[href] || 'gray');
  box.append(icon(href));
  return box;
};

export { IC, icon, stateIcon, tile };
