/* Estratégia de publicação e troca gradual de tráfego: os mesmos campos na aplicação e na Pipeline padrão. */
import { h } from '../../core/dom';
import { field, sel } from '../../core/ui';

const STRATEGIES = [
  ['rolling', 'Uma réplica por vez (padrão)'],
  ['canary', 'Canário: a versão nova recebe tráfego aos poucos'],
  ['bluegreen', 'Blue-green: sobe ao lado e troca de uma vez'],
];
const STRATEGY_INFO = {
  rolling: 'O mais simples, e usa menos recursos.',
  canary:
    'Mede erros e latência a cada etapa e só então publica. Com domínio e proxy ligados o tráfego é dividido de verdade; sem eles, o painel testa a versão nova direto e registra isso.',
  bluegreen: 'Sobe a versão nova ao lado, valida e troca. Usa o dobro de recursos durante a publicação.',
};

/** Devolve { node, read(), write(valor) }. `probe` mostra o caminho testado, que é de cada aplicação. */
function strategyFields(
  value,
  {
    disabled,
    probe,
    probeOff = disabled,
    onChange = () => {},
  }: { disabled?: boolean; probe?: any; probeOff?: boolean; onChange?: () => unknown },
) {
  const pick = sel(STRATEGIES, value.strategy, disabled),
    info = h('p', { class: 'hint mt2' }),
    R: Record<string, any> = {};
  const input = (key, label, hint?, type = 'number') =>
    field(
      label,
      (R[key] = h('input', {
        type,
        disabled: key === 'probe_path' ? probeOff : disabled,
        oninput: key === 'probe_path' ? null : onChange,
      })),
      '',
      hint,
    );
  const box = h(
    'div',
    { class: 'form mt4' },
    input('steps', 'Etapas de tráfego (%)', '10,50 leva 10%, depois 50% e então tudo.', 'text'),
    input('step_seconds', 'Segundos por etapa'),
    input('probes', 'Requisições de teste por etapa'),
    input('max_error_pct', 'Erro máximo (%)', 'Acima disso a publicação é cancelada.'),
    input('max_latency_ms', 'Latência máxima p95 (ms)'),
    input('hold_seconds', 'Observação final (s)'),
    probe && input('probe_path', 'Caminho testado', 'Só desta aplicação. Vazio usa o da verificação de saúde.', 'text'),
  );
  const refresh = () => {
    box.hidden = pick.value === 'rolling';
    info.textContent = STRATEGY_INFO[pick.value];
  };
  const write = v => {
    const ro = v.rollout || {};
    pick.value = v.strategy;
    for (const [key, el] of Object.entries(R)) {
      if (key === 'steps') el.value = (ro.steps || [10, 50]).join(',');
      else if (key !== 'probe_path') el.value = ro[key] ?? '';
      else if (ro.probe_path) el.value = ro.probe_path;
    }
    refresh();
  };
  const read = () => {
    const number = key => Number(R[key].value);
    const rollout: Record<string, any> = {
      steps: R.steps.value
        .split(',')
        .map(x => Number(x.trim()))
        .filter(Boolean),
      ...Object.fromEntries(['step_seconds', 'probes', 'max_error_pct', 'max_latency_ms', 'hold_seconds'].map(k => [k, number(k)])),
    };
    if (probe && R.probe_path.value) rollout.probe_path = R.probe_path.value;
    return { strategy: pick.value, rollout };
  };
  pick.onchange = () => {
    refresh();
    onChange();
  };
  write(value);
  return { node: h('div', {}, field('Estratégia', pick), info, box), read, write };
}

export { STRATEGIES, strategyFields };
