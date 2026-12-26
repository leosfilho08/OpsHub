# Guia rápido do OpsHub (2 páginas)

Para quem quer **usar**, não ler o manual inteiro. Detalhes no [manual](MANUAL-DA-PLATAFORMA.md).

## 1. Instalar (Ubuntu 22.04+/Debian 12+, usuário comum)
```bash
git clone -b develop <endereço do repositório> opshub && cd opshub      # o botão Code do GitHub copia o endereço
./scripts/install.sh                                                     # ou: make install-oneline
```
No fim aparece o **diagnóstico** (o que falta instalar) e o endereço do painel: `http://127.0.0.1:8090`.
Senhas de novo: `./scripts/opshub.sh password`. Acesso de outro aparelho: túnel SSH (`ssh -L 8090:127.0.0.1:8090 usuario@servidor`).

## 2. Primeiro uso (10 minutos)
1. Entre como `admin` e siga o guia que abre sozinho: ele vai da escolha do projeto até a aplicação no ar. Depois, o cartão **Primeiros passos** da Visão geral mostra o que falta.
2. **Aplicações → Nova**: cole a URL do repositório (GitHub/GitLab, público ou com token em *Integrações*), escolha a branch e a porta do container.
3. **Deploy**: o pipeline constrói a imagem, testa, sobe a **versão candidata**, confere a saúde e só então troca a produção. Se falhar, a versão atual continua no ar.
4. **Configuração da aplicação → Webhook**: clique em *Criar webhook* para publicar a cada commit (precisa da URL pública do painel em *Configurações*).
5. **Configuração → Domínio e HTTPS**: digite o domínio; o assistente diz o que falta (DNS, portas 80/443, certificado).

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
O painel instalado roda **direto da pasta do repositório** (serviço `opshub-panel`, `WorkingDirectory` = essa pasta). Por isso:
- **Atualizar** = instalar a próxima versão numerada da branch em que a pasta está **e reiniciar**. Duas formas equivalentes: Diagnóstico → *Atualização do painel* (pede a sua senha, faz backup do banco e volta sozinho se falhar) ou, no terminal, `./scripts/opshub.sh update` (mostra as novidades, recusa pasta com alterações e reinicia).
- **Não troque de branch nessa pasta** nem edite arquivos nela: a atualização olha a branch em que a pasta está e recusa pasta suja. Para desenvolver, use outra cópia: `git worktree add ../opshub-dev minha-branch`.
- Mexeu no código dessa pasta sem reiniciar? O painel só carrega o Python no início; reinicie com `sudo systemctl restart opshub-panel`.
- Instalou antes de o projeto se chamar OpsHub? O serviço continua com o nome que tinha (`systemctl list-units '*-panel*'`); veja o capítulo 46 do manual.
- A demo está em [COMO-RODAR-A-DEMO.md](COMO-RODAR-A-DEMO.md).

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
5. Painel não sobe depois de atualizar → *Voltar à versão anterior* (se a tela abrir) ou `git reset --hard <commit anterior>` e `./scripts/opshub.sh restart`.

## 6. Para quem desenvolve o projeto
`make test-panel` (paralelo) · `make test-ui` (navegador) · `make check-js` · `make security-scan` · `make ci-local`.
