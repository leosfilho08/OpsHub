/* Correção da origem de uma aplicação pelo Responsável da organização: repositório, branch e porta. O resto fica com a equipe. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { named } from '../../core/form.js';
import { render } from '../../core/router.js';
import { drawer, field } from '../../core/ui.js';

const FIELDS = [
  ['repo_url', 'Repositório', 'https://… ou git@…'],
  ['branch', 'Branch'],
  ['context_dir', 'Pasta do projeto', 'Ponto (.) quando o projeto fica na raiz do repositório.'],
  ['dockerfile', 'Dockerfile'],
  ['container_port', 'Porta do container', 'A porta em que o programa escuta dentro do container.'],
  ['health_path', 'Endereço de verificação', 'Página que responde quando está tudo bem, como /health.'],
];

function editOrigin(a) {
  const inputs = Object.fromEntries(
    FIELDS.map(([k]) => [k, h('input', { value: a[k] ?? '', type: k === 'container_port' ? 'number' : 'text' })]),
  );
  named(inputs);
  drawer(
    'Repositório e porta',
    'Vale a partir do próximo deploy.',
    h(
      'div',
      {},
      FIELDS.map(([k, label, hint]) => field(label, inputs[k], '', hint)),
    ),
    {
      onOk: async () => {
        const body = {};
        for (const [k] of FIELDS)
          if (inputs[k].value.trim() !== String(a[k] ?? ''))
            body[k] = k === 'container_port' ? Number(inputs[k].value) : inputs[k].value.trim();
        if (!Object.keys(body).length) return true;
        if (!(await act(() => api('PATCH', '/api/apps/' + a.id, body), 'Salvo. Vale a partir do próximo deploy'))) return false;
        render();
      },
    },
  );
}

export { editOrigin };
