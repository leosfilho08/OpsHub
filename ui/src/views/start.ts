/* Primeiro acesso guiado: escolher de onde vem o projeto, conferir, publicar e ver no ar. */
import { act, api } from '../core/api';
import { h } from '../core/dom';
import { invalid, named } from '../core/form';
import { safeLink } from '../core/format';
import { icon } from '../core/icons';
import { linked } from '../core/places';
import { go } from '../core/router';
import { EXTRA, S, can, isClient, isManager, orgCanCreate, staff } from '../core/state';
import { alertBox, badge, btn, empty, field, head } from '../core/ui';
import { projectStep } from './start/project';
import { repoStep } from './start/repo';
import { publishStep } from './start/publish';
import { cameFrom } from './integrations/github-app';

const STEPS = ['Escolher', 'Conferir', 'Publicar', 'No ar'];

/** Quem pode publicar pelo guia: a equipe ou o responsável por uma organização que pode criar aplicações. */
const canStart = () => staff('dev') || orgCanCreate();

const trail = now =>
  h(
    'ol',
    { class: 'guide-trail', 'aria-label': 'Etapas do guia' },
    STEPS.map((name, i) =>
      h(
        'li',
        { class: i < now ? 'done' : i === now ? 'now' : '', 'aria-current': i === now ? 'step' : null },
        h('i', { 'aria-hidden': 'true' }, i < now || (i === STEPS.length - 1 && i === now) ? icon('check') : i + 1),
        name,
        i < now && h('span', { class: 'sr-only' }, ', concluída'),
      ),
    ),
  );

const page = (now, title, text, ...body) => h('div', { class: 'guide' }, head(title, text), trail(now), body);

const choice = (href, name, title, text, tag?) =>
  h(
    'a',
    { class: 'it it-h', href },
    h('span', { class: 'logo-box' }, icon(name)),
    h('span', { class: 'grow' }, h('b', {}, title, tag && [' ', badge('info', tag)]), h('span', { class: 'hint block' }, text)),
    icon('next'),
  );

async function chooseStep() {
  const o = await api('GET', '/api/onboarding');
  const docker = o.steps.find(s => s.key === 'docker');
  return page(
    0,
    o.published ? 'Publicar outra aplicação' : `Vamos publicar sua primeira aplicação`,
    'São quatro etapas. O painel preenche o que consegue e explica o resto.',
    docker &&
      !docker.done &&
      h(
        'div',
        { class: 'mb4' },
        alertBox(
          'bad',
          'O Docker não está respondendo neste servidor',
          can('admin')
            ? 'Sem ele nada é publicado. O Diagnóstico mostra o comando para corrigir.'
            : 'Sem ele nada é publicado. Peça para um administrador abrir o Diagnóstico.',
          h('a', { class: 'btn sm', href: '#/doctor' }, 'Abrir o Diagnóstico'),
        ),
      ),
    o.pending_app &&
      h(
        'div',
        { class: 'mb4' },
        alertBox(
          'info',
          `${o.pending_app.name} ainda não foi publicada`,
          'Continue de onde parou ou comece outra abaixo.',
          h('a', { class: 'btn sm', href: '#/start/app/' + o.pending_app.id }, 'Continuar'),
        ),
      ),
    h('h2', { class: 'mb3' }, 'De onde vem o seu projeto?'),
    h(
      'div',
      { class: 'items' },
      !isClient() &&
        choice(
          '#/start/pronto',
          'spark',
          'Começar com um projeto pronto',
          'Para conhecer o painel. Não precisa de código nem de conta em outro serviço.',
          o.published ? null : 'mais rápido',
        ),
      choice(
        '#/start/repo',
        '#/github',
        'Usar o meu repositório',
        'Conecte a conta do GitHub ou do GitLab ali mesmo, ou cole o endereço. O painel lê o projeto e sugere tudo.',
      ),
      staff('admin') &&
        choice(
          '#/catalog',
          '#/catalog',
          'Instalar um aplicativo do catálogo',
          'Programas prontos, como WordPress e Jellyfin. Abre o catálogo.',
        ),
      staff('dev') &&
        choice('#/apps/new', 'edit', 'Preencher tudo à mão', 'Cadastro completo, para quem já sabe o Dockerfile, a porta e a branch.'),
    ),
    h(
      'div',
      { class: 'row mt5' },
      h('a', { class: 'btn ghost', href: '#/' }, o.published ? 'Voltar à visão geral' : 'Ver o painel primeiro'),
    ),
  );
}

// ── projeto pronto ──
const PAGES = ['static-nginx', 'nextjs-postgres', 'nestjs', 'spring-boot', 'node-compose'];
const TIMES = { 'static-nginx': 'mais rápido' };

const freeName = (base, taken) => {
  let name = base;
  for (let n = 2; taken.has(name); n++) name = `${base}-${n}`;
  return name;
};

async function starterStep() {
  const [all, apps] = await Promise.all([api('GET', '/api/starters'), api('GET', '/api/apps')]);
  // só os que têm página para abrir; tarefas agendadas e workers ficam no cadastro completo
  const list = all.filter(t => ['web', 'compose'].includes(t.kind)).sort((a, b) => PAGES.indexOf(a.id) - PAGES.indexOf(b.id));
  if (!list.length) return page(1, 'Projeto pronto', '', empty('Nenhum projeto pronto disponível', 'Use o seu repositório.'));
  const taken = new Set(apps.map(a => a.slug));
  const name = h('input', { value: freeName('meu-site', taken), autocomplete: 'off' });
  named({ name });
  let picked = list[0].id;
  const radios = list.map(t =>
    h(
      'label',
      { class: 'it it-h' },
      h('input', { type: 'radio', name: 'starter', checked: t.id === picked, onchange: () => (picked = t.id) }),
      h(
        'span',
        { class: 'grow' },
        h('b', {}, t.name, TIMES[t.id] && [' ', badge('info', TIMES[t.id])]),
        h('span', { class: 'hint block' }, t.desc),
      ),
    ),
  );
  const create = async () => {
    if (!name.value.trim()) {
      return invalid(name, 'Dê um nome para a aplicação');
    }
    const r = await act(() => api('POST', `/api/starters/${picked}/create`, { name: name.value, deploy: true }));
    if (r) go('#/start/app/' + r.app_id);
  };
  return page(
    1,
    'Escolha um projeto pronto',
    'Código, testes e publicação já vêm configurados.',
    h('fieldset', { class: 'items' }, h('legend', { class: 'sr-only' }, 'Projetos prontos'), radios),
    h('div', { class: 'mt5' }, field('Nome da aplicação', name, '', 'Minúsculas, números e hífen.')),
    h(
      'p',
      { class: 'hint mt3' },
      'O código fica guardado neste servidor. Quando quiser continuar no seu Git, baixe o ZIP em Nova aplicação, De um projeto pronto.',
    ),
    h('div', { class: 'row mt5' }, btn('Publicar', create, 'pri'), h('a', { class: 'btn ghost', href: '#/start' }, 'Voltar')),
  );
}

EXTRA.views.start = async parts => {
  // o limite da organização muda a cada aplicação criada: confere na hora, sem esperar recarregar a página
  if (isManager()) S.user!.org = (await api('GET', '/api/me')).org;
  const follow = parts[1] === 'app' && /^\d+$/.test(parts[2] || ''); // acompanhar o que já criou vale mesmo depois de chegar ao limite
  if (!canStart() && !(follow && isManager()))
    return {
      node: h(
        'div',
        {},
        head('Publicar uma aplicação'),
        isClient()
          ? alertBox(
              'info',
              isManager() ? 'A sua organização não pode cadastrar mais aplicações' : 'Só o Responsável cadastra aplicações',
              isManager() ? 'Peça para a equipe da plataforma aumentar o limite.' : 'Peça para o Responsável pela sua organização.',
            )
          : alertBox('info', 'Seu perfil é só de leitura', 'Peça para um administrador mudar o seu perfil ou publicar a aplicação.'),
      ),
    };
  if (S.user!.guide) {
    S.user!.guide = false; // abriu uma vez: não abre mais sozinho
    api('POST', '/api/onboarding/seen').catch(() => {});
  }
  if (follow) return publishStep(parts[2], page);
  if (parts[1] === 'projeto' && /^\d+(-\d+)*$/.test(parts[2] || ''))
    return { node: await projectStep(parts[2].split('-').map(Number), page) };
  if (parts[1] === 'repo') return { node: repoStep(page) };
  if (parts[1] === 'pronto' && !isClient()) return { node: await starterStep() };
  return { node: await chooseStep() };
};

// Primeira entrada de quem ainda não publicou nada: abre o guia no lugar da visão geral
EXTRA.ready.push(() => {
  const back = cameFrom(); // saiu do guia para conectar o GitHub: continua no guia
  if (back) return location.replace(back);
  if (S.user!.guide && canStart() && /^#?\/?$/.test(location.hash)) go('#/start');
});

// ── cartão da visão geral ──
const step = s =>
  h(
    'li',
    { class: 'check' },
    h('span', { class: s.done ? 't-ok' : 'faint' }, icon(s.done ? 'ok' : 'circle')),
    h(
      'div',
      { class: 'grow' },
      s.done ? h('span', {}, s.title) : h('a', { href: safeLink(s.link) || '#/' }, h('b', {}, s.title)),
      !s.done && s.hint && h('div', { class: 'hint' }, linked(s.hint)),
    ),
  );

EXTRA.onboardingCard = async () => {
  const o = await api('GET', '/api/onboarding');
  if (o.dismissed || o.complete) return null;
  // compacto: mostra só o que falta; os passos já feitos ficam recolhidos
  const todo = o.steps.filter(s => !s.done),
    done = o.steps.filter(s => s.done),
    pct = Math.round((100 * o.done) / o.total);
  const hide =
    can('admin') &&
    h(
      'button',
      {
        class: 'btn sm ghost',
        onclick: async () => {
          if (await act(() => api('POST', '/api/onboarding/dismiss'), 'Guia ocultado')) go('#/');
        },
      },
      'Ocultar',
    );
  // falta um só: uma linha basta
  if (todo.length === 1)
    return h(
      'section',
      { class: 'onb onb-one mb4', 'aria-label': 'Primeiros passos' },
      h('span', { class: 'faint' }, icon('circle')),
      h(
        'span',
        { class: 'grow' },
        'Falta um dos primeiros passos: ',
        h('a', { href: safeLink(todo[0].link) || '#/', title: todo[0].hint || null }, todo[0].title),
      ),
      hide,
    );
  return h(
    'section',
    { class: 'card onb mb4', 'aria-labelledby': 'onb-t' },
    h(
      'div',
      { class: 'row' },
      h('h2', { id: 'onb-t', class: 'm0' }, 'Primeiros passos'),
      h(
        'div',
        {
          class: 'onb-bar',
          role: 'progressbar',
          'aria-valuemin': '0',
          'aria-valuemax': String(o.total),
          'aria-valuenow': String(o.done),
          'aria-label': `${o.done} de ${o.total} passos concluídos`,
        },
        h('i', { style: `width:${pct}%` }),
      ),
      h('span', { class: 'muted' }, `${o.done} de ${o.total}`),
      h(
        'span',
        { class: 'row right' },
        hide,
        !o.published &&
          canStart() &&
          h(
            'a',
            { class: 'btn sm', href: o.pending_app ? '#/start/app/' + o.pending_app.id : '#/start' },
            o.pending_app ? 'Continuar o guia' : 'Abrir o guia',
          ),
      ),
    ),
    h('ul', { class: 'onb-list' }, todo.map(step)),
    done.length
      ? h(
          'details',
          { class: 'onb-done' },
          h('summary', {}, `Ver ${done.length === 1 ? 'o passo concluído' : 'os ' + done.length + ' passos concluídos'}`),
          h('ul', { class: 'onb-list' }, done.map(step)),
        )
      : null,
  );
};
