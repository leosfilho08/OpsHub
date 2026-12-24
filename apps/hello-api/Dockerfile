FROM node:22-alpine AS base
WORKDIR /app
COPY package.json ./
COPY src ./src
COPY test ./test

# Imagem final: sem root, com health check embutido
FROM node:22-alpine
ARG APP_VERSION=dev
# BREAK=true gera de propósito uma imagem com health check quebrado (teste de rollback)
ARG BREAK=false
ENV NODE_ENV=production APP_VERSION=${APP_VERSION} PORT=3000 BREAK=${BREAK}
WORKDIR /app
# Em produção só o node roda: sem npm/yarn a imagem fica menor e sem as falhas conhecidas das dependências deles
RUN rm -rf /usr/local/lib/node_modules /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack /usr/local/bin/yarn* /opt/yarn-*
COPY --from=base --chown=node:node /app ./
USER node
EXPOSE 3000
HEALTHCHECK --interval=15s --timeout=3s --start-period=5s --retries=3 \
  CMD wget -qO- http://127.0.0.1:${PORT}/health || exit 1
CMD ["node", "src/server.js"]
