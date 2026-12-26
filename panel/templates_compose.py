"""Projeto-modelo com Docker Compose: site + Redis + uma tarefa que roda a cada publicação."""
import json

_SERVER = """const http = require('node:http');
const { rodarRedis } = require('./redis');

const porta = Number(process.env.PORT || 3000);

http
  .createServer(async (req, res) => {
    if (req.url === '/health') return res.end('{"status":"ok"}');
    if (req.url === '/version') return res.end(JSON.stringify({ version: process.env.APP_VERSION || 'dev' }));
    try {
      const visitas = await rodarRedis('INCR', 'visitas');
      const titulo = await rodarRedis('GET', 'titulo');
      res.setHeader('Content-Type', 'text/html; charset=utf-8');
      res.end(`<h1>${titulo}</h1><p>Visitas guardadas no Redis: ${visitas}</p>`);
    } catch (e) {
      console.error('Redis indisponível:', e.message);
      res.writeHead(503).end('banco indisponível');
    }
  })
  .listen(porta, '0.0.0.0', () => console.log('no ar na porta', porta));
"""

_REDIS = """const net = require('node:net');

// o protocolo do Redis em poucas linhas, para o exemplo não precisar de nenhum pacote
const montar = args => `*${args.length}\\r\\n` + args.map(a => `$${Buffer.byteLength(a)}\\r\\n${a}\\r\\n`).join('');

function ler(resposta) {
  const linhas = resposta.split('\\r\\n');
  if (linhas[0][0] === '-') throw new Error(linhas[0].slice(1));
  return linhas[0][0] === '$' ? linhas[1] : linhas[0].slice(1);
}

function rodarRedis(...args) {
  return new Promise((ok, falha) => {
    const s = net.connect(6379, process.env.REDIS_HOST || 'redis', () => s.write(montar(args)));
    s.setTimeout(2000, () => s.destroy(new Error('sem resposta')));
    s.on('error', falha);
    s.once('data', d => {
      s.end();
      try {
        ok(ler(d.toString()));
      } catch (e) {
        falha(e);
      }
    });
  });
}

module.exports = { ler, montar, rodarRedis };
"""

_TEST = """const test = require('node:test');
const assert = require('node:assert');
const { ler, montar } = require('../redis');

test('monta o comando', () => assert.strictEqual(montar(['GET', 'a']), '*2\\r\\n$3\\r\\nGET\\r\\n$1\\r\\na\\r\\n'));
test('lê número e texto', () => {
  assert.strictEqual(ler(':7\\r\\n'), '7');
  assert.strictEqual(ler('$2\\r\\noi\\r\\n'), 'oi');
});
test('erro do Redis vira exceção', () => assert.throws(() => ler('-ERR falhou\\r\\n'), /falhou/));
"""

_COMPOSE = """# O painel publica este arquivo como está no Git. Só o serviço «web» fica acessível de fora.
services:
  web:
    build: ./web
    ports:
      - "3000:3000"
    environment:
      REDIS_HOST: redis
    depends_on:
      redis:
        condition: service_healthy
      preparar:
        condition: service_completed_successfully

  # roda uma vez a cada publicação; use para as migrações do seu banco
  preparar:
    image: redis:7-alpine
    command: ["redis-cli", "-h", "redis", "SET", "titulo", "${TITULO:-Meu projeto no ar}"]
    restart: "no"
    depends_on:
      redis:
        condition: service_healthy

  redis:
    image: redis:7-alpine
    command: ["redis-server", "--appendonly", "yes"]
    volumes:
      - dados:/data
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 2s

volumes:
  dados:
"""

_DOCKERFILE = """FROM node:22-alpine
WORKDIR /app
COPY . .
USER node
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=3s CMD wget -qO- http://127.0.0.1:3000/health || exit 1
CMD ["node", "server.js"]
"""

TEMPLATE = {
    "name": "Site + Redis com Docker Compose", "stack": "Node 22 · Redis 7 · Docker Compose", "kind": "compose", "port": 3000, "health": "/health", "needs_db": None,
    "desc": "Três serviços em um arquivo: o site, o Redis com os dados e uma tarefa que roda a cada publicação. Bom ponto de partida para quem já usa docker compose.",
    "test_image": "node:22-alpine", "test_command": "cd web && node --test",
    "files": {
        "compose.yaml": _COMPOSE,
        "web/package.json": json.dumps({"name": "web", "version": "1.0.0", "private": True, "scripts": {"start": "node server.js", "test": "node --test"}}, indent=2) + "\n",
        "web/server.js": _SERVER, "web/redis.js": _REDIS, "web/test/redis.test.js": _TEST, "web/Dockerfile": _DOCKERFILE,
        "web/.dockerignore": "node_modules\n.git\n.env\ntest\n",
    },
}
