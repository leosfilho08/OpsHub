# Marca personalizável, visual de produto e prontidão para produção

Atualizado em 13/12/2026.

> **Ressalva que continua valendo:** os 300+ testes automáticos usam Docker, GitHub, SSH e OpenTofu simulados. Nada disto substitui a validação em ambiente real (roteiro no fim de `docs/21`).

## 1. Marca (white label)
Configurações → **Marca** (somente administrador).
- **Nome do produto**, **cor de destaque**, **logo** (PNG, JPG, WebP ou SVG, até 400 KB), **texto e rodapé da tela de entrada**, e exibição "ícone + nome" ou "somente o logo".
- Aplica-se à navegação, à tela de entrada, à aba do navegador (título e favicon), à cor do tema no celular, ao assunto dos e-mails (`[Nome] ...`) e à página pública de status dos clientes.
- A cor é validada (precisa ser escura o bastante para botões e links) e o texto sobre ela é escolhido automaticamente (branco ou escuro) pelo contraste.
- O servidor injeta a marca no HTML antes de enviar, então não há "piscada" com a marca padrão.
- **Segurança do logo:** o formato é conferido pelo conteúdo, não pela extensão; SVG com script, `onload`, `foreignObject`, entidades ou referências externas é recusado; o logo é servido com `Content-Security-Policy: sandbox`. Envio, remoção e restauração são auditados.
- "Restaurar padrão" volta tudo ao visual original.

## 2. Visual de produto
Tema novo (`panel/static/theme.css`): superfícies sólidas, bordas finas, cantos discretos, uma única cor de destaque, abas com sublinhado, barra lateral fixa, sem gradientes, brilhos, vidro nem emojis. Claro, escuro e automático. Textos de cabeçalho encurtados.

## 3. Segurança e robustez entregues nesta etapa
| Item | Como funciona |
|---|---|
| Segredos cifrados em repouso | AES-256-GCM em variáveis de ambiente (apps e grupos), senhas de bancos, tokens Git/GitHub, chave de IA, SMTP, WhatsApp, webhooks, segredos de webhook e variáveis da infraestrutura. Bancos antigos são migrados sozinhos. Quem copiar `panel.db` ou um backup vê só texto cifrado. Sem a biblioteca `cryptography`, usa uma construção equivalente só com a biblioteca padrão. |
| Chave mestra | `PANEL_MASTER_KEY` (recomendado) ou `data/master.key` (0600), criada no primeiro uso. Banco cifrado sem a chave **não sobe** (não gera outra em silêncio). `python -m panel master-key` mostra a chave; `--new` gera uma. **Guarde uma cópia fora da máquina.** |
| 2FA (TOTP) | Aplicativo autenticador (RFC 6238), 10 códigos de recuperação de uso único, bloqueio de reutilização do mesmo código, erros contam para o bloqueio de login. Política "exigir 2FA dos administradores": quem ainda não ativou só vê a tela de ativação. Sem leitor de QR por enquanto: a chave é digitada no aplicativo. |
| Sessões | Lista com dispositivo, IP e última atividade; encerrar uma ou todas as outras; troca de senha ou ativação do 2FA encerra as demais; expiram por inatividade (padrão 240 min, `PANEL_SESSION_IDLE_MINUTES`) e por tempo total. Administrador pode encerrar sessões e redefinir o 2FA de um usuário. |
| IP real atrás de proxy | `PANEL_TRUSTED_PROXIES=127.0.0.1` faz o painel usar `X-Forwarded-For` somente quando a conexão vem desses proxies. Sem isso, atrás do Caddy todos apareceriam como 127.0.0.1 e o bloqueio de login valeria para todos juntos. |
| HTTPS | Recomendado: Caddy na frente (já gerenciado pelo painel para as aplicações) e painel em 127.0.0.1. Alternativa: `PANEL_TLS_CERT` e `PANEL_TLS_KEY` (TLS 1.2+). Com HTTPS, envia HSTS. |
| Limite de requisições | Anônimo 120/min por IP, autenticado 1500/min por token, webhooks 600/min (`PANEL_RATE_*`). Responde 429 com `Retry-After`. |
| Logs | `data/logs/panel.log` (erros com rastreio e referência) e `access.log` (uma linha por requisição, **sem query string**, porque tokens de ação trafegam nela), ambos com rotação e 0600. Erros 500 mostram uma referência ao usuário em vez de detalhes internos. |
| Saúde | `/healthz` (vivo) e `/readyz` (banco, cofre, disco, processo não encerrando; 503 se algo falhar). |
| Backup do painel | Já existia (agendado, retenção). Agora com **cópia externa** (pasta de disco/rede montado, com conferência de hash e retenção) e alerta se a cópia falhar. Restauração: `python -m panel restore-panel arquivo.sqlite.gz` (confere integridade e guarda o banco atual). O backup só é legível com a chave mestra. |
| Encerramento limpo | SIGTERM: para de aceitar, espera pipelines (até 20 s), fecha o banco. Unit do systemd com `TimeoutStopSec=40`. |
| Prontidão | Segurança → **Prontidão para produção**: 19 verificações em 5 áreas (segredos, acesso, rede, continuidade, operação), com pontuação, itens críticos e o que fazer em cada um. |

### Variáveis de ambiente novas
`PANEL_MASTER_KEY`, `PANEL_TRUSTED_PROXIES`, `PANEL_TLS_CERT`, `PANEL_TLS_KEY`, `PANEL_SESSION_IDLE_MINUTES`, `PANEL_LOG_DIR`, `PANEL_RATE_PUBLIC`, `PANEL_RATE_AUTH`.
Os instaladores passaram a instalar `python3-cryptography`.

### Exemplo: painel atrás do Caddy com HTTPS
```
painel.empresa.com.br {
    reverse_proxy 127.0.0.1:8090
}
```
Com `PANEL_BIND=127.0.0.1`, `PANEL_TRUSTED_PROXIES=127.0.0.1` e `PANEL_PUBLIC_URL=https://painel.empresa.com.br`.

### Acesso seguro sem HTTPS (túnel SSH)
Mantenha `PANEL_BIND=127.0.0.1` e acesse por `ssh -L 8090:127.0.0.1:8090 usuario@servidor`, abrindo `http://127.0.0.1:8090` no navegador. O tráfego vai cifrado pelo SSH.

## 4. O que ainda falta para uma empresa usar com tranquilidade
**Bloqueadores (fazer antes de produção)**
1. **Validar tudo em ambiente real** (Docker, Caddy/HTTPS, GitHub, Ansible, OpenTofu). Tudo foi testado com simulação.
2. **Teste de restauração real**: restaurar um backup do painel e de um banco numa máquina limpa e medir o tempo.
3. **Revisão de segurança independente** (teste de invasão) antes de expor à internet.

**Importantes**
4. Rotação da chave mestra (hoje trocar a chave exige recifrar manualmente; não há comando).
5. SSO (OIDC/SAML) e permissões por aplicação ou equipe (hoje o perfil vale para todas as aplicações); isolamento por cliente.
6. Registry de imagens (GHCR) e Docker Compose como tipo de aplicação.
7. Alta disponibilidade do painel (um processo e um SQLite: se a máquina cair, o painel cai; as aplicações continuam).
8. Auditoria: exportação, retenção configurável e envio para fora (syslog/SIEM); hoje fica só no banco.
9. Estado remoto do OpenTofu com bloqueio (hoje local).
10. QR code e WebAuthn/chaves de segurança no 2FA.

**Ideias discutidas (ainda não implementadas)**
11. Terminal web por aplicação (`docker exec`), com permissão restrita, 2FA recente, auditoria e desligado por padrão.
12. Linha de comando `tb` (deploy, rollback, logs, exec) com token de API.
