# Como rodar a demo (para o grupo)

Duas formas. A **demo** é para mostrar a interface sem instalar nada; o **painel de verdade** faz deploy de verdade.

## A. Demo (dados de exemplo, Docker simulado)
Precisa só de Python 3.10+ e git.
```bash
git clone -b develop <endereço do repositório> opshub && cd opshub      # o botão Code do GitHub copia o endereço
PANEL_PORT=8099 python3 -m panel demo      # sem PANEL_PORT usa a 8090
```
- Espere cerca de **1 minuto** (ele monta os dados de exemplo); depois abra `http://127.0.0.1:8099`.
- Usuário `admin`, senha `Demo-Painel-123`. Só serve para a demo: nada sobe container de verdade.
- `Ctrl+C` encerra e tudo some.

**Roteiro de 5 minutos para a apresentação**
1. *Visão geral* e *Diagrama*: o mapa vivo da plataforma.
2. *Aplicações → api-pedidos → Pipelines*: o pipeline com todas as etapas (código, análise de segurança, testes, build, candidato, deploy, smoke).
3. Abra o deploy que **falhou** ("Quebra o health check"): a produção continuou na versão antiga e o painel explica a causa e o que mudar.
4. *Versões e rollback*: voltar para uma versão anterior com um clique.
5. *Monitoramento* e *Backups*.

## B. Painel de verdade (deploy real no Docker)
Precisa de Ubuntu com Docker. Um comando instala tudo:
```bash
./scripts/install.sh            # ou: make install
```
Depois: `http://127.0.0.1:8090` (senhas: `./scripts/opshub.sh password`). Grafana em `:3001`, Prometheus em `:9090`.

**Primeiro deploy real:** *Aplicações → Nova*, cole a URL do repositório, confira a **porta do container** (a mesma do `EXPOSE` do Dockerfile) e clique em **Deploy agora**.

## Se algo der errado
- Deploy falhou: abra a etapa que ficou vermelha; a caixa de diagnóstico em português diz a causa e o primeiro passo (porta errada, segredo no código, programa que não é site, etc.).
- Porta 8099 ocupada: use outra (`PANEL_PORT=8123 ...`).
- Atualizar o painel instalado: veja a seção "Atualizar o painel" no [guia rápido](GUIA-RAPIDO.md).
