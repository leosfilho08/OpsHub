/* Ansible: aba Segredos. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { render } from '../../core/router.js';
import { ask, badge, btn, copy } from '../../core/ui.js';
import {} from './common.js';

export async function tabSegredos(cfg) {
  const rows = cfg.secrets.map(s => {
    const inp = h('input', {
      type: 'password',
      placeholder: s.set ? '•••••• (definido — digite para trocar)' : 'não definido',
      autocomplete: 'new-password',
      spellcheck: 'false',
      disabled: !cfg.can_edit,
      'aria-label': s.label,
    });
    const shown = h('div', {});
    return h(
      'div',
      { class: 'card sec' },
      h(
        'div',
        { class: 'row' },
        h('b', {}, s.label),
        s.set ? badge('success', 'definido') : badge(s.required ? 'failed' : 'skipped', s.required ? 'obrigatório' : 'opcional'),
      ),
      h('div', { class: 'muted' }, s.help),
      h(
        'div',
        { class: 'row', style: 'margin-top:8px;flex-wrap:wrap' },
        inp,
        cfg.can_edit &&
          btn(
            'Guardar',
            async () => {
              if (!inp.value) return;
              const r = await act(() => api('PUT', '/api/ansible/secrets', { set: { [s.key]: inp.value } }), 'Segredo guardado (cifrado)');
              inp.value = '';
              if (r) render();
            },
            'sm pri',
          ),
        cfg.can_edit &&
          !['panel_repo_token', 'panel_api_token', 'backup_s3_access_key', 'backup_s3_secret_key', 'k3s_token'].includes(s.key) &&
          btn(
            'Gerar forte',
            async () => {
              if (s.set && !(await ask('Já existe um valor. Gerar um novo substitui o atual. Continuar?'))) return;
              const r = await act(() => api('POST', '/api/ansible/secrets/generate', { key: s.key }));
              if (r)
                fill(
                  shown,
                  h(
                    'div',
                    { class: 'card warnbox' },
                    h('b', {}, 'Anote agora — não será mostrado de novo automaticamente: '),
                    h('code', { class: 'mono' }, r.value),
                    ' ',
                    btn('Copiar', () => copy(r.value), 'sm'),
                  ),
                );
            },
            'sm',
          ),
        cfg.can_edit &&
          s.set &&
          btn(
            'Revelar (auditado)',
            async () => {
              const r = await act(() => api('GET', '/api/ansible/secrets/' + s.key));
              if (r) {
                fill(
                  shown,
                  h(
                    'div',
                    { class: 'card' },
                    h('code', { class: 'mono' }, r.value),
                    ' ',
                    btn('Copiar', () => copy(r.value), 'sm'),
                    ' ',
                    btn('Ocultar', () => fill(shown), 'sm'),
                  ),
                );
                setTimeout(() => fill(shown), 30000);
              }
            },
            'sm',
          ),
        cfg.can_edit &&
          s.set &&
          btn(
            'Apagar',
            async () => {
              if (
                (await ask('Apagar este segredo?')) &&
                (await act(() => api('PUT', '/api/ansible/secrets', { clear: [s.key] }), 'Apagado'))
              )
                render();
            },
            'sm dan',
          ),
      ),
      shown,
    );
  });
  return {
    node: h(
      'div',
      {},
      h(
        'div',
        { class: 'card okbox' },
        h('b', {}, 'Como os segredos são protegidos'),
        h(
          'ul',
          {},
          [
            'Ficam cifrados no banco do painel (o mesmo cofre das variáveis) e nunca entram em histórico de versões, log, linha de comando ou variável de ambiente.',
            'Na execução viram um arquivo temporário 0600, apagado ao terminar; o log tem os valores mascarados.',
            'Revelar um valor exige administrador e fica na Auditoria (só o nome, nunca o valor).',
            'Apenas letras, números e símbolos seguros são aceitos (sem espaço, aspas, $, crase ou barra invertida).',
          ].map(x => h('li', {}, x)),
        ),
      ),
      rows,
    ),
    poll: false,
  };
}
