# O que foi verificado e o que falta

## Verificado (automatizado)
- **189 testes do painel** passam usando um Docker **simulado** e git real: pipeline completo, rollback automático e manual, aprovação, réplicas em vários servidores, backups e restauração (inclusive volumes e Redis), grupos de variáveis, volumes, release, exportar/importar, migração do banco de versões antigas, alertas, métricas Prometheus (formato validado linha a linha), autenticação do `/metrics`, RBAC, travamento de login, webhook HMAC.
- A interface foi aberta em navegador de teste (modo demonstração) sem erros de console.
- Os dashboards do Grafana só usam métricas que o painel realmente expõe (teste automático).

## NÃO verificado (precisa rodar no ambiente de vocês)
- **Docker real**: o ambiente de desenvolvimento não tinha Docker. Comandos `docker run/exec/cp/save/load`, dumps reais de Postgres/MySQL/Redis e o Caddy nunca rodaram de verdade. O mais provável de precisar de ajuste fino são os comandos de backup/restauração por motor e versão da imagem.
- **Vários servidores via SSH** (`DOCKER_HOST=ssh://...`), **SMTP** e **webhook do GitHub** reais.
- **Ansible** (`make ansible-check`), **OpenTofu** (`tofu validate`) e **shellcheck**: não foram executados nesta versão (sem acesso à rede para baixar as coleções).
- Prometheus/Grafana subindo com o dashboard novo.

## Como reportar
Rode `make panel`, exerça a função e cole o erro do terminal (ou a mensagem na tela) — o painel registra tudo na *Auditoria* e nos logs do pipeline.

## Limites conhecidos
Sem 2FA nem criptografia de segredos em repouso (o banco do painel guarda segredos em texto; proteja o disco e os backups). Imagens são enviadas aos workers com `docker save | load` (sem registry próprio). Backup de volumes em vários servidores é por servidor. O painel é uma instância única (sem alta disponibilidade).
