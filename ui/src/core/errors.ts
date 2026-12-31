/* O que um `catch` recebe pode ser qualquer coisa: aqui vira um erro com mensagem, e o da API mantém `status` e `data`. */
import type { ApiError } from './types';

export const asError = (e: unknown): ApiError => (e instanceof Error ? e : new Error(String(e)));
