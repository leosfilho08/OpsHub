import { createServer } from 'node:http';

/**
 * Cria o servidor HTTP da aplicação.
 * - GET /          mensagem + versão
 * - GET /health    usado pelo health check do Terabits Panel e pelo smoke test do pipeline
 * - GET /version   versão da imagem publicada (APP_VERSION, injetada no build)
 * - GET /metrics   métricas no formato Prometheus
 *
 * BREAK=true simula um deploy defeituoso (health check retorna 503): serve para
 * demonstrar que o rollback automático funciona.
 */
export function createApp(env = process.env) {
  const version = env.APP_VERSION || 'dev';
  const message = env.APP_MESSAGE || 'Olá da Terabits!';
  const broken = String(env.BREAK).toLowerCase() === 'true';
  const startedAt = Date.now();
  const counters = new Map();

  const count = (path, status) => {
    const k = `${path}|${status}`;
    counters.set(k, (counters.get(k) ?? 0) + 1);
  };

  return createServer((req, res) => {
    const path = new URL(req.url, 'http://x').pathname;
    const send = (status, body, type = 'application/json') => {
      count(path, status);
      res.writeHead(status, { 'Content-Type': type });
      res.end(type === 'application/json' ? JSON.stringify(body) : body);
    };

    if (req.method !== 'GET') return send(405, { error: 'método não permitido' });
    switch (path) {
      case '/':
        return send(200, { message, version });
      case '/health':
        return broken ? send(503, { status: 'unhealthy' }) : send(200, { status: 'ok' });
      case '/version':
        return send(200, { service: 'hello-api', version });
      case '/metrics': {
        const lines = [
          '# HELP app_http_requests_total Total de requisições HTTP',
          '# TYPE app_http_requests_total counter',
          ...[...counters].map(([k, v]) => {
            const [p, s] = k.split('|');
            return `app_http_requests_total{path="${p}",status="${s}"} ${v}`;
          }),
          '# HELP app_uptime_seconds Tempo desde o início do processo',
          '# TYPE app_uptime_seconds gauge',
          `app_uptime_seconds ${((Date.now() - startedAt) / 1000).toFixed(0)}`,
          `app_info{version="${version}"} 1`,
          '',
        ];
        return send(200, lines.join('\n'), 'text/plain; version=0.0.4');
      }
      default:
        return send(404, { error: 'não encontrado' });
    }
  });
}
