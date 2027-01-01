# Acesso remoto ao painel, terminal web por aplicação e CLI `tb`

Atualizado em 13/12/2026. Esta página é o "como usar". O "como foi feito e por quê" está no [Manual da plataforma](../MANUAL-DA-PLATAFORMA.md) (capítulos 9 e 10).

> **Ressalva:** tudo abaixo foi testado com Docker e kubectl **simulados**. O terminal usa um shell de mentira nos testes; o `docker exec -it` real ainda precisa ser validado numa máquina com Docker.

## 1. Acessar o painel por SSH (sem expor o painel na internet)

O painel deve escutar só em `127.0.0.1` (`PANEL_BIND=127.0.0.1`, o padrão dos instaladores). Quem administra abre um **túnel SSH** do seu computador até o servidor:

```bash
# no SEU computador (deixe rodando)
ssh -N -L 8090:127.0.0.1:8090 usuario@servidor.empresa.com.br
```

Depois abra `http://127.0.0.1:8090` no navegador. O tráfego vai cifrado pelo SSH, a porta 8090 do servidor nunca fica pública e o controle de acesso passa a ser o do SSH (chave, 2FA do servidor, lista de quem pode entrar).

| Situação | Comando |
|---|---|
| Porta 8090 já em uso no seu computador | `ssh -N -L 9090:127.0.0.1:8090 usuario@servidor` e abra `http://127.0.0.1:9090` |
| Servidor atrás de um bastião | `ssh -N -J usuario@bastiao -L 8090:127.0.0.1:8090 usuario@servidor` |
| Deixar o túnel permanente | `autossh -M 0 -f -N -L 8090:127.0.0.1:8090 usuario@servidor` |
| Fechar o túnel | `Ctrl+C`, ou `pkill -f "L 8090:127.0.0.1:8090"` |

Por que **não** criamos um servidor SSH dentro do painel: SSH tem décadas de revisão de segurança; um servidor SSH novo e escrito por nós seria a parte mais perigosa do sistema. O painel guarda **zero** chaves SSH. Quem quiser HTTPS público usa o Caddy na frente (veja `docs/22`).

## 2. Terminal web por aplicação

Aba **Terminal** em cada aplicação (e política geral em Configurações → Terminal web).

**Está desligado por padrão em dois níveis.** Para usar:
1. Administrador liga a política (Configurações → Terminal web). Ali também ficam: exigir 2FA (ligado), ociosidade máxima (15 min), duração máxima (60 min), sessões simultâneas (4) e retenção das gravações (90 dias).
2. Administrador liga o terminal **na aplicação** (menu Ações, Terminal).
3. Quem for abrir precisa ser **administrador**, ter **2FA ativo** (se a política exigir) e **digitar a senha (e o código 2FA) de novo** a cada abertura.

**O que acontece por trás:** a confirmação gera um *ticket* de uso único que vale 30 s e só funciona no mesmo IP; o navegador abre um WebSocket (`/ws/terminal?ticket=...`), o painel confere a origem (`Origin` = `Host`) e liga o navegador a um `docker exec -it` (ou `kubectl exec -it` em cluster).

**Auditoria e gravação:** cada abertura, fechamento, encerramento forçado e visualização de gravação vai para a auditoria. A **saída** do terminal é gravada em formato asciicast v2 (arquivo `.cast`, permissão 0600) para revisão. A **entrada** (o que a pessoa digita) **não** é gravada, porque senhas digitadas em prompts nunca devem ir para um arquivo. Um administrador pode encerrar qualquer sessão ativa em Configurações → Terminal web.

## 3. CLI `tb`

Um arquivo só (`scripts/tb`), Python padrão, sem instalar nada.

```bash
ln -s "$PWD/scripts/tb" ~/.local/bin/tb      # opcional: usar só "tb"
tb login http://127.0.0.1:8090 --user admin  # pede a senha (e o código 2FA, se tiver)
tb apps
tb status minha-app
tb deploy minha-app          # dispara e acompanha cada estágio até o fim (código de saída 0/1)
tb rollback minha-app        # volta uma versão   (--version N para escolher o deploy)
tb scale minha-app 3
tb restart minha-app
tb logs minha-app
tb env minha-app             # segredos aparecem mascarados
tb shell minha-app           # terminal no container (administrador; pede a senha de novo)
tb logout
```

- `tb login` troca usuário/senha por um **token de API** (vale 90 dias, aparece em "Minhas sessões" com o nome `tb@<computador>`) e **encerra a sessão usada para entrar**. O token fica em `~/.config/opsteira/config.json` com permissão 0600. A senha não é gravada.
- Em automações (CI, scripts): `TB_URL`, `TB_TOKEN` e, para o terminal, `TB_PASSWORD`. `tb deploy` devolve código de saída diferente de zero se o pipeline falhar, então serve como passo de outro pipeline.
- Com o túnel SSH da seção 1 ativo, use `tb login http://127.0.0.1:8090`.
- Revogar: Configurações → Minha conta → Sessões (encerra o token na hora).

## 4. Checklist de validação real (fazer uma vez)

- [ ] Túnel SSH abre o painel e o login funciona.
- [ ] Terminal web: abrir numa aplicação real, rodar `ls`, redimensionar a janela do navegador, fechar; conferir a gravação.
- [ ] Terminal: tentar com senha errada 6 vezes e ver o bloqueio; tentar com o painel atrás do Caddy (o WebSocket precisa passar pelo proxy).
- [ ] `tb deploy` numa aplicação real e conferir o código de saída com um deploy que falha.
- [ ] `tb shell` com um terminal real (teclas de seta, `vim`, `Ctrl-C`).
