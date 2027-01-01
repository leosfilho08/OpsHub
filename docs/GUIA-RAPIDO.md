# Guia rápido da Opsteira

Para quem quer **usar**, não ler o manual inteiro. Detalhes no [manual](MANUAL-DA-PLATAFORMA.md).

## 0. Ver a demonstração, sem instalar
Precisa só de Python 3.10 ou mais novo e git. Os dados são de exemplo e o Docker é imitado: nada sobe de verdade.
```bash
git clone -b develop <endereço do repositório> opsteira && cd opsteira      # o botão Code do GitHub copia o endereço
PANEL_PORT=8099 python3 -m panel demo                                    # sem PANEL_PORT, usa a 8090
```
Espere cerca de 1 minuto e abra `http://127.0.0.1:8099`. Usuário `admin`, senha `Demo-Painel-123`. `Ctrl+C` encerra e tudo some.

**Roteiro de 5 minutos para apresentar**
1. *Visão geral* e *Diagrama*: o mapa da plataforma.
2. *Aplicações, api-pedidos, Pipelines*: uma publicação com todas as etapas.
3. Abra a publicação que **falhou** ("Quebra o health check"): a produção continuou na versão antiga, e o painel explica a causa.
4. *Versões*: voltar para uma versão anterior com um clique.
5. *Monitoramento* e *Backups*.

## 1. Instalar (Ubuntu 22.04+/Debian 12+, usuário comum)
```bash
git clone -b develop <endereço do repositório> opsteira && cd opsteira      # o botão Code do GitHub copia o endereço
./scripts/install.sh                                                     # ou: make install-oneline
```
No fim aparece o **diagnóstico** (o que falta instalar) e o endereço do painel, com o IP da máquina: `https://IP-da-máquina:8090`. O navegador avisa sobre o certificado na primeira vez.
Senhas de novo: `./scripts/opsteira.sh password`. Desinstalar: `./scripts/opsteira.sh uninstall`. Outros sistemas, acesso de outro aparelho e servidores reais: [Instalação](INSTALACAO.md).

## 2. Primeiro uso (10 minutos)
1. Entre como `admin` e siga o guia que abre sozinho: ele vai da escolha do projeto até a aplicação no ar. Depois, o cartão **Primeiros passos** da Visão geral mostra o que falta.
2. **Conecte o GitHub ou o GitLab uma vez** em *Integrações*. Depois, o guia mostra a lista de repositórios: escolha um e o painel lê o projeto, cria o banco, liga testes e migração e publica. Repositório público também pode ser colado pelo endereço.
   Pelo terminal, dentro da pasta do projeto: `tb up` (manual, cap. 48.7).
3. **Deploy**: o pipeline constrói a imagem, testa, sobe a **versão candidata**, confere a saúde e só então troca a produção. Se falhar, a versão atual continua no ar.
4. **Na aplicação, Configurar → Geral**: clique em *Criar webhook* para publicar a cada commit. Antes, preencha o endereço do painel em *Rede → Domínios*.
5. **Na mesma tela, Domínio e HTTPS**: digite o domínio; o assistente diz o que falta (DNS, portas 80/443, certificado).

## 3. Dia a dia
| Quero… | Onde |
|---|---|
| ver se algo quebrou | **Notificações** (sino) e aba *Pipelines* da aplicação |
| voltar uma versão | aba *Versões* → Rollback |
| ver CPU/memória × limites | aba *Métricas* → "Consumo e limites" |
| copiar/restaurar banco e volumes | **Backups** |
| conferir o ambiente | **Diagnóstico** (também `python -m panel doctor`) |
| atualizar o painel | Diagnóstico → **Atualização do painel** (faz backup antes e volta sozinho se falhar) |
| mudar política de senhas, captcha, Google, código por e-mail | **Acesso e login** |
| configurar servidores com Ansible | **Ansible** (formulário gráfico, simulação antes de aplicar) |

## 3.1 Atualizar o painel
O painel instalado roda **direto da pasta do repositório** (serviço `opsteira-panel`, `WorkingDirectory` = essa pasta). Por isso:
- **Atualizar** = instalar a próxima versão numerada da branch em que a pasta está **e reiniciar**. Duas formas equivalentes: Diagnóstico → *Atualização do painel* (pede a sua senha, faz backup do banco e volta sozinho se falhar) ou, no terminal, `./scripts/opsteira.sh update` (mostra as novidades, recusa pasta com alterações e reinicia).
- **Não troque de branch nessa pasta** nem edite arquivos nela: a atualização olha a branch em que a pasta está e recusa pasta suja. Para desenvolver, use outra cópia: `git worktree add ../opsteira-dev minha-branch`.
- Mexeu no código dessa pasta sem reiniciar? O painel só carrega o Python no início; reinicie com `sudo systemctl restart opsteira-panel`.
- Instalou antes de o projeto se chamar Opsteira? O serviço continua com o nome que tinha (`systemctl list-units '*-panel*'`); veja o capítulo 46 do manual.

## 4. Segurança em 6 linhas
- A sessão do navegador fica em cookie **HttpOnly** (o JavaScript não lê) com proteção CSRF.
- Ative a **verificação em duas etapas** do admin (Configurações → Minha conta).
- Terminal da aplicação: desligado por padrão, só admin, pede senha (+2FA) a cada sessão.
- Segredos ficam cifrados no banco; nunca em log, argumento de comando ou export.
- Previews de PR **não** rodam código de fork.
- `make security-scan` roda a revisão interna (bandit); isso **não substitui** uma auditoria externa.

## 5. Quando algo dá errado
1. **Diagnóstico** mostra ferramentas que faltam e o comando para instalar.
2. Pipeline falhou → abra o estágio, use **Só linhas de erro** e a dica em português logo acima.
3. Esqueceu a senha do admin → `python -m panel reset-password admin` no servidor.
4. SMTP fora do ar e ninguém entra (código por e-mail) → `python -m panel email-otp off`.
5. Painel não sobe depois de atualizar → *Voltar à versão anterior* (se a tela abrir) ou `git reset --hard <commit anterior>` e `./scripts/opsteira.sh restart`.

## 6. Para quem desenvolve o projeto
`make test-panel` (paralelo) · `make test-ui` (navegador) · `python -m pytest tests/docker -n 2` (Docker de verdade) · `make check-ui` · `make security-scan` · `make ci-local`.

Para chamar a Opsteira de outro programa, veja a [API](API.md).
