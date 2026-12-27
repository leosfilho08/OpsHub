import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createApp } from '../src/app.js';

async function withServer(env, fn) {
  const server = createApp(env).listen(0, '127.0.0.1');
  await new Promise((r) => server.once('listening', r));
  const base = `http://127.0.0.1:${server.address().port}`;
  try {
    await fn(base);
  } finally {
    await new Promise((r) => server.close(r));
  }
}

test('GET / devolve mensagem e versão', () =>
  withServer({ APP_VERSION: 'sha-abc', APP_MESSAGE: 'oi' }, async (base) => {
    const body = await (await fetch(base + '/')).json();
    assert.deepEqual(body, { message: 'oi', version: 'sha-abc' });
  }));

test('GET /health responde 200 quando saudável', () =>
  withServer({}, async (base) => {
    const res = await fetch(base + '/health');
    assert.equal(res.status, 200);
  }));

test('BREAK=true faz o health check falhar com 503', () =>
  withServer({ BREAK: 'true' }, async (base) => {
    assert.equal((await fetch(base + '/health')).status, 503);
  }));

test('GET /version', () =>
  withServer({ APP_VERSION: 'v9' }, async (base) => {
    const res = await fetch(base + '/version');
    assert.equal(res.status, 200);
    assert.deepEqual(await res.json(), { service: 'hello-api', version: 'v9' });
  }));

test('GET /version usa dev sem APP_VERSION', () =>
  withServer({}, async (base) => {
    assert.deepEqual(await (await fetch(base + '/version')).json(), {
      service: 'hello-api', version: 'dev',
    });
  }));

test('/metrics expõe contadores em formato Prometheus', () =>
  withServer({ APP_VERSION: 'v1' }, async (base) => {
    await fetch(base + '/');
    const text = await (await fetch(base + '/metrics')).text();
    assert.match(text, /app_http_requests_total\{path="\/",status="200"\} 1/);
    assert.match(text, /app_info\{version="v1"\} 1/);
  }));

test('rota inexistente → 404 e método inválido → 405', () =>
  withServer({}, async (base) => {
    assert.equal((await fetch(base + '/nada')).status, 404);
    assert.equal((await fetch(base + '/', { method: 'POST' })).status, 405);
  }));
