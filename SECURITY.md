# Segurança

## Achou uma falha?

Conte em particular, sem abrir uma Issue: enquanto não há correção, um relato público ajuda quem quer atacar.

1. Abra a aba [Security](../../security) deste repositório e clique em **Report a vulnerability**.
2. Diga a versão (aparece em *Diagnóstico*), o que acontece, como repetir e o que alguém conseguiria fazer com isso.
3. Troque senhas, tokens, domínios e endereços reais por valores inventados.

O relato só é visto por quem cuida do projeto. A Opsteira é mantida por estudantes: respondemos assim que possível, avisamos quando a correção sair e citamos o seu nome no [CHANGELOG](CHANGELOG.md), se você quiser.

## Versões com correção

Só a versão mais nova recebe correções. O painel avisa quando há uma e atualiza por *Diagnóstico, Atualização do painel*.

## O que vale saber antes de usar

- **O painel controla o Docker do servidor,** e isso equivale a ser administrador da máquina. Deixe-o em `127.0.0.1` ou atrás de HTTPS, com a verificação em duas etapas ligada.
- **Senhas e tokens ficam cifrados** (AES-256-GCM) com a chave `master.key`, na pasta de dados. Quem tem o banco e essa chave lê tudo: guarde os dois com cuidado.
- **Um projeto publicado é código que roda no seu servidor.** Publique só o que você confia.
- O projeto ainda não passou por uma revisão externa de segurança. O que já é conferido está no [manual](docs/MANUAL-DA-PLATAFORMA.md), capítulo 16.

As chaves que aparecem em `tests/` são inventadas e servem para testar o próprio detector de senhas.
