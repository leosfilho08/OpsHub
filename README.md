<div align="center">

<h1>
<picture>
<source media="(prefers-color-scheme: dark)" srcset="docs/img/logo-fundo-escuro.svg">
<img src="docs/img/logo-fundo-claro.svg" alt="OpsHub" width="360">
</picture>
</h1>

**Plataforma de publicação e automação de infraestrutura, em um só painel**

[![Plataforma CI](../../actions/workflows/platform-ci.yml/badge.svg)](../../actions/workflows/platform-ci.yml)
[![App CI/CD](../../actions/workflows/app-ci-cd.yml/badge.svg)](../../actions/workflows/app-ci-cd.yml)

[Projeto piloto](#em-uso-no-colégio-americano-batista) · [Instalar](#instalar-na-sua-máquina) · [Ver sem instalar](#ver-a-demonstração-sem-instalar) · [Primeiro uso](#primeiro-uso) · [Problemas comuns](#problemas-comuns) · [Documentação](#documentação)

</div>

O OpsHub publica aplicações a partir do GitHub ou do GitLab, no estilo do Render e do Vercel, mas na sua própria máquina. Ele testa, constrói e coloca a versão nova no ar. Se algo falha, a versão antiga continua funcionando.

![Visão geral do OpsHub, com o que precisa de atenção e a situação de cada aplicação](docs/img/visao-geral.png)

Projeto Integrador DevOps, Grupo 01: Leonardo, Emerson, Halanna e Emanuella.

## Em uso no Colégio Americano Batista

O **Colégio Americano Batista** usa o OpsHub como projeto piloto desde dezembro de 2026, para desenvolver e publicar as suas aplicações locais. A instalação fica no próprio colégio e acompanha as novas versões, com as melhorias e as correções de cada uma.

Exemplo medido pela equipe do piloto, com uma das aplicações do colégio:

| Memória da aplicação | Antes, hospedada localmente | Depois, no OpsHub |
|---|---|---|
| Uso normal | não informado | 125 MB |
| Nos picos | 9 a 12 GB | 200 MB |

Nos picos, são cerca de **98% menos memória**. O resultado é dessa aplicação e pode ser diferente em outras. A equipe também relata melhora na manutenção, na segurança, nos testes e na facilidade para escalar.

## O que ele faz

| Área | O que você consegue fazer |
|---|---|
| **Deploy** | Publicar a cada commit, com testes, verificação de segurança e aprovação opcional |
| **Rollback** | Voltar para uma versão anterior com um clique. Se a publicação falha, o painel volta sozinho |
| **Bancos e backup** | Criar PostgreSQL, MySQL, MariaDB, MongoDB e Redis, com cópia agendada e restauração |
| **Monitoramento** | Ver servidor, aplicações, bancos e alertas em uma tela, com Prometheus e Grafana |
| **Catálogo** | Instalar programas prontos, como WordPress, no disco que você escolher |
| **Segurança** | Procurar senhas esquecidas e falhas no código, cifrar segredos e exigir duas etapas no login |
| **Organizações** | Separar pessoas, aplicações e rede de cada equipe ou cliente |
| **Infraestrutura** | Preparar servidores com Ansible, criar recursos com OpenTofu e publicar em Kubernetes |

| Publicações de uma aplicação | Quando uma publicação falha |
|---|---|
| ![Lista de publicações, com as etapas e o resultado de cada uma](docs/img/pipelines.png) | ![Publicação que falhou, com a causa provável, como corrigir e a produção sem alteração](docs/img/falha-explicada.png) |
| **Monitoramento** | **Catálogo** |
| ![Monitoramento da máquina e das aplicações](docs/img/monitoramento.png) | ![Catálogo de aplicativos e bancos prontos](docs/img/catalogo.png) |
| **Aplicações em cartões** | **Bancos de dados em cartões** |
| ![Aplicações em cartões, cada uma com o logo da tecnologia e a situação](docs/img/aplicacoes.png) | ![Bancos de dados em cartões, com o logo de cada motor](docs/img/bancos.png) |

**De onde vêm os acessos:** um globo mostra os países de quem abre as suas aplicações, descobertos no próprio servidor.

![Globo com os países dos acessos e a lista com a quantidade de cada um](docs/img/acessos.png)

As imagens são das versões 2.4.1 a 3.0.0, com dados de exemplo.

## Instalar na sua máquina

### Antes de começar

| Você precisa de | Detalhe |
|---|---|
| Sistema | Ubuntu 22.04 ou mais novo, Debian 12 ou mais novo, Fedora, ou Windows 10/11 com WSL2 |
| Usuário | Um usuário comum que possa usar `sudo`. Não use o root |
| Espaço em disco | Cerca de 3 GB para o painel e o monitoramento, mais o espaço das suas aplicações |
| Portas livres | 8090 (painel), 3001 (Grafana), 9090 (Prometheus) e 9093 (Alertmanager) |

O Python, o Docker e o git são instalados durante o processo, se faltarem. A exceção é o Windows, onde você instala o Docker Desktop.

### Passo 1: baixar o projeto

**No Windows,** prepare antes o Linux que roda dentro dele:

1. Abra o PowerShell como administrador, rode `wsl --install -d Ubuntu` e reinicie o computador.
2. Instale o [Docker Desktop](https://www.docker.com/products/docker-desktop/). Nele, abra *Settings, Resources, WSL Integration*, ligue o **Ubuntu** e clique em *Apply & Restart*.
3. Abra o **Ubuntu** pelo menu Iniciar. Todos os próximos comandos são digitados nele, e não no PowerShell.

**Em qualquer sistema,** instale o git e o programa do GitHub e entre na sua conta. O repositório é privado, então sua conta precisa ter acesso a ele.

```bash
sudo apt update && sudo apt install -y git gh     # no Fedora: sudo dnf install -y git gh
gh auth login                                     # escolha GitHub.com, HTTPS e "Login with a web browser"
```

Depois, baixe a branch `develop`, que recebe primeiro cada versão nova. Para achar o endereço, clique no botão verde **Code** no topo da página do repositório e copie o que aparece em **HTTPS**.

```bash
cd ~
git clone -b develop <endereço do repositório> opshub
cd opshub
```

### Passo 2: instalar

#### Ubuntu ou Debian

```bash
./scripts/install.sh
```

O script pede a sua senha do `sudo`, instala o que falta, cria senhas fortes e liga tudo. Leva alguns minutos, conforme a internet. No fim aparece isto, com as **suas** senhas:

```text
  ✔ Tudo no ar
    Painel ........ https://192.168.0.10:8090     usuário: admin   senha: (criada na hora)
    Grafana ....... https://192.168.0.10:3001     usuário: admin   senha: (criada na hora)
```

O painel vira um serviço e liga junto com o computador. Se o Docker foi instalado agora, saia da sessão do Linux e entre de novo uma vez.

#### Fedora

```bash
./scripts/fedora-setup.sh     # instala Docker, Python e as ferramentas
```

Saia da sessão do Linux e entre de novo, para o seu usuário poder usar o Docker. Depois:

```bash
cd ~/opshub
make panel                    # liga o painel e mostra a senha do admin
```

#### Windows, dentro do Ubuntu

```bash
./scripts/wsl-setup.sh        # confere o Docker Desktop e instala as ferramentas
make panel                    # liga o painel e mostra a senha do admin
```

> No Fedora e no Windows, o painel funciona enquanto o terminal do `make panel` estiver aberto, e `Ctrl+C` desliga. A senha do `admin` aparece só na primeira vez: guarde-a.
>
> Para ter também o Prometheus e o Grafana, abra Monitoramento, Grafana no painel e clique em Ligar. A senha do Grafana aparece na mesma tela.

### Passo 3: abrir o painel

Abra o endereço que apareceu no terminal e entre com o usuário `admin` e a senha que apareceu junto. Ele tem o IP da sua máquina e abre em qualquer aparelho da mesma rede. Nesta máquina também serve **http://127.0.0.1:8090**, que é o endereço de quem usou `make panel`.

> Na primeira vez, o navegador avisa que não conhece o certificado, porque ele é criado na sua máquina. A conexão é cifrada mesmo assim. Para tirar o aviso, veja *Rede, Domínios* no painel.

## Primeiro uso

Na primeira entrada, um guia abre sozinho e leva você até a primeira aplicação no ar:

![Guia da primeira aplicação, com quatro etapas: escolher, conferir, publicar e no ar](docs/img/primeiro-acesso.png)

1. Escolha **Começar com um projeto pronto** e depois **Site estático**. É o jeito mais rápido de ver tudo funcionando, sem código nem conta em outro serviço.
2. Dê um nome e clique em **Publicar**. O painel mostra cada etapa até a aplicação ficar no ar.
3. Para publicar o seu projeto, conecte o GitHub ou o GitLab em *Integrações* e escolha o repositório na lista.
4. Ative a verificação em duas etapas em *Configurações, Minha conta*.

## Ver a demonstração, sem instalar

Para só conhecer as telas, bastam o git e o Python 3.10 ou mais novo. Os dados são de exemplo e nada é instalado. Faça o passo 1 e rode:

```bash
PANEL_PORT=8099 python3 -m panel demo
```

Espere cerca de 1 minuto e abra **http://127.0.0.1:8099**, com o usuário `admin` e a senha `Demo-Painel-123`. `Ctrl+C` encerra e apaga tudo.

## Comandos do dia a dia

Rode dentro da pasta `opshub`. Valem para a instalação no Ubuntu ou no Debian.

| Quero… | Comando |
|---|---|
| ver se está tudo ligado | `make status` |
| ligar ou desligar tudo | `make up` ou `make down` |
| ver as senhas de novo | `./scripts/opshub.sh password` |
| conferir o que falta na máquina | `./scripts/opshub.sh doctor` |
| ver os logs do painel | `make logs` |
| atualizar para a versão nova | `./scripts/opshub.sh update` |

## Problemas comuns

| O que aconteceu | O que fazer |
|---|---|
| `Repository not found` ou pedido de senha no `git clone` | Rode `gh auth login` e confira se a sua conta tem acesso ao repositório |
| `permission denied` ao falar com o Docker | Saia da sessão do Linux e entre de novo. No Windows, veja se o Docker Desktop está aberto e se o Ubuntu está ligado em *WSL Integration* |
| `Address already in use` | A porta já tem dono. Se o painel já é um serviço, use `make up` em vez de `make panel`. Se for outro programa, feche-o |
| O Grafana não abre logo depois de instalar | Espere cerca de 1 minuto: ele demora mais que o painel na primeira vez |
| Esqueci a senha do painel | No Ubuntu e no Debian, `./scripts/opshub.sh password` mostra a senha criada na instalação. No Fedora e no Windows, `.venv/bin/python -m panel reset-password admin` cria outra |
| Outro problema | *Configurações, Diagnóstico* mostra o que falta, instala as ferramentas opcionais com um botão e diz o comando para o resto |

> **Não abra a porta 8090 para a internet.** Na mesma rede, use o IP da máquina. De fora dela, use um túnel SSH ou um domínio com HTTPS, como explica a [Instalação](docs/INSTALACAO.md#3-acesso-de-outro-aparelho).

## Desinstalar

Na pasta do projeto:

```bash
./scripts/opshub.sh uninstall          # tira o painel e o monitoramento
./scripts/opshub.sh uninstall --tudo   # apaga também aplicações, bancos, volumes, backups locais e dados do painel
```

Os dois mostram a lista do que vai sair e perguntam antes. No primeiro, as aplicações e os bancos continuam no ar, e uma instalação nova encontra tudo como estava. **O segundo não tem volta:** ele só começa depois que você escreve `APAGAR TUDO`.

Para ver a lista sem apagar nada, acrescente `--ver`. No Fedora e no Windows, feche antes o terminal do `make panel`. O Docker e a pasta do projeto ficam, e no fim o script mostra como tirar cada um. Detalhes na [Instalação](docs/INSTALACAO.md#7-desinstalar).

## Documentação

| Quero… | Abra |
|---|---|
| fazer as tarefas mais comuns | [Guia rápido](docs/GUIA-RAPIDO.md) |
| instalar em servidores, usar domínio próprio ou mudar configurações | [Instalação](docs/INSTALACAO.md) |
| entender, usar ou explicar uma parte | [Manual](docs/MANUAL-DA-PLATAFORMA.md) |
| chamar o OpsHub de outro programa | [API](docs/API.md) |
| saber o que mudou | [CHANGELOG](CHANGELOG.md) |
| trabalhar no projeto | [CONTRIBUTING](CONTRIBUTING.md) |
| avisar de uma falha de segurança | [SECURITY](SECURITY.md) |

O que já foi testado com programas de verdade, e o que ainda falta, está no capítulo 16 do manual. Os textos de cada fase do projeto ficam em [docs/historico](docs/historico/).

Distribuído sob a [licença MIT](LICENSE).
