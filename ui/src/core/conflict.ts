/* Salvar o que outra pessoa mudou enquanto a tela estava aberta: o servidor não grava, e a pessoa escolhe quando recarregar. */
import { api } from './api';
import { showInField } from './form';
import { render } from './router';
import { ask, toast } from './ui';

type Method = 'PUT' | 'PATCH' | 'DELETE';

// A próxima pintura troca a tela inteira. Sem isto, o roteador a mantém quando só os valores dos campos mudaram,
// e a tela continuaria com a versão antiga: a gravação seguinte acusaria uma mudança que foi da própria pessoa.
const rebuild = () => delete document.getElementById('main')?.dataset.keep;

/** Grava e devolve true. `discard` apaga o rascunho guardado antes de recarregar. */
export async function saveSeen(method: Method, path: string, body: unknown, okMsg: string, discard?: () => void): Promise<any> {
  try {
    const r = await api(method, path, body);
    rebuild();
    if (okMsg) toast(okMsg);
    return r || true;
  } catch (e: any) {
    if (e.data?.conflict) {
      const yes = await ask(`${e.message} Recarregar agora? O que você mudou nela será perdido.`, {
        ok: 'Recarregar',
        cancel: 'Continuar aqui',
      });
      if (yes) (discard?.(), rebuild(), render());
    } else if (!showInField(e)) toast(e.message, true);
  }
}
