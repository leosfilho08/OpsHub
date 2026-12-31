/* Ansible: aba Configuração. Um bloco para cada assunto: servidores, segredos, opções e o histórico. */
import { asError } from '../../core/errors';
import { block, landOn } from '../../core/blocks';
import { fill, h } from '../../core/dom';
import { render } from '../../core/router';
import { count } from '../../core/format';
import { alertBox, badge, btn, section, toast } from '../../core/ui';
import { AS, control, cur, dirty, revalidate, same, saveBar } from './common';
import { hostsBlock } from './hosts';
import { secretsBlock } from './secrets';
import { versionsBlock } from './versions';

export async function tabConfig(cfg, key?) {
  const live = h('div', {}); // o que o painel acha das mudanças ainda não salvas
  const bar = h('div', {});
  const refreshBar = () => {
    fill(bar, saveBar(cfg));
    if (dirty()) revalidate(cfg, live);
    else fill(live, null);
  };
  const errors = cfg.findings.filter(f => f.level === 'error');
  const pending = keys => {
    const n = errors.filter(f => keys.includes(f.key)).length;
    return n > 0 && badge('failed', count(n, 'pendência', 'pendências'));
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
        Object.values(cfg.presets).map((p: any) =>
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
    return block(sec.id, sec.title, sec.desc, pending(sec.fields.map(f => f.key)), body);
  });
  const history = h('div', {});
  const loadHistory = async () => {
    try {
      fill(history, await versionsBlock(cfg));
    } catch (e) {
      fill(history, alertBox('warn', 'Não deu para abrir o histórico', asError(e).message));
    }
  };
  refreshBar();
  const node = h(
    'div',
    {},
    !cfg.can_edit && alertBox('info', 'Somente administradores editam a configuração', 'Você pode ver tudo e simular.'),
    live,
    block('servidores', 'Servidores', 'Quais máquinas o Ansible configura.', pending(['inventory']), hostsBlock(cfg, refreshBar)),
    block('segredos', 'Segredos', 'Senhas e tokens que o Ansible usa.', pending(cfg.secrets.map(s => s.key)), secretsBlock(cfg)),
    presets && h('div', { class: 'mt5 mb5' }, presets),
    sections,
    block(
      'versoes',
      'Versões e arquivos gerados',
      'Quem mudou o quê, voltar atrás e o que é entregue ao Ansible.',
      null,
      history,
      loadHistory,
    ),
    bar,
  );
  landOn(node, key);
  return { node, poll: false };
}
