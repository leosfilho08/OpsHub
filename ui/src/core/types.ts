/* Os tipos que as telas compartilham. Uma resposta da API ganha tipo assim: `const app = await api<App>('GET', '/api/apps/1')`. */

/** O que pode entrar dentro de um elemento. Texto vira nó de texto; falso, nulo e vazio são ignorados. */
export type Kid = Node | string | number | boolean | null | undefined | Kid[];
export type Attrs = Record<string, any> | null;

export type Role = 'viewer' | 'dev' | 'admin';
export type Status = 'queued' | 'waiting' | 'running' | 'success' | 'warning' | 'failed' | 'skipped' | 'cancelled' | (string & {});
/** Cor de um aviso ou de um indicador. */
export type Tone = 'ok' | 'warn' | 'bad' | 'info';

export interface Org {
  can_create: boolean;
  manager: boolean;
  [more: string]: any;
}

export interface User {
  id: number;
  username: string;
  role: Role;
  client?: number | null;
  org?: Org | null;
  [more: string]: any;
}

export interface Stage {
  name: string;
  label?: string;
  status: Status;
  log?: string;
  [more: string]: any;
}

export interface Deployment {
  id: number;
  status: Status;
  warnings?: number;
  stages?: Stage[];
  [more: string]: any;
}

export interface App {
  id: number;
  name: string;
  kind: 'web' | 'worker' | 'cron' | 'compose';
  [more: string]: any;
}

/** Erro de uma chamada à API: `status` e `data` vêm da resposta; `offline` quando ela não chegou. */
export interface ApiError extends Error {
  status?: number;
  data?: any;
  offline?: boolean;
}
