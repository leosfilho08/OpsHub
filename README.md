# Plataforma de Deploy — Projeto Integrador

## Sobre o projeto

Este repositório reúne o desenvolvimento do nosso Projeto Integrador, cujo objetivo é construir uma aplicação web/API utilizando práticas e ferramentas do universo DevOps.

A proposta é trabalhar com todas as etapas que fazem parte do ciclo de vida de uma aplicação: desde o desenvolvimento e versionamento do código até a automação de testes, criação de containers, implantação e monitoramento.

Mais do que desenvolver uma aplicação, queremos entender como entregar software de maneira organizada, segura e confiável, utilizando processos que também são aplicados no dia a dia de equipes de tecnologia.

O projeto será desenvolvido de forma colaborativa, permitindo que cada integrante participe das etapas de planejamento, implementação, testes e documentação.

---

## Objetivos do projeto

Nosso principal objetivo é construir um fluxo de desenvolvimento e implantação automatizado, aplicando conceitos de Integração Contínua (CI), Entrega Contínua (CD), Infraestrutura como Código (IaC) e DevSecOps.

Durante o desenvolvimento, trabalharemos para alcançar as seguintes metas:

- **Deploy automatizado:** realizar a implantação da aplicação em um intervalo estimado de 1 a 3 minutos.
- **Rollback automatizado:** permitir a reversão de uma implantação em menos de 1 minuto, quando identificada alguma falha.
- **Code Review:** garantir que as alterações na branch principal passem por revisão antes de serem integradas.
- **Infraestrutura como Código:** manter as configurações da infraestrutura versionadas, organizadas e documentadas.
- **Segurança:** incorporar verificações de segurança durante o desenvolvimento e a implantação.
- **Monitoramento:** acompanhar o funcionamento da aplicação por meio de métricas, logs e alertas.

Essas metas servirão como referência para avaliar a evolução e os resultados alcançados ao longo do projeto.

---

## Tecnologias e ferramentas

Para desenvolver a solução, estamos trabalhando com tecnologias que atendem às diferentes etapas do processo de desenvolvimento e operação de software.

| Etapa | Tecnologias e ferramentas |
|---|---|
| Aplicação e banco de dados | Python e PostgreSQL |
| Versionamento | GitHub |
| Integração Contínua | GitHub Actions |
| Padronização de código | Conventional Commits |
| Gerenciamento de dependências | Dependabot |
| Containers | Docker |
| Registro de imagens | Docker Hub / GitHub Container Registry (GHCR) |
| Infraestrutura como Código | Terraform |
| Automação de configuração | Ansible |
| Orquestração | Kubernetes |
| Entrega e implantação | Argo CD e Helm |
| Segurança | SonarQube, Trivy, Checkov, Syft e OWASP ZAP |
| Gerenciamento de segredos | Vault e GitHub Secrets |
| Monitoramento e observabilidade | Prometheus, Grafana, Loki, OpenTelemetry e Alertmanager |

Cada ferramenta possui uma finalidade dentro do projeto. A integração entre elas permitirá automatizar tarefas, reduzir atividades manuais e facilitar a identificação de problemas durante o desenvolvimento e a operação.

---

## Organização do repositório

Para facilitar a manutenção e o trabalho em equipe, o projeto está organizado em diretórios. Cada pasta possui uma responsabilidade específica.

```text
├── .github/
│   ├── workflows/                # Arquivos de automação da CI
│   └── pull_request_template.md  # Modelo para criação de Pull Requests
│
├── app/
│   ├── src/                      # Código-fonte e regras de negócio
│   ├── tests/                    # Testes da aplicação
│   ├── requirements.txt          # Dependências do Python
│   └── Dockerfile                # Instruções para criar a imagem Docker
│
├── infra/
│   ├── terraform/                # Definição da infraestrutura
│   └── ansible/                  # Automação da configuração dos servidores
│
├── deploy/
│   ├── helm/                     # Configurações de implantação
│   └── argo-cd/                  # Configurações de integração GitOps
│
├── observability/                # Configurações de monitoramento e alertas
│
├── docs/                         # Documentação técnica do projeto
│
├── .gitignore                    # Arquivos ignorados pelo Git
└── README.md                     # Documentação principal
```

A ideia é manter cada responsabilidade em seu devido lugar, facilitando a localização dos arquivos e evitando que diferentes partes do projeto fiquem desorganizadas.

---

## Como funciona o fluxo de CI/CD?

Um dos pontos centrais do projeto é a construção de um fluxo automatizado para levar as alterações do código até os ambientes de execução.

De maneira simplificada, o processo será dividido nas seguintes etapas:

**1. Desenvolvimento e versionamento**

Tudo começa com o desenvolvimento das funcionalidades. Para manter o histórico organizado, utilizaremos branches e mensagens de commit padronizadas.

**2. Integração Contínua (CI)**

Quando uma alteração for enviada ao repositório, o GitHub Actions será responsável por executar verificações automáticas, como análise de código, testes e validações.

**3. Criação da imagem Docker**

Após as verificações necessárias, a aplicação será empacotada em uma imagem Docker. Essa imagem será versionada e disponibilizada em um registro de containers.

**4. Verificações de segurança**

Antes da implantação, serão realizadas análises para identificar possíveis vulnerabilidades no código, nas dependências, nas imagens e nas configurações da infraestrutura.

**5. Entrega e implantação (CD)**

Com as etapas anteriores concluídas, o processo seguirá para a implantação utilizando Helm e Argo CD, considerando os ambientes de desenvolvimento, homologação e produção.

**6. Testes após a implantação**

Depois do deploy, serão executados testes para verificar se a aplicação está funcionando corretamente e se os principais recursos estão disponíveis.

**7. Monitoramento e recuperação**

Por fim, ferramentas de observabilidade serão utilizadas para acompanhar métricas, logs e possíveis falhas. Caso seja identificada uma condição que comprometa a aplicação, o processo deverá permitir a realização de rollback.

Esse fluxo representa a arquitetura de automação que buscamos implementar ao longo do projeto.

---

## Como contribuir com o projeto?

Como este é um projeto desenvolvido em equipe, é importante manter uma organização para que todos consigam trabalhar sem comprometer as alterações dos demais integrantes.

Se você faz parte do desenvolvimento, siga estas orientações:

**1. Atualize sua branch local**

Antes de começar uma nova tarefa, atualize sua referência da branch principal:

```bash
git checkout main
git pull origin main
```

**2. Crie uma branch para sua atividade**

Evite desenvolver diretamente na branch principal. Crie uma branch específica para cada funcionalidade ou correção:

```bash
git checkout -b feat/nome-da-funcionalidade
```

**3. Padronize suas mensagens de commit**

Utilizamos o padrão Conventional Commits para facilitar a identificação das alterações realizadas.

Alguns exemplos:

| Tipo | Quando utilizar |
|---|---|
| `feat:` | Adição de uma nova funcionalidade |
| `fix:` | Correção de um problema |
| `docs:` | Alterações na documentação |
| `ci:` | Modificações na pipeline de CI/CD |
| `infra:` | Alterações na infraestrutura |
| `chore:` | Tarefas de manutenção |

Exemplo:

```bash
git commit -m "docs: atualiza documentação do projeto"
```

**4. Envie suas alterações**

Após finalizar a atividade, envie sua branch para o repositório remoto:

```bash
git push origin feat/nome-da-funcionalidade
```

**5. Abra um Pull Request**

Crie um Pull Request direcionado à branch principal de desenvolvimento definida pela equipe.

Descreva o que foi realizado, aguarde a revisão do código e verifique se as validações automáticas foram concluídas com sucesso.

---

## Segurança e boas práticas

A segurança precisa fazer parte de todo o processo, e não apenas da etapa final de implantação.

Por isso, algumas práticas serão adotadas durante o desenvolvimento:

- Não armazenar senhas, tokens ou chaves de API diretamente no código.
- Não enviar arquivos `.env` contendo credenciais reais para o repositório.
- Utilizar GitHub Secrets ou Vault para proteger informações sensíveis.
- Manter as dependências atualizadas e verificar possíveis vulnerabilidades.
- Realizar revisões de código antes de integrar alterações importantes.
- Manter as configurações de infraestrutura versionadas.
- Utilizar ferramentas de análise de segurança durante o processo de CI/CD.

Esses cuidados ajudam a reduzir riscos e tornam o processo de desenvolvimento mais confiável.

---

## Equipe do projeto

Este projeto está sendo desenvolvido de forma colaborativa pelos seguintes integrantes:

- Emmanuela
- Emerson
- Halana
- Leonardo

Cada integrante contribui com atividades relacionadas ao desenvolvimento, infraestrutura, automação, testes e documentação.

---

## Considerações finais

Este Projeto Integrador representa uma oportunidade de colocar em prática os conhecimentos adquiridos durante nossa formação, trabalhando com ferramentas e processos utilizados no mercado de tecnologia.

Ao longo do desenvolvimento, nosso objetivo é compreender não apenas como criar uma aplicação, mas também como automatizar sua entrega, proteger seus componentes e acompanhar seu funcionamento.

A documentação será atualizada conforme o projeto evoluir, registrando decisões técnicas, melhorias e novas funcionalidades implementadas.

**Projeto Integrador — Plataforma de Deploy**

Desenvolvido em equipe, com foco em automação, segurança e boas práticas DevOps.