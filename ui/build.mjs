/* Junta e comprime as telas em panel/static/app. O nome de cada parte é fixo: quem troca o endereço a cada versão é panel/assets.py. */
import { rm } from 'node:fs/promises';
import { context } from 'esbuild';

const out = new URL('../panel/static/app/', import.meta.url).pathname;
const watch = process.argv.includes('--watch');
const common = {
  bundle: true,
  minify: !watch,
  sourcemap: watch ? 'inline' : false,
  target: 'es2022',
  legalComments: 'none',
  charset: 'utf8',
  logLevel: 'info',
  absWorkingDir: new URL('.', import.meta.url).pathname,
  outdir: out,
};

await rm(out, { recursive: true, force: true });
const parts = await Promise.all([
  context({ ...common, entryPoints: ['src/main.ts'], format: 'esm' }),
  context({ ...common, entryPoints: ['src/boot.ts'], format: 'iife' }),
  context({ ...common, entryPoints: ['src/globe.ts'], format: 'iife' }), // só a aba Acessos do Monitoramento baixa este
]);
await Promise.all(parts.map(p => (watch ? p.watch() : p.rebuild())));
if (!watch) await Promise.all(parts.map(p => p.dispose()));
