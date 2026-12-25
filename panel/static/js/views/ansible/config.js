/* Ansible: aba Configuração. */
import { fill, h } from '../../core/dom.js';
import { render } from '../../core/router.js';
import { alertBox, btn, section, toast } from '../../core/ui.js';
import { AS, control, cur, findingsBox, revalidate, same, saveBar } from './common.js';

export async function tabConfig(cfg) {
  const fb = h('div', {});
  fill(fb, findingsBox(AS.find || cfg.findings));
  const bar = h('div', {});
  const refreshBar = () => {
    fill(bar, saveBar(cfg));
    revalidate(cfg, fb);
  };
  const usePreset = p => {
    for (const [key, val] of Object.entries(p.values)) {
      if (same(val, cfg.values[key])) delete AS.draft[key];
      else AS.draft[key] = val;
    }
    toast('Perfil aplicado. Revise e salve');
    render();
  };
  const presets =
    cfg.can_edit &&
    section(
      'Começar por um perfil',
      'Preenche um conjunto de valores prontos. Nada é gravado até você salvar.',
      h(
        'div',
        { class: 'rows' },
        Object.values(cfg.presets).map(p =>
          h(
            'div',
            { class: 'row nw check' },
            h('div', { class: 'grow' }, h('b', {}, p.label), h('div', { class: 'hint' }, p.desc)),
            btn('Usar', () => usePreset(p), 'sm', { 'aria-label': 'Usar o perfil ' + p.label }),
          ),
        ),
      ),
    );
  const sections = cfg.sections.map(sec => {
    const on = f => !f.requires || cur(cfg, f.requires[0]) === f.requires[1];
    const body = h('div', { class: 'afields' });
    const draw = () =>
      fill(
        body,
        sec.fields.map(f =>
          on(f)
            ? control(cfg, f, () => {
                refreshBar();
                if (sec.fields.some(x => x.requires && x.requires[0] === f.key)) draw();
              })
            : null,
        ),
      );
    draw();
    const open = AS.open ? AS.open[sec.id] !== false : true;
    return h(
      'details',
      {
        class: 'card asec',
        open,
        ontoggle: e => {
          AS.open = AS.open || {};
          AS.open[sec.id] = e.target.open;
        },
      },
      h(
        'summary',
        {},
        h('b', {}, sec.title),
        h('span', { class: 'muted' }, sec.desc),
        sec.tags && sec.tags.length
          ? h(
              'span',
              { class: 'tagline' },
              sec.tags.map(t => h('span', { class: 'chip c3' }, t)),
            )
          : null,
      ),
      body,
    );
  });
  refreshBar();
  return {
    node: h(
      'div',
      {},
      !cfg.can_edit && alertBox('info', 'Somente administradores editam a configuração', 'Você pode ver tudo e simular.'),
      fb,
      presets,
      sections,
      bar,
    ),
    poll: false,
  };
}
