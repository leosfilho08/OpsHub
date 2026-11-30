# Terabits Deploy Platform — Plataforma de Deploy e Automação de Infraestrutura

Plataforma interna de *Platform as a Service* (PaaS) e automação de infraestrutura desenvolvida para a **Terabits Soluções em Tecnologia**. O objetivo é oferecer uma experiência semelhante a soluções como Render, Vercel ou Railway, utilizando tecnologias *open source* e infraestrutura própria para automatizar o ciclo completo de publicação, gerenciamento, monitoramento e *rollback* de aplicações — eliminando a necessidade de acesso direto via SSH aos servidores.

---

##  Objetivos do Projeto

* **Automação ponta a ponta:** Conectar o repositório Git, identificar a aplicação, executar *build* e testes, gerar a imagem Docker, publicar no *registry* e realizar o *deploy* automaticamente.
* **Autonomia sem acesso direto à VPS:** Permitir que equipes publiquem e gerenciem aplicações pela plataforma sem depender de acesso administrativo via SSH à infraestrutura.
* **Padronização e Portabilidade:** Garantir ambientes isolados e reprodutíveis via containers, preparados para rodar em VPS própria (Linux) e evoluir para clusters Kubernetes (K3s) ou provedores de nuvem (AWS, Azure, GCP).
* **Rollback ágil e seguro:** Manter versionamento imutável de imagens e histórico de *deploys* para restaurar versões estáveis em poucos minutos.

---

##  Funcionalidades Principais (Escopo)

- [ ] **Cadastro e Gestão de Aplicações:** Registro de projetos da Terabits e de clientes.
- [ ] **Integração com Git:** Conexão com repositórios GitHub e gatilhos automáticos via *webhooks* / CI.
- [ ] **Build Automatizado com Docker:** Geração de imagens containerizadas e publicação no **GitHub Container Registry (GHCR)**.
- [ ] **Deploy e Orquestração:** Criação, atualização e gerenciamento de containers (Docker / Docker Compose e Kubernetes/K3s).
- [ ] **Gestão de Variáveis e Segredos:** Configuração segura de variáveis de ambiente por aplicação e ambiente.
- [ ] **Logs e Observabilidade:** Visualização de logs das aplicações e monitoramento de recursos com **Prometheus** e **Grafana**.
- [ ] **Controle de Versões e Rollback:** Histórico de implantações com restauração rápida de versões anteriores.

---

##  Arquitetura da Solução

```text
[ Desenvolvedor / GitHub ]
           │
           ▼
[ Frontend da Plataforma ]  (Next.js / React + Tailwind CSS)
           │
           ▼
[ API da Plataforma ]       (Backend de Gerenciamento & Automação)
           │
           ├──► [ Banco de Dados ] (PostgreSQL)
           ├──► [ Registry ]       (GitHub Container Registry - GHCR)
           │
           ▼
[ Engine de Infraestrutura ] (Docker / Kubernetes K3s + Terraform / Ansible)
           │
           ▼
[ Aplicações Hospedadas ]   (Contêineres isolados + Prometheus/Grafana)
```

---

##  Stack Tecnológica

| Camada | Tecnologias |
| :--- | :--- |
| **Backend / Orquestração** | Python (FastAPI) / Node.js / Java (suporte multi-stack) |
| **Frontend** | Next.js / React, TypeScript, Tailwind CSS |
| **Banco de Dados** | PostgreSQL |
| **Containers & Orquestração** | Docker, Docker Compose, Kubernetes (K3s), Helm, Argo CD |
| **Infraestrutura como Código (IaC)** | Terraform, Ansible |
| **CI/CD & Registry** | GitHub Actions, GitHub Container Registry (GHCR) |
| **Segurança (DevSecOps)** | SonarQube, Trivy, Checkov, Dependabot, Syft (SBOM), OWASP ZAP |
| **Observabilidade** | Prometheus, Grafana, Loki, OpenTelemetry, Alertmanager |

---

##  Estrutura do Repositório

```text
Terabits-software/
├── .github/
│   ├── workflows/               # Pipelines de CI (lint, testes, build Docker, segurança)
│   └── pull_request_template.md # Modelo padrão para Pull Requests
├── app/                         # Código-fonte da Plataforma (API / Workers / Testes)
│   ├── src/                     # Lógica de negócio, endpoints e integração Docker/K8s
│   ├── tests/                   # Testes unitários e de integração
│   ├── Dockerfile               # Definição da imagem imutável da plataforma
│   ├── pyproject.toml           # Configurações de lint, formatação e testes
│   └── requirements.txt         # Dependências Python
├── deploy/
│   ├── argo-cd/                 # Manifestos GitOps para entrega contínua
│   └── helm/                    # Charts e values por ambiente (dev, homolog, prod)
├── infra/
│   ├── ansible/                 # Provisionamento e configuração das VPS / nós Linux
│   └── terraform/               # Definição declarativa da infraestrutura
├── observability/               # Dashboards Grafana, alertas Prometheus e coleta de logs
├── docs/                        # Documentação técnica, requisitos e diagramas
├── .gitignore                   # Arquivos ignorados pelo controle de versão
└── README.md                    # Documentação principal do projeto
```

---

##  Fluxo de Pipeline (CI/CD)

1. **Commit & Pull Request:** Código enviado seguindo *Conventional Commits* (`feat:`, `fix:`, `docs:`, `ci:`, `chore:`) com revisão obrigatória.
2. **CI (GitHub Actions):** Execução de *lint*, testes unitários e de integração, além de análise estática e varredura de vulnerabilidades.
3. **Build & Push:** Criação da imagem Docker versionada (imutável) e envio para o **GHCR**.
4. **Deploy Automatizado:** Atualização controlada nos ambientes de **Dev**, **Homologação** e **Produção**.
5. **Pós-Deploy & Observabilidade:** *Smoke tests*, verificação de saúde dos containers, coleta de métricas/logs e *rollback* automático em caso de falha.

---

##  Fluxo de Contribuição

1. Crie ou mude para uma *branch* a partir de `develop`:
   ```bash
   git checkout develop
   git pull origin develop
   git checkout -b feat/nome-da-funcionalidade
   ```
2. Faça *commits* claros seguindo o padrão **Conventional Commits**:
   * `feat:` nova funcionalidade
   * `fix:` correção de bug
   * `docs:` alterações na documentação
   * `ci:` ajustes em pipelines e automações
   * `infra:` alterações em Terraform, Ansible, Helm ou Kubernetes
   * `chore:` tarefas de manutenção e estrutura
3. Abra um **Pull Request** apontando para `develop` e aguarde a aprovação no *Code Review*.

---

##  Boas Práticas de Segurança

* **Nunca** comite senhas, chaves SSH, tokens de acesso ou arquivos `.env` com credenciais reais.
* Utilize **GitHub Secrets** e variáveis gerenciadas pela própria plataforma para injetar dados sensíveis em tempo de execução.
* Mantenha a proteção de *branches* ativa em `main` e `develop`, exigindo *Code Review* e aprovação nas verificações de CI.

---

## 👥 Equipe
*Emmanuela
Emerson
Halana
Leonardo*
