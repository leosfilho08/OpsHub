import shutil
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from . import __version__, migrations
from .vault import NEXT_KEY, P_AES, Vault, VaultError, require_aes

import re as _re
_IDENT = _re.compile(r"^[a-z_][a-z0-9_]{0,40}$")


def next_id(table, kind) -> str:
    """Para usar em um INSERT: um número que nem um item já removido teve. O SQLite repete o do último, e os backups dele passariam a ser do novo."""
    return f"(SELECT 1+MAX(COALESCE((SELECT MAX(id) FROM {ident(table)}),0), COALESCE((SELECT MAX(ref_id) FROM backups WHERE kind='{ident(kind)}'),0)))"  # nosec B608 - nomes fixos do código


def ident(name):
    """Nome de coluna/tabela que entra num SQL montado por texto. Os VALORES sempre vão por '?'; os nomes vêm de listas fixas no código,
    mas esta checagem garante que nenhum caminho novo consiga empurrar texto de usuário para dentro da instrução."""
    if not isinstance(name, str) or not _IDENT.match(name):
        raise ValueError("identificador SQL inválido")
    return name

# Formato inicial, congelado: mudança nova entra em migrations.py (test_migrations.py confere).
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, pass_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('admin','dev','viewer')), disabled INTEGER DEFAULT 0, created_at REAL);
CREATE TABLE IF NOT EXISTS tokens(token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires_at REAL NOT NULL, kind TEXT DEFAULT 'session', label TEXT);
CREATE TABLE IF NOT EXISTS apps(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, slug TEXT UNIQUE NOT NULL,
  repo_url TEXT NOT NULL, git_token TEXT DEFAULT '', branch TEXT DEFAULT 'main', context_dir TEXT DEFAULT '.',
  dockerfile TEXT DEFAULT 'Dockerfile', container_port INTEGER DEFAULT 3000, host_port INTEGER UNIQUE,
  health_path TEXT DEFAULT '/health', test_image TEXT DEFAULT '', test_command TEXT DEFAULT '',
  trivy INTEGER DEFAULT 0, auto_deploy INTEGER DEFAULT 1, replicas INTEGER DEFAULT 1, server_ids TEXT DEFAULT '', domain TEXT DEFAULT '', require_approval INTEGER DEFAULT 0, backup_before_deploy INTEGER DEFAULT 0, release_command TEXT DEFAULT '', repo_env TEXT DEFAULT '{}', webhook_secret TEXT, last_seen_sha TEXT DEFAULT '',
  current_deployment_id INTEGER, memory TEXT DEFAULT '512m', cpus TEXT DEFAULT '1', created_at REAL);
CREATE TABLE IF NOT EXISTS envs(app_id INTEGER NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, secret INTEGER DEFAULT 1, PRIMARY KEY(app_id,key));
CREATE TABLE IF NOT EXISTS deployments(id INTEGER PRIMARY KEY, app_id INTEGER NOT NULL, commit_sha TEXT, commit_msg TEXT,
  commit_author TEXT, branch TEXT, trigger TEXT, status TEXT, image TEXT, started_at REAL, finished_at REAL,
  created_by TEXT, rollback_of INTEGER, note TEXT DEFAULT '', approval TEXT DEFAULT '', approved_by TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_dep_app ON deployments(app_id,id);
CREATE TABLE IF NOT EXISTS stages(id INTEGER PRIMARY KEY, deployment_id INTEGER NOT NULL, ord INTEGER, name TEXT,
  status TEXT DEFAULT 'pending', started_at REAL, finished_at REAL, log TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_stage_dep ON stages(deployment_id,ord);
CREATE TABLE IF NOT EXISTS databases(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, engine TEXT NOT NULL,
  container TEXT, volume TEXT, db_name TEXT, db_user TEXT, db_password TEXT, port INTEGER, status TEXT DEFAULT 'created', created_at REAL,
  backup_every_h INTEGER DEFAULT 24, backup_keep INTEGER DEFAULT 7, last_backup_at REAL);
CREATE TABLE IF NOT EXISTS storage_locations(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, path TEXT UNIQUE NOT NULL, mountpoint TEXT, device TEXT,
  fstype TEXT, note TEXT DEFAULT '', created_at REAL);
CREATE TABLE IF NOT EXISTS catalog_sources(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, kind TEXT NOT NULL, url TEXT, enabled INTEGER DEFAULT 1,
  last_fetch REAL, last_error TEXT DEFAULT '', item_count INTEGER DEFAULT 0, builtin INTEGER DEFAULT 0, created_at REAL);
CREATE TABLE IF NOT EXISTS catalog_items(id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL, key TEXT NOT NULL, title TEXT, description TEXT, category TEXT,
  logo TEXT, image TEXT, is_db INTEGER DEFAULT 0, unsupported TEXT DEFAULT '', spec TEXT, UNIQUE(source_id,key));
CREATE TABLE IF NOT EXISTS services(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, title TEXT, image TEXT, container TEXT, env TEXT, command TEXT,
  storage_id INTEGER, data_base TEXT, mounts TEXT, status TEXT DEFAULT 'created', source TEXT, item_key TEXT, expose INTEGER DEFAULT 0, is_db INTEGER DEFAULT 0, created_at REAL);
CREATE TABLE IF NOT EXISTS service_ports(service_id INTEGER NOT NULL, host_port INTEGER NOT NULL, container_port INTEGER NOT NULL, proto TEXT DEFAULT 'tcp', PRIMARY KEY(service_id, container_port, proto));
CREATE TABLE IF NOT EXISTS catalog_installs(id INTEGER PRIMARY KEY, name TEXT NOT NULL, title TEXT, item_id INTEGER, kind TEXT NOT NULL, status TEXT DEFAULT 'queued', step TEXT DEFAULT 'image',
  error TEXT DEFAULT '', log TEXT DEFAULT '', payload TEXT DEFAULT '', result TEXT DEFAULT '', ref_kind TEXT, ref_id INTEGER, created_by TEXT, created_at REAL, finished_at REAL);
CREATE TABLE IF NOT EXISTS secret_vaults(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, kind TEXT NOT NULL, config TEXT DEFAULT '{}', secrets TEXT DEFAULT '', dev_use INTEGER DEFAULT 1,
  keep_copy INTEGER DEFAULT 1, app_ids TEXT DEFAULT '', service_id INTEGER, last_check REAL, last_ok INTEGER DEFAULT 1, last_message TEXT DEFAULT '', created_at REAL, updated_at REAL);
CREATE TABLE IF NOT EXISTS vault_copies(vault_id INTEGER NOT NULL, item TEXT NOT NULL, field TEXT NOT NULL, value TEXT NOT NULL, saved_at REAL, PRIMARY KEY(vault_id,item,field));
CREATE TABLE IF NOT EXISTS waivers(id INTEGER PRIMARY KEY, app_id INTEGER, fingerprint TEXT NOT NULL, reason TEXT NOT NULL, created_by TEXT, created_at REAL, expires_at REAL NOT NULL,
  revoked_at REAL, revoked_by TEXT DEFAULT '', warned INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS registries(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, host TEXT UNIQUE NOT NULL, username TEXT NOT NULL, secret TEXT NOT NULL, created_at REAL, last_ok REAL, last_error TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS artifacts(id INTEGER PRIMARY KEY, deployment_id INTEGER UNIQUE NOT NULL, app_id INTEGER NOT NULL, image TEXT NOT NULL, image_id TEXT DEFAULT '', commit_sha TEXT DEFAULT '',
  sbom_sha256 TEXT DEFAULT '', sbom_file TEXT DEFAULT '', sbom_source TEXT DEFAULT '', components INTEGER DEFAULT 0, summary TEXT DEFAULT '{}', payload TEXT DEFAULT '', signature TEXT DEFAULT '', created_at REAL,
  last_verified_at REAL, last_verify TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_art_image ON artifacts(image);
CREATE TABLE IF NOT EXISTS seccomp_profiles(name TEXT PRIMARY KEY, content TEXT NOT NULL, sha256 TEXT, created_by TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS osv_cache(id TEXT PRIMARY KEY, data TEXT, fetched REAL);
CREATE TABLE IF NOT EXISTS app_databases(app_id INTEGER NOT NULL, database_id INTEGER NOT NULL, env_name TEXT NOT NULL, PRIMARY KEY(app_id,database_id));
CREATE TABLE IF NOT EXISTS samples(ts REAL, app_id INTEGER, cpu REAL, mem_mb REAL, healthy INTEGER, latency_ms REAL, up INTEGER DEFAULT 1, total INTEGER DEFAULT 1);
CREATE INDEX IF NOT EXISTS ix_samples ON samples(app_id,ts);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, ts REAL, user TEXT, action TEXT, target TEXT, detail TEXT, ip TEXT);
CREATE INDEX IF NOT EXISTS ix_audit_ts ON audit(ts);
CREATE TABLE IF NOT EXISTS replicas(app_id INTEGER NOT NULL, idx INTEGER NOT NULL, server_id INTEGER, host_port INTEGER NOT NULL, PRIMARY KEY(app_id, idx));
CREATE TABLE IF NOT EXISTS servers(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, host TEXT NOT NULL, ssh_user TEXT NOT NULL, ssh_port INTEGER DEFAULT 22, status TEXT DEFAULT 'unknown', detail TEXT DEFAULT '', checked_at REAL, created_at REAL);
CREATE TABLE IF NOT EXISTS env_groups(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, description TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS env_group_vars(group_id INTEGER NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, secret INTEGER DEFAULT 1, PRIMARY KEY(group_id,key));
CREATE TABLE IF NOT EXISTS app_env_groups(app_id INTEGER NOT NULL, group_id INTEGER NOT NULL, PRIMARY KEY(app_id,group_id));
CREATE TABLE IF NOT EXISTS app_volumes(app_id INTEGER NOT NULL, name TEXT NOT NULL, path TEXT NOT NULL, PRIMARY KEY(app_id,name));
CREATE TABLE IF NOT EXISTS backups(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, ref_id INTEGER, ref_name TEXT, file TEXT, size INTEGER DEFAULT 0, sha256 TEXT DEFAULT '',
  status TEXT DEFAULT 'running', trigger TEXT DEFAULT 'manual', created_by TEXT, created_at REAL, note TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_backups ON backups(kind,ref_id,id);
CREATE TABLE IF NOT EXISTS certs(domain TEXT PRIMARY KEY, state TEXT NOT NULL, detail TEXT DEFAULT '', issuer TEXT DEFAULT '', issued_at REAL, expires_at REAL, checked_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS restore_tests(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, ref_id INTEGER, ref_name TEXT, file TEXT, outside INTEGER DEFAULT 0, ok INTEGER NOT NULL, detail TEXT DEFAULT '', seconds REAL, at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS ix_restore_tests ON restore_tests(kind,ref_id,ref_name,id);
CREATE TABLE IF NOT EXISTS host_samples(ts REAL, cpu REAL, load1 REAL, mem_used_mb REAL, mem_total_mb REAL, disk_used_gb REAL, disk_total_gb REAL);
CREATE TABLE IF NOT EXISTS ctr_samples(ts REAL, kind TEXT, ref_id INTEGER, name TEXT, server TEXT, cpu REAL, mem_mb REAL, up INTEGER);
CREATE INDEX IF NOT EXISTS ix_ctr ON ctr_samples(kind,ref_id,ts);
CREATE INDEX IF NOT EXISTS ix_host ON host_samples(ts);
CREATE TABLE IF NOT EXISTS alerts(id INTEGER PRIMARY KEY, key TEXT NOT NULL, severity TEXT, title TEXT, detail TEXT, since REAL, resolved_at REAL);
CREATE INDEX IF NOT EXISTS ix_alerts ON alerts(key,resolved_at);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT, updated_at REAL);
CREATE TABLE IF NOT EXISTS credential_checks(id INTEGER PRIMARY KEY, name TEXT NOT NULL, at REAL NOT NULL, ok INTEGER NOT NULL, kind TEXT DEFAULT '', detail TEXT DEFAULT '', model TEXT DEFAULT '', latency_ms INTEGER, user TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_credential_checks ON credential_checks(name, id);
CREATE TABLE IF NOT EXISTS auth_tickets(hash TEXT PRIMARY KEY, kind TEXT NOT NULL, user_id INTEGER DEFAULT 0, data TEXT DEFAULT '{}', expires_at REAL NOT NULL, created_at REAL, ip TEXT DEFAULT '', used INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_auth_tickets_user ON auth_tickets(user_id, kind);
CREATE TABLE IF NOT EXISTS access_invites(email TEXT PRIMARY KEY, role TEXT NOT NULL DEFAULT 'viewer', note TEXT DEFAULT '', created_by TEXT DEFAULT '', created_at REAL, used_at REAL);
CREATE TABLE IF NOT EXISTS findings(key TEXT PRIMARY KEY, category TEXT, severity TEXT, title TEXT, detail TEXT, hint TEXT, ref TEXT DEFAULT '', since REAL, updated_at REAL, resolved_at REAL);
CREATE TABLE IF NOT EXISTS ansible_runs(id INTEGER PRIMARY KEY, playbook TEXT, started_at REAL, duration REAL, status TEXT, check_mode INTEGER DEFAULT 0,
  ok INTEGER DEFAULT 0, changed INTEGER DEFAULT 0, failed INTEGER DEFAULT 0, unreachable INTEGER DEFAULT 0, skipped INTEGER DEFAULT 0, hosts TEXT DEFAULT '[]', failures TEXT DEFAULT '[]', source TEXT DEFAULT '', created_at REAL);
CREATE TABLE IF NOT EXISTS ansible_cfg_versions(id INTEGER PRIMARY KEY, ts REAL, user TEXT, note TEXT DEFAULT '', values_json TEXT, inventory TEXT);
CREATE TABLE IF NOT EXISTS ansible_jobs(id INTEGER PRIMARY KEY, status TEXT, mode TEXT, playbook TEXT, tags TEXT DEFAULT '', limit_hosts TEXT DEFAULT '', actor TEXT, started_at REAL, finished_at REAL,
  rc INTEGER, summary TEXT DEFAULT '{}', log TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS ansible_repos(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, url TEXT NOT NULL, branch TEXT DEFAULT 'main', token TEXT DEFAULT '', vault_password TEXT DEFAULT '', sha TEXT DEFAULT '', commit_msg TEXT DEFAULT '',
  commit_author TEXT DEFAULT '', playbooks TEXT DEFAULT '[]', runs_local INTEGER DEFAULT 0, deps_error TEXT DEFAULT '', synced_at REAL, created_by TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS ansible_files(repo_id INTEGER NOT NULL, path TEXT NOT NULL, content TEXT NOT NULL, updated_by TEXT, updated_at REAL, PRIMARY KEY(repo_id, path));
CREATE TABLE IF NOT EXISTS deploy_queue(app_id INTEGER PRIMARY KEY, trigger TEXT NOT NULL, actor TEXT NOT NULL, target_sha TEXT DEFAULT '', source_id INTEGER, backup_first INTEGER DEFAULT 0,
  sha TEXT DEFAULT '', msg TEXT DEFAULT '', created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS app_tests(id INTEGER PRIMARY KEY, app_id INTEGER NOT NULL, name TEXT NOT NULL, source TEXT NOT NULL, kind TEXT DEFAULT '', config TEXT DEFAULT '{}', image TEXT DEFAULT '', command TEXT DEFAULT '',
  dir TEXT DEFAULT '.', repo_url TEXT DEFAULT '', branch TEXT DEFAULT 'main', token TEXT DEFAULT '', opens_app INTEGER DEFAULT 0, env_keys TEXT DEFAULT '[]', moment TEXT DEFAULT 'before', schedule TEXT DEFAULT '', last_fire TEXT DEFAULT '',
  blocking INTEGER DEFAULT 1, enabled INTEGER DEFAULT 1, locked INTEGER DEFAULT 0, minutes INTEGER DEFAULT 15, memory TEXT DEFAULT '1g', created_by TEXT, created_at REAL, updated_at REAL);
CREATE INDEX IF NOT EXISTS ix_app_tests ON app_tests(app_id);
CREATE TABLE IF NOT EXISTS test_runs(id INTEGER PRIMARY KEY, test_id INTEGER NOT NULL, app_id INTEGER NOT NULL, place TEXT DEFAULT '', deployment_id INTEGER, sha TEXT DEFAULT '', trigger TEXT, status TEXT, actor TEXT, started_at REAL, finished_at REAL,
  total INTEGER DEFAULT 0, failed INTEGER DEFAULT 0, skipped INTEGER DEFAULT 0, note TEXT DEFAULT '', cases TEXT DEFAULT '[]', log TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_test_runs ON test_runs(test_id,id);
CREATE INDEX IF NOT EXISTS ix_test_runs_app ON test_runs(app_id,deployment_id);
CREATE TABLE IF NOT EXISTS code_changes(id INTEGER PRIMARY KEY, app_id INTEGER NOT NULL, kind TEXT NOT NULL, deployment_id INTEGER, status TEXT NOT NULL, branch TEXT DEFAULT '', sha TEXT DEFAULT '', number INTEGER,
  url TEXT DEFAULT '', title TEXT DEFAULT '', detail TEXT DEFAULT '{}', created_by TEXT, created_at REAL, finished_at REAL);
CREATE INDEX IF NOT EXISTS ix_code_changes ON code_changes(app_id,id);
CREATE TABLE IF NOT EXISTS ansible_tasks(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, description TEXT DEFAULT '', repo_id INTEGER, playbook TEXT NOT NULL, mode TEXT NOT NULL, tags TEXT DEFAULT '[]', limit_hosts TEXT DEFAULT '[]',
  groups_map TEXT DEFAULT '{}', vars TEXT DEFAULT '[]', options TEXT DEFAULT '{}', schedule TEXT DEFAULT '', schedule_on INTEGER DEFAULT 0, last_fire TEXT DEFAULT '', next_id INTEGER, created_by TEXT, created_at REAL, updated_at REAL);
CREATE TABLE IF NOT EXISTS ansible_queue(id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL, actor TEXT, trigger TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS inbox(id INTEGER PRIMARY KEY, ts REAL, event TEXT, severity TEXT, title TEXT, body TEXT DEFAULT '', link TEXT DEFAULT '', app_id INTEGER, app_name TEXT DEFAULT '',
  min_role TEXT DEFAULT 'viewer', dedupe TEXT DEFAULT '', count INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS inbox_read(user TEXT NOT NULL, inbox_id INTEGER NOT NULL, PRIMARY KEY(user, inbox_id));
CREATE TABLE IF NOT EXISTS gh_state(app_id INTEGER PRIMARY KEY, data TEXT, updated_at REAL);
CREATE TABLE IF NOT EXISTS commits(id INTEGER PRIMARY KEY, app_id INTEGER NOT NULL, sha TEXT NOT NULL, parents TEXT DEFAULT '', author_name TEXT, author_email TEXT,
  authored_at REAL, committer_name TEXT, committer_email TEXT, committed_at REAL, subject TEXT, body TEXT DEFAULT '', files_count INTEGER DEFAULT 0,
  additions INTEGER DEFAULT 0, deletions INTEGER DEFAULT 0, files TEXT DEFAULT '[]', is_merge INTEGER DEFAULT 0, imported_at REAL, UNIQUE(app_id, sha));
CREATE INDEX IF NOT EXISTS ix_commits_app ON commits(app_id, authored_at);
CREATE TABLE IF NOT EXISTS deployment_commits(deployment_id INTEGER NOT NULL, sha TEXT NOT NULL, ord INTEGER DEFAULT 0, PRIMARY KEY(deployment_id, sha));
CREATE TABLE IF NOT EXISTS cron_runs(id INTEGER PRIMARY KEY, app_id INTEGER NOT NULL, trigger TEXT, status TEXT, started_at REAL, finished_at REAL, log TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_cron ON cron_runs(app_id,id);
CREATE TABLE IF NOT EXISTS rollout_steps(id INTEGER PRIMARY KEY, deployment_id INTEGER NOT NULL, step INTEGER, weight INTEGER, probes INTEGER, errors INTEGER, avg_ms REAL, p95_ms REAL, baseline_ms REAL, ok INTEGER, ts REAL);
CREATE TABLE IF NOT EXISTS clients(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, slug TEXT UNIQUE NOT NULL, status_token TEXT NOT NULL, status_public INTEGER DEFAULT 1, title TEXT DEFAULT '', contact TEXT DEFAULT '', price_cpu_h REAL DEFAULT 0, price_gb_h REAL DEFAULT 0, price_backup_gb REAL DEFAULT 0, created_at REAL);
CREATE TABLE IF NOT EXISTS usage_hourly(hour INTEGER NOT NULL, app_id INTEGER NOT NULL, n INTEGER DEFAULT 0, up_n INTEGER DEFAULT 0, cpu_sum REAL DEFAULT 0, mem_sum REAL DEFAULT 0, lat_sum REAL DEFAULT 0, lat_n INTEGER DEFAULT 0, PRIMARY KEY(hour,app_id));
CREATE TABLE IF NOT EXISTS used_actions(token_id TEXT PRIMARY KEY, used_at REAL, by TEXT);
CREATE TABLE IF NOT EXISTS infra_workspaces(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, path TEXT NOT NULL, vars TEXT DEFAULT '{}', secret_vars TEXT DEFAULT '[]', var_file TEXT DEFAULT '', backend TEXT DEFAULT 'local', last_plan_id INTEGER, created_at REAL);
CREATE TABLE IF NOT EXISTS infra_runs(id INTEGER PRIMARY KEY, workspace_id INTEGER NOT NULL, action TEXT, status TEXT, started_at REAL, finished_at REAL, created_by TEXT, summary TEXT DEFAULT '', log TEXT DEFAULT '', plan_hash TEXT DEFAULT '', applied_by TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS custom_networks(name TEXT PRIMARY KEY, note TEXT DEFAULT '', internal INTEGER DEFAULT 0, subnet TEXT DEFAULT '', created_by TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS network_links(network TEXT NOT NULL, kind TEXT NOT NULL, ref_id INTEGER NOT NULL, PRIMARY KEY(network,kind,ref_id));
CREATE TABLE IF NOT EXISTS scans(id INTEGER PRIMARY KEY, app_id INTEGER, deployment_id INTEGER, image TEXT, ts REAL, ok INTEGER, ran INTEGER, summary TEXT);
CREATE INDEX IF NOT EXISTS ix_scans ON scans(app_id,id);
CREATE TABLE IF NOT EXISTS migration_runs(id INTEGER PRIMARY KEY, name TEXT, status TEXT, created_by TEXT, created_at REAL, started_at REAL, finished_at REAL, endpoint TEXT, region TEXT, prefix TEXT, options TEXT DEFAULT '{}', summary TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS migration_steps(id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL, ord INTEGER, area TEXT, service TEXT, title TEXT, ref TEXT, status TEXT DEFAULT 'pendente', detail TEXT DEFAULT '', started REAL, finished REAL, verify TEXT DEFAULT '', verify_detail TEXT DEFAULT '', params TEXT DEFAULT '{}', undo TEXT DEFAULT '{}');
CREATE INDEX IF NOT EXISTS ix_mig_steps ON migration_steps(run_id,ord);
CREATE TABLE IF NOT EXISTS terminal_sessions(id TEXT PRIMARY KEY, user TEXT, app_id INTEGER, app_name TEXT, container TEXT, server TEXT, ip TEXT, started REAL, ended REAL, bytes_out INTEGER DEFAULT 0, bytes_in INTEGER DEFAULT 0, reason TEXT DEFAULT '', rec_file TEXT DEFAULT '');
"""


MIGRATIONS = [  # também congelada: o que veio depois do formato inicial, antes de as mudanças serem numeradas
    "ALTER TABLE settings ADD COLUMN updated_at REAL",
    "ALTER TABLE registries ADD COLUMN updated_at REAL",
    "ALTER TABLE services ADD COLUMN domain TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN replicas INTEGER DEFAULT 1",
    "ALTER TABLE apps ADD COLUMN server_ids TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN domain TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN require_approval INTEGER DEFAULT 0",
    "ALTER TABLE deployments ADD COLUMN approval TEXT DEFAULT ''",
    "ALTER TABLE deployments ADD COLUMN approved_by TEXT DEFAULT ''",
    "ALTER TABLE deployments ADD COLUMN snapshot TEXT DEFAULT ''",
    "ALTER TABLE deployments ADD COLUMN target_sha TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN pipeline_toml TEXT DEFAULT ''",
    "ALTER TABLE samples ADD COLUMN up INTEGER DEFAULT 1",
    "ALTER TABLE samples ADD COLUMN total INTEGER DEFAULT 1",
    "ALTER TABLE apps ADD COLUMN backup_before_deploy INTEGER DEFAULT 0",
    "ALTER TABLE apps ADD COLUMN release_command TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN repo_env TEXT DEFAULT '{}'",
    "ALTER TABLE databases ADD COLUMN backup_every_h INTEGER DEFAULT 24",
    "ALTER TABLE databases ADD COLUMN backup_keep INTEGER DEFAULT 7",
    "ALTER TABLE databases ADD COLUMN last_backup_at REAL",
    "ALTER TABLE apps ADD COLUMN require_ci INTEGER DEFAULT 0",
    "ALTER TABLE apps ADD COLUMN custom_stages TEXT DEFAULT '[]'",
    "ALTER TABLE apps ADD COLUMN kind TEXT DEFAULT 'web'",
    "ALTER TABLE apps ADD COLUMN schedule TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN run_command TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN strategy TEXT DEFAULT 'rolling'",
    "ALTER TABLE apps ADD COLUMN rollout TEXT DEFAULT '{}'",
    "ALTER TABLE apps ADD COLUMN client_id INTEGER",
    "ALTER TABLE apps ADD COLUMN preview_of INTEGER",
    "ALTER TABLE apps ADD COLUMN pr_number INTEGER",
    "ALTER TABLE apps ADD COLUMN pr_title TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN previews_enabled INTEGER DEFAULT 0",
    "ALTER TABLE deployments ADD COLUMN diagnosis TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN preview_opts TEXT DEFAULT '{}'",
    "ALTER TABLE apps ADD COLUMN preview_db INTEGER",
    "ALTER TABLE users ADD COLUMN totp_secret TEXT DEFAULT ''",
    "ALTER TABLE users ADD COLUMN totp_enabled INTEGER DEFAULT 0",
    "ALTER TABLE users ADD COLUMN totp_last INTEGER DEFAULT 0",
    "ALTER TABLE users ADD COLUMN recovery TEXT DEFAULT '[]'",
    "ALTER TABLE apps ADD COLUMN terminal_enabled INTEGER DEFAULT 0",
    "ALTER TABLE databases ADD COLUMN storage_id INTEGER",
    "ALTER TABLE databases ADD COLUMN data_base TEXT DEFAULT ''",
    "ALTER TABLE databases ADD COLUMN image TEXT DEFAULT ''",
    "ALTER TABLE databases ADD COLUMN mount TEXT DEFAULT ''",
    "ALTER TABLE servers ADD COLUMN kind TEXT DEFAULT 'docker'",
    "ALTER TABLE servers ADD COLUMN kube_context TEXT DEFAULT ''",
    "ALTER TABLE servers ADD COLUMN kube_namespace TEXT DEFAULT ''",
    "ALTER TABLE servers ADD COLUMN kube_registry TEXT DEFAULT ''",
    "ALTER TABLE servers ADD COLUMN kube_load_mode TEXT DEFAULT ''",
    "ALTER TABLE servers ADD COLUMN kube_ingress_class TEXT DEFAULT ''",
    "ALTER TABLE servers ADD COLUMN kube_issuer TEXT DEFAULT ''",
    "ALTER TABLE tokens ADD COLUMN created_at REAL",
    "ALTER TABLE tokens ADD COLUMN last_seen REAL",
    "ALTER TABLE tokens ADD COLUMN ip TEXT DEFAULT ''",
    "ALTER TABLE tokens ADD COLUMN ua TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN sec_policy TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN sec_repo TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN compose_file TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN compose_service TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN trivy_block INTEGER DEFAULT 1",        # quem já usava a varredura continua barrando
    "UPDATE apps SET trivy=1, trivy_block=0 WHERE trivy=0 AND NOT EXISTS (SELECT 1 FROM settings WHERE key='trivy_default')",
    "INSERT OR IGNORE INTO settings(key,value) VALUES('trivy_default','1')",
    "ALTER TABLE apps ADD COLUMN store_item TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN compose_services TEXT DEFAULT ''",
    "ALTER TABLE migration_runs ADD COLUMN cutover TEXT DEFAULT ''",
    "ALTER TABLE deployments ADD COLUMN published INTEGER DEFAULT 0",
    "ALTER TABLE envs ADD COLUMN updated_at REAL",
    "ALTER TABLE databases ADD COLUMN pw_rotated_at REAL",
    "ALTER TABLE databases ADD COLUMN origin TEXT DEFAULT ''",      # como recriar o container de um banco que veio de uma loja
    "ALTER TABLE users ADD COLUMN email TEXT DEFAULT ''",
    "ALTER TABLE users ADD COLUMN email_verified INTEGER DEFAULT 0",
    "ALTER TABLE users ADD COLUMN google_sub TEXT DEFAULT ''",
    "ALTER TABLE users ADD COLUMN pw_changed_at REAL",
    "ALTER TABLE users ADD COLUMN client_id INTEGER",
    "ALTER TABLE access_invites ADD COLUMN client_id INTEGER",
    "ALTER TABLE users ADD COLUMN prefs TEXT DEFAULT ''",
    "ALTER TABLE users ADD COLUMN guide_at REAL",
    "ALTER TABLE ansible_runs ADD COLUMN external INTEGER DEFAULT 0",
    "ALTER TABLE ansible_jobs ADD COLUMN task_id INTEGER",
    "ALTER TABLE ansible_jobs ADD COLUMN task_name TEXT DEFAULT ''",
    "ALTER TABLE ansible_jobs ADD COLUMN repo_name TEXT DEFAULT ''",
    "ALTER TABLE ansible_jobs ADD COLUMN sha TEXT DEFAULT ''",
    "ALTER TABLE ansible_jobs ADD COLUMN trigger TEXT DEFAULT 'manual'",
    "ALTER TABLE users ADD COLUMN org_admin INTEGER DEFAULT 0",          # responsável: cuida dos membros da própria organização
    "ALTER TABLE clients ADD COLUMN net_isolated INTEGER DEFAULT 0",     # quem já existia continua na rede comum até alguém separar
    "ALTER TABLE clients ADD COLUMN max_apps INTEGER DEFAULT 0",         # quantas aplicações a própria organização pode cadastrar
    "ALTER TABLE services ADD COLUMN client_id INTEGER",
    "ALTER TABLE apps ADD COLUMN pipeline_follow TEXT DEFAULT ''",      # quem já existia não segue o padrão até alguém ligar: nenhuma publicação muda ao atualizar
    "ALTER TABLE services ADD COLUMN domain_port INTEGER DEFAULT 0",     # porta do container que atende o domínio (0: o cofre de segredos)
    "ALTER TABLE catalog_items ADD COLUMN summary TEXT DEFAULT ''",      # frase em português (ou a da loja) mostrada no catálogo
    "ALTER TABLE catalog_items ADD COLUMN find TEXT DEFAULT ''",         # texto da busca, sem acento
    # quem já seguia o padrão em tudo passa a seguir também os dois ajustes novos (testes e comando de release)
    """UPDATE apps SET pipeline_follow='["auto_deploy", "tests", "custom_stages", "trivy", "trivy_block", "require_ci", "require_approval", "backup_before_deploy", "release", "strategy", "memory", "cpus"]'
       WHERE pipeline_follow='["auto_deploy", "custom_stages", "trivy", "trivy_block", "require_ci", "require_approval", "backup_before_deploy", "strategy", "memory", "cpus"]'
       AND NOT EXISTS (SELECT 1 FROM settings WHERE key='pipeline_steps')""",
    "INSERT OR IGNORE INTO settings(key,value) VALUES('pipeline_steps','1')",
    "ALTER TABLE apps ADD COLUMN environment TEXT DEFAULT ''",           # 'test' = cópia de teste da aplicação em preview_of
    "ALTER TABLE apps ADD COLUMN test_gate INTEGER DEFAULT 1",           # com ambiente de teste, a produção só recebe versões promovidas
    "ALTER TABLE deployments ADD COLUMN promoted_from INTEGER",          # deploy do ambiente de teste que virou este da produção
    "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_email ON users(email) WHERE email<>''",
    "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_google ON users(google_sub) WHERE google_sub<>''",
    "ALTER TABLE apps ADD COLUMN deploy_window TEXT DEFAULT ''",         # dias e horas em que uma versão nova pode ir ao ar (vazio = sempre)
    # quem segue o padrão em tudo passa a seguir também o horário, que nasce vazio: nada muda ao atualizar
    """UPDATE apps SET pipeline_follow=REPLACE(pipeline_follow, '["auto_deploy", "tests"', '["auto_deploy", "deploy_window", "tests"')
       WHERE pipeline_follow='["auto_deploy", "tests", "custom_stages", "trivy", "trivy_block", "require_ci", "require_approval", "backup_before_deploy", "release", "strategy", "memory", "cpus"]'
       AND NOT EXISTS (SELECT 1 FROM settings WHERE key='pipeline_window')""",
    "INSERT OR IGNORE INTO settings(key,value) VALUES('pipeline_window','1')",
    "ALTER TABLE apps ADD COLUMN tags TEXT DEFAULT '[]'",
    "ALTER TABLE inbox ADD COLUMN about TEXT DEFAULT ''",                # do que o aviso trata (approval:12, alert:host.cpu): quando isso se resolve, ele sai do número
    "ALTER TABLE inbox ADD COLUMN settled_at REAL",
    "ALTER TABLE servers ADD COLUMN kube_mark TEXT DEFAULT ''",          # prefixo dos rótulos no cluster, quando não é o de hoje (o Kubernetes não deixa trocar)
    "ALTER TABLE backups ADD COLUMN offsite_at REAL",                        # quando a cópia chegou ao lugar de fora
    "ALTER TABLE services ADD COLUMN backup_every_h INTEGER DEFAULT 24",
    "ALTER TABLE services ADD COLUMN backup_keep INTEGER DEFAULT 3",
    "ALTER TABLE services ADD COLUMN backup_skip TEXT",                      # pastas que não são copiadas (JSON); vazio = ninguém escolheu ainda
    "ALTER TABLE services ADD COLUMN last_backup_at REAL",
    "ALTER TABLE databases ADD COLUMN pitr_days INTEGER DEFAULT 0",      # por quantos dias dá para voltar a um minuto; 0 = desligado
    "ALTER TABLE apps ADD COLUMN git_account INTEGER DEFAULT 0",             # o código pode ser baixado com o token de Integrações (quem escolheu o repositório podia usar a conta)
    "ALTER TABLE apps ADD COLUMN deps_auto INTEGER DEFAULT 0",               # conferir dependências toda semana e abrir um pull request com as atualizações
    "ALTER TABLE apps ADD COLUMN alert_limits TEXT DEFAULT ''",              # avisos de uso desta aplicação (JSON); vazio = segue os gerais
]


# colunas cujo conteúdo é cifrado em repouso (a leitura decifra sozinha em q/one; a escrita usa db.seal)
SEALED_COLUMNS = [("registries", "secret"), ("services", "env"), ("catalog_installs", "payload"), ("catalog_installs", "result"), ("envs", "value"), ("env_group_vars", "value"), ("databases", "db_password"), ("databases", "origin"), ("apps", "git_token"), ("apps", "webhook_secret"), ("apps", "env_applied"), ("apps", "access_hash"), ("infra_workspaces", "vars"), ("users", "totp_secret"), ("secret_vaults", "secrets"), ("vault_copies", "value"), ("ansible_repos", "token"), ("ansible_repos", "vault_password"), ("ansible_tasks", "vars"), ("app_tests", "token")]
SEALED_SETTINGS = {"github_token", "github_app_key", "gitlab_token", "ai_key", "ai_key_gemini", "ai_key_anthropic", "ai_key_openai", "smtp_password", "wa_token", "tg_token", "notify_webhook", "notify_urls", "action_secret", "metrics_token", "captcha_secret", "google_client_secret", "ansible_secrets", "offsite_secret", "offsite_passphrase", "heartbeat_url", "grafana_password", "tunnel_api_token", "tunnel_token"}


WAIT_SECONDS = 30             # o outro processo do painel (routines.py) pode estar gravando
SHRINK_FROM = 16 << 20           # abaixo disso, o espaço livre dentro do arquivo não incomoda ninguém


class DB:
    def __init__(self, path, vault=None) -> None:
        self.conn = sqlite3.connect(str(path), timeout=WAIT_SECONDS, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.lock, self.path = threading.RLock(), Path(path)
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.execute("PRAGMA synchronous=NORMAL")      # com WAL é seguro e evita um fsync a cada gravação (amostras a cada 15 s)
            self.conn.execute("PRAGMA temp_store=MEMORY")
            self.conn.execute("PRAGMA cache_size=-8192")         # 8 MB de cache de páginas
            self.conn.execute("PRAGMA journal_size_limit=33554432")
            migrations.migrate(self.conn, path, SCHEMA, MIGRATIONS, __version__)
        self.vault, self.key_source = vault, ""
        if vault is not None or str(path) != ":memory:":
            require_aes()
        if self.vault is None and str(path) != ":memory:":
            has = self._has_sealed()
            self.vault, self.key_source = Vault.load(Path(path).parent, create=not has)
            if self.vault is None:
                raise VaultError("o banco tem segredos cifrados, mas a chave mestra não foi encontrada. Restaure data/master.key ou defina PANEL_MASTER_KEY.")
            self._finish_key_change(Path(path).parent)
        if self.vault:
            self._selfcheck()
            self.seal_existing()

    def _finish_key_change(self, folder) -> None:
        """A máquina caiu entre cifrar com a chave nova e guardá-la no lugar da antiga: a que abre o banco é a que vale."""
        coming = folder / NEXT_KEY
        if self.key_source != "arquivo" or not coming.exists():
            return
        try:
            self._selfcheck()
        except VaultError:
            new = Vault.from_text(coming.read_text())
            old, self.vault = self.vault, new
            try:
                self._selfcheck()
            except VaultError:
                self.vault = old
                raise
            coming.replace(folder / "master.key")
        else:
            coming.unlink()

    def _has_sealed(self) -> bool:
        for t, c in SEALED_COLUMNS:
            if self.conn.execute(f"SELECT 1 FROM {t} WHERE {c} LIKE 'enc:%' LIMIT 1").fetchone():
                return True
        return bool(self.conn.execute("SELECT 1 FROM settings WHERE value LIKE 'enc:%' LIMIT 1").fetchone())

    def _selfcheck(self) -> None:
        """Falha cedo (e com mensagem clara) se a chave não corresponder ao banco."""
        for t, c in [*SEALED_COLUMNS, ("settings", "value")]:
            r = self.conn.execute(f"SELECT {c} FROM {t} WHERE {c} LIKE 'enc:%' LIMIT 1").fetchone()
            if r:
                self.vault.open(r[0])
                return

    def seal(self, v):
        return self.vault.seal(v) if (self.vault and isinstance(v, str)) else v

    def not_aes(self) -> list[Any]:
        """[(tabela, coluna, rowid ou chave, valor como está no arquivo)] do que ainda não está em AES-GCM."""
        out = []
        for t, c in SEALED_COLUMNS:
            out += [(t, c, i, v) for i, v in self.conn.execute(f"SELECT rowid, {c} FROM {t} WHERE {c}<>'' AND {c} NOT LIKE '{P_AES}%'")]  # nosec B608: nomes fixos
        out += [("settings", "value", k, v) for k, v in self.conn.execute(f"SELECT key, value FROM settings WHERE value<>'' AND value NOT LIKE '{P_AES}%'") if k in SEALED_SETTINGS]  # nosec B608
        return out

    def seal_existing(self) -> int:
        """Passa para AES-GCM o que estiver em texto puro ou na cifra das versões antigas, tudo ou nada. Idempotente."""
        with self.lock:
            rows = self.not_aes()
            if rows:
                self.conn.execute("BEGIN IMMEDIATE")
                try:
                    for t, c, i, v in rows:
                        self.conn.execute(f"UPDATE {t} SET {c}=? WHERE {'key' if t == 'settings' else 'rowid'}=?", (self.vault.seal(self.vault.open(v)), i))  # nosec B608: nomes fixos
                    self.conn.execute("COMMIT")
                except BaseException:
                    self.conn.execute("ROLLBACK")
                    raise
        return len(rows)

    def rekey(self, new_vault) -> int:
        """Rotação da chave mestra: reabre tudo com a chave antiga e cifra de novo com a nova, numa única transação (tudo ou nada)."""
        if not self.vault:
            raise VaultError("o painel está sem cofre; nada a rotacionar")
        n = 0
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                for t, c in SEALED_COLUMNS:
                    for rowid, val in self.conn.execute(f"SELECT rowid, {c} FROM {t} WHERE {c} LIKE 'enc:%'").fetchall():
                        self.conn.execute(f"UPDATE {t} SET {c}=? WHERE rowid=?", (new_vault.seal(self.vault.open(val)), rowid))
                        n += 1
                for key in SEALED_SETTINGS:
                    r = self.conn.execute("SELECT value FROM settings WHERE key=? AND value LIKE 'enc:%'", (key,)).fetchone()
                    if r:
                        self.conn.execute("UPDATE settings SET value=? WHERE key=?", (new_vault.seal(self.vault.open(r[0])), key))
                        n += 1
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
            self.vault = new_vault
        return n

    def _open(self, row):
        if self.vault:
            for k, v in row.items():
                if isinstance(v, str) and v.startswith("enc:"):
                    row[k] = self.vault.open(v)
        return row

    def q(self, sql, args=()) -> list[Any]:
        with self.lock:
            return [self._open(dict(r)) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql, args=()) -> Any:
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def x(self, sql, args=()) -> int:
        with self.lock:
            return self.conn.execute(sql, args).lastrowid      # type: ignore[return-value]  # só fica vazio antes de qualquer INSERT, e quem usa o valor acabou de fazer um

    def count_x(self, sql, args=()) -> int:
        """Como `x`, mas devolve quantas linhas mudaram."""
        with self.lock:
            return self.conn.execute(sql, args).rowcount

    def shrink(self) -> bool:
        """Devolve ao disco o espaço do que foi apagado, se for mais da metade do arquivo. As telas esperam enquanto isso (menos de 1 s a cada 50 MB)."""
        with self.lock:
            free, pages, size = (self.conn.execute(f"PRAGMA {p}").fetchone()[0] for p in ("freelist_count", "page_count", "page_size"))
            if free * size < SHRINK_FROM or free * 2 < pages or shutil.disk_usage(self.path.parent).free < 3 * (pages - free) * size:
                return False
            self.conn.execute("PRAGMA temp_store=FILE")         # a cópia passa pelo disco, e não pela memória
            try:
                self.conn.execute("VACUUM")
                self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                self.conn.execute("PRAGMA temp_store=MEMORY")
            return True

    def many(self, sql, rows) -> None:
        """Várias linhas numa transação só: uma ida ao disco em vez de uma por linha."""
        if rows:
            with self.lock:
                self.conn.execute("BEGIN")
                try:
                    self.conn.executemany(sql, rows)
                    self.conn.execute("COMMIT")
                except BaseException:
                    self.conn.execute("ROLLBACK")
                    raise

    def setting(self, key, default="") -> str:
        r = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return r["value"] if r else default

    def setting_at(self, key) -> float | None:
        """Quando o valor mudou pela última vez (None em bancos anteriores a esta coluna)."""
        r = self.one("SELECT updated_at FROM settings WHERE key=?", (key,))
        return r["updated_at"] if r else None

    def set_setting(self, key, value) -> None:
        if key in SEALED_SETTINGS:
            if value == self.setting(key):
                return              # salvar de novo o mesmo segredo não é uma troca
            value = self.seal(value)
        self.x("INSERT INTO settings(key,value,updated_at) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
               (key, value, time.time()))

    def audit(self, user, action, target="", detail="", ip="") -> None:
        self.x("INSERT INTO audit(ts,user,action,target,detail,ip) VALUES(?,?,?,?,?,?)", (time.time(), user, action, target, detail[:500], ip))
