ANSIBLE_VENV := .venv-ansible
.PHONY: test-load install uninstall up down status logs panel panel-demo panel-check test-panel test-ui ui ui-watch check-ui types security-scan ci-local install-oneline lab-ansible lab-ansible-down pipeline-local ansible-setup ansible-check ansible-drift configure help setup doctor test test-app app-local aws-up aws-down scale-test k8s-lab-up k8s-lab-down tb metrics-token monitoring-up monitoring-down fmt

PY      := $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)
COMPOSE := $(shell docker compose version >/dev/null 2>&1 && echo "docker compose" || echo "docker-compose")

install:        ## Ubuntu: instala Docker e sobe TUDO (painel + Prometheus + Alertmanager + Grafana)
	bash scripts/opsteira.sh install

up:             ## sobe tudo (painel como serviço + monitoramento)
	bash scripts/opsteira.sh up

down:           ## desliga tudo
	bash scripts/opsteira.sh down

uninstall:      ## tira o painel e o monitoramento; pergunta antes, e aplicações e dados ficam (tudo: ./scripts/opsteira.sh uninstall --tudo)
	bash scripts/opsteira.sh uninstall

status:         ## mostra o que está rodando
	bash scripts/opsteira.sh status

logs:           ## logs do painel (make logs S=grafana para outro serviço)
	bash scripts/opsteira.sh logs $(S)

help:           ## lista os comandos
	@grep -E '^[a-z-]+:.*##' Makefile | sed 's/:.*##/ —/'

setup:          ## cria .venv com pytest (rode uma vez)
	python3 -m venv .venv
	.venv/bin/pip install -q -r panel/requirements.txt && .venv/bin/pip install -q cryptography 'pytest<9.2' pytest-xdist pytest-cov pyyaml mypy==2.3.1 awscli

doctor:         ## confere se a máquina está pronta
	bash scripts/doctor.sh

test: test-panel test-app   ## todos os testes que não precisam de Docker

test-load:      ## testes de carga nesta máquina, sem tocar no painel instalado (python -m tests.load mostra os outros)
	$(PY) -m tests.load telas

test-app:       ## testes da aplicação de exemplo (Node)
	cd apps/hello-api && npm test

app-local:      ## constrói e testa o container da aplicação (precisa de Docker)
	bash scripts/app-local-test.sh

aws-up:         ## sobe o emulador AWS (Floci) em :4566
	$(COMPOSE) -f infra/floci/docker-compose.yml up -d

aws-down:
	$(COMPOSE) -f infra/floci/docker-compose.yml down

k8s-lab-up:     ## cluster Kubernetes local (kind + Ingress NGINX) para testar o deploy em cluster
	bash scripts/k8s-lab.sh up

k8s-lab-down:
	bash scripts/k8s-lab.sh down

tb:             ## mostra a ajuda da CLI (use: ./scripts/tb ...)
	python3 scripts/tb --help

scale-test:     ## escala 1→3→1 workers na AWS emulada e confere o resultado
	bash infra/scripts/scale-test.sh

metrics-token:  ## gera o token que o Prometheus usa para ler as métricas do painel
	$(PY) -m panel metrics-token monitoring/panel.token

monitoring-up: metrics-token  ## Prometheus + Grafana (http://localhost:3001) + cAdvisor + node-exporter
	GRAFANA_ADMIN_PASSWORD=$${GRAFANA_ADMIN_PASSWORD:-admin-lab} $(COMPOSE) -f monitoring/docker-compose.yml up -d
	GRAFANA_ADMIN_PASSWORD=x $(COMPOSE) -f monitoring/docker-compose.yml restart prometheus alertmanager

monitoring-down:
	GRAFANA_ADMIN_PASSWORD=x $(COMPOSE) -f monitoring/docker-compose.yml down

fmt:
	tofu fmt -recursive infra/tofu

ansible-setup:  ## instala Ansible + ansible-lint em .venv-ansible (pesado, opcional)
	python3 -m venv $(ANSIBLE_VENV)
	$(ANSIBLE_VENV)/bin/pip install -q ansible ansible-lint

ansible-check:  ## valida sintaxe e boas práticas dos playbooks
	cd ansible && cp -n inventory/hosts.example.ini inventory/hosts.ini; \
	  PATH=../$(ANSIBLE_VENV)/bin:$$PATH ansible-playbook playbooks/site.yml --syntax-check && \
	  PATH=../$(ANSIBLE_VENV)/bin:$$PATH ansible-lint playbooks roles; \
	  rc=$$?; rm -f inventory/hosts.ini; exit $$rc

ansible-drift: ## simula o playbook (--check) e registra no painel se há servidores fora do estado desejado (PANEL_URL e PANEL_TOKEN no ambiente)
	cd ansible && PATH=../$(ANSIBLE_VENV)/bin:$$PATH ansible-playbook playbooks/site.yml --check --diff -e panel_admin_password="$${PANEL_ADMIN_PASSWORD:-Check-only-123}" -e grafana_admin_password="$${GRAFANA_ADMIN_PASSWORD:-check-only-123}"

configure:      ## instala painel + monitoramento nos servidores (make configure PANEL_PASSWORD=... GRAFANA_PASSWORD=...)
	@test -n "$(PANEL_PASSWORD)" || (echo "informe PANEL_PASSWORD=..." && exit 1)
	cd ansible && PATH=../$(ANSIBLE_VENV)/bin:$$PATH ansible-playbook playbooks/site.yml -e panel_admin_password="$(PANEL_PASSWORD)" -e grafana_admin_password="$(GRAFANA_PASSWORD)"

lab-ansible:    ## ensaia o Ansible num servidor Ubuntu em container (LAB_TAGS=common)
	bash scripts/lab-ansible.sh

lab-ansible-down: ## remove o servidor de teste do Ansible
	bash scripts/lab-ansible.sh down

pipeline-local: ## lista/roda workflows com act (ex.: make pipeline-local ARGS="platform panel")
	bash scripts/pipeline-local.sh $(or $(ARGS),list)

test-panel:     ## testes da Opsteira em paralelo (usa Docker simulado; precisa só de git e pytest-xdist)
	$(PY) -m pytest tests/panel -q -n auto -p no:cacheprovider

test-ui:        ## fumaça de interface com navegador real (pip install playwright && playwright install chromium)
	$(PY) -m pytest tests/ui -q -p no:cacheprovider

ui:             ## compila as telas (TypeScript, em ui/) para panel/static/app
	cd ui && npm ci --no-audit --no-fund && npm run build

ui-watch:       ## recompila as telas a cada arquivo salvo
	cd ui && npm run watch

check-ui:       ## confere os tipos das telas e se o compilado está em dia
	./scripts/check-ui.sh

security-scan:  ## revisão interna de segurança do código (bandit, severidade média ou alta)
	$(PY) -m bandit -q -r panel -c bandit.yaml -ll

types:          ## confere os tipos do Python (mypy, com as regras de mypy.ini)
	$(PY) -m mypy

ci-local:       ## o mesmo que o CI roda: JS, tipos, bandit e testes
	./scripts/check-ui.sh && $(MAKE) types && $(MAKE) security-scan && $(MAKE) test-panel

install-oneline: ## instalação completa em um comando (Ubuntu/Debian)
	./scripts/install.sh

panel-demo:     ## abre o painel com dados de exemplo e Docker simulado: http://127.0.0.1:8090
	$(PY) -m panel demo

panel-check:    ## confere Docker e git para o painel de verdade
	$(PY) -m panel check

panel:          ## sobe a Opsteira (Docker real) em http://127.0.0.1:8090
	PANEL_ALLOW_LOCAL_REPOS=1 PANEL_GRAFANA_URL=http://localhost:3001 PANEL_PROMETHEUS_URL=http://localhost:9090 PANEL_METRICS_BIND=0.0.0.0 PANEL_METRICS_PORT=9101 $(PY) -m panel
