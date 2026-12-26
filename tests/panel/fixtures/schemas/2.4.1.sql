-- Formato do banco criado pela versão 2.4.1. Gerado; não edite.
CREATE TABLE access_invites(email TEXT PRIMARY KEY, role TEXT NOT NULL DEFAULT 'viewer', note TEXT DEFAULT '', created_by TEXT DEFAULT '', created_at REAL, used_at REAL, client_id INTEGER);
CREATE TABLE alerts(id INTEGER PRIMARY KEY, key TEXT NOT NULL, severity TEXT, title TEXT, detail TEXT, since REAL, resolved_at REAL);
CREATE TABLE ansible_cfg_versions(id INTEGER PRIMARY KEY, ts REAL, user TEXT, note TEXT DEFAULT '', values_json TEXT, inventory TEXT);
CREATE TABLE ansible_files(repo_id INTEGER NOT NULL, path TEXT NOT NULL, content TEXT NOT NULL, updated_by TEXT, updated_at REAL, PRIMARY KEY(repo_id, path));
CREATE TABLE ansible_jobs(id INTEGER PRIMARY KEY, status TEXT, mode TEXT, playbook TEXT, tags TEXT DEFAULT '', limit_hosts TEXT DEFAULT '', actor TEXT, started_at REAL, finished_at REAL,
  rc INTEGER, summary TEXT DEFAULT '{}', log TEXT DEFAULT '', task_id INTEGER, task_name TEXT DEFAULT '', repo_name TEXT DEFAULT '', sha TEXT DEFAULT '', trigger TEXT DEFAULT 'manual');
CREATE TABLE ansible_queue(id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL, actor TEXT, trigger TEXT, created_at REAL);
CREATE TABLE ansible_repos(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, url TEXT NOT NULL, branch TEXT DEFAULT 'main', token TEXT DEFAULT '', vault_password TEXT DEFAULT '', sha TEXT DEFAULT '', commit_msg TEXT DEFAULT '',
  commit_author TEXT DEFAULT '', playbooks TEXT DEFAULT '[]', runs_local INTEGER DEFAULT 0, deps_error TEXT DEFAULT '', synced_at REAL, created_by TEXT, created_at REAL);
CREATE TABLE ansible_runs(id INTEGER PRIMARY KEY, playbook TEXT, started_at REAL, duration REAL, status TEXT, check_mode INTEGER DEFAULT 0,
  ok INTEGER DEFAULT 0, changed INTEGER DEFAULT 0, failed INTEGER DEFAULT 0, unreachable INTEGER DEFAULT 0, skipped INTEGER DEFAULT 0, hosts TEXT DEFAULT '[]', failures TEXT DEFAULT '[]', source TEXT DEFAULT '', created_at REAL, external INTEGER DEFAULT 0);
CREATE TABLE ansible_tasks(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, description TEXT DEFAULT '', repo_id INTEGER, playbook TEXT NOT NULL, mode TEXT NOT NULL, tags TEXT DEFAULT '[]', limit_hosts TEXT DEFAULT '[]',
  groups_map TEXT DEFAULT '{}', vars TEXT DEFAULT '[]', options TEXT DEFAULT '{}', schedule TEXT DEFAULT '', schedule_on INTEGER DEFAULT 0, last_fire TEXT DEFAULT '', next_id INTEGER, created_by TEXT, created_at REAL, updated_at REAL);
CREATE TABLE app_databases(app_id INTEGER NOT NULL, database_id INTEGER NOT NULL, env_name TEXT NOT NULL, PRIMARY KEY(app_id,database_id));
CREATE TABLE app_env_groups(app_id INTEGER NOT NULL, group_id INTEGER NOT NULL, PRIMARY KEY(app_id,group_id));
CREATE TABLE app_tests(id INTEGER PRIMARY KEY, app_id INTEGER NOT NULL, name TEXT NOT NULL, source TEXT NOT NULL, kind TEXT DEFAULT '', config TEXT DEFAULT '{}', image TEXT DEFAULT '', command TEXT DEFAULT '',
  dir TEXT DEFAULT '.', repo_url TEXT DEFAULT '', branch TEXT DEFAULT 'main', token TEXT DEFAULT '', opens_app INTEGER DEFAULT 0, env_keys TEXT DEFAULT '[]', moment TEXT DEFAULT 'before', schedule TEXT DEFAULT '', last_fire TEXT DEFAULT '',
  blocking INTEGER DEFAULT 1, enabled INTEGER DEFAULT 1, locked INTEGER DEFAULT 0, minutes INTEGER DEFAULT 15, memory TEXT DEFAULT '1g', created_by TEXT, created_at REAL, updated_at REAL);
CREATE TABLE app_volumes(app_id INTEGER NOT NULL, name TEXT NOT NULL, path TEXT NOT NULL, PRIMARY KEY(app_id,name));
CREATE TABLE apps(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, slug TEXT UNIQUE NOT NULL,
  repo_url TEXT NOT NULL, git_token TEXT DEFAULT '', branch TEXT DEFAULT 'main', context_dir TEXT DEFAULT '.',
  dockerfile TEXT DEFAULT 'Dockerfile', container_port INTEGER DEFAULT 3000, host_port INTEGER UNIQUE,
  health_path TEXT DEFAULT '/health', test_image TEXT DEFAULT '', test_command TEXT DEFAULT '',
  trivy INTEGER DEFAULT 0, auto_deploy INTEGER DEFAULT 1, replicas INTEGER DEFAULT 1, server_ids TEXT DEFAULT '', domain TEXT DEFAULT '', require_approval INTEGER DEFAULT 0, backup_before_deploy INTEGER DEFAULT 0, release_command TEXT DEFAULT '', repo_env TEXT DEFAULT '{}', webhook_secret TEXT, last_seen_sha TEXT DEFAULT '',
  current_deployment_id INTEGER, memory TEXT DEFAULT '512m', cpus TEXT DEFAULT '1', created_at REAL, pipeline_toml TEXT DEFAULT '', require_ci INTEGER DEFAULT 0, custom_stages TEXT DEFAULT '[]', kind TEXT DEFAULT 'web', schedule TEXT DEFAULT '', run_command TEXT DEFAULT '', strategy TEXT DEFAULT 'rolling', rollout TEXT DEFAULT '{}', client_id INTEGER, preview_of INTEGER, pr_number INTEGER, pr_title TEXT DEFAULT '', previews_enabled INTEGER DEFAULT 0, preview_opts TEXT DEFAULT '{}', preview_db INTEGER, terminal_enabled INTEGER DEFAULT 0, sec_policy TEXT DEFAULT '', sec_repo TEXT DEFAULT '', compose_file TEXT DEFAULT '', compose_service TEXT DEFAULT '', trivy_block INTEGER DEFAULT 1, store_item TEXT DEFAULT '', compose_services TEXT DEFAULT '', pipeline_follow TEXT DEFAULT '', environment TEXT DEFAULT '', test_gate INTEGER DEFAULT 1, deploy_window TEXT DEFAULT '', tags TEXT DEFAULT '[]', git_account INTEGER DEFAULT 0, deps_auto INTEGER DEFAULT 0, alert_limits TEXT DEFAULT '');
CREATE TABLE artifacts(id INTEGER PRIMARY KEY, deployment_id INTEGER UNIQUE NOT NULL, app_id INTEGER NOT NULL, image TEXT NOT NULL, image_id TEXT DEFAULT '', commit_sha TEXT DEFAULT '',
  sbom_sha256 TEXT DEFAULT '', sbom_file TEXT DEFAULT '', sbom_source TEXT DEFAULT '', components INTEGER DEFAULT 0, summary TEXT DEFAULT '{}', payload TEXT DEFAULT '', signature TEXT DEFAULT '', created_at REAL,
  last_verified_at REAL, last_verify TEXT DEFAULT '');
CREATE TABLE audit(id INTEGER PRIMARY KEY, ts REAL, user TEXT, action TEXT, target TEXT, detail TEXT, ip TEXT);
CREATE TABLE auth_tickets(hash TEXT PRIMARY KEY, kind TEXT NOT NULL, user_id INTEGER DEFAULT 0, data TEXT DEFAULT '{}', expires_at REAL NOT NULL, created_at REAL, ip TEXT DEFAULT '', used INTEGER DEFAULT 0);
CREATE TABLE backups(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, ref_id INTEGER, ref_name TEXT, file TEXT, size INTEGER DEFAULT 0, sha256 TEXT DEFAULT '',
  status TEXT DEFAULT 'running', trigger TEXT DEFAULT 'manual', created_by TEXT, created_at REAL, note TEXT DEFAULT '', offsite_at REAL);
CREATE TABLE catalog_installs(id INTEGER PRIMARY KEY, name TEXT NOT NULL, title TEXT, item_id INTEGER, kind TEXT NOT NULL, status TEXT DEFAULT 'queued', step TEXT DEFAULT 'image',
  error TEXT DEFAULT '', log TEXT DEFAULT '', payload TEXT DEFAULT '', result TEXT DEFAULT '', ref_kind TEXT, ref_id INTEGER, created_by TEXT, created_at REAL, finished_at REAL);
CREATE TABLE catalog_items(id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL, key TEXT NOT NULL, title TEXT, description TEXT, category TEXT,
  logo TEXT, image TEXT, is_db INTEGER DEFAULT 0, unsupported TEXT DEFAULT '', spec TEXT, summary TEXT DEFAULT '', find TEXT DEFAULT '', UNIQUE(source_id,key));
CREATE TABLE catalog_sources(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, kind TEXT NOT NULL, url TEXT, enabled INTEGER DEFAULT 1,
  last_fetch REAL, last_error TEXT DEFAULT '', item_count INTEGER DEFAULT 0, builtin INTEGER DEFAULT 0, created_at REAL);
CREATE TABLE certs(domain TEXT PRIMARY KEY, state TEXT NOT NULL, detail TEXT DEFAULT '', issuer TEXT DEFAULT '', issued_at REAL, expires_at REAL, checked_at REAL NOT NULL);
CREATE TABLE clients(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, slug TEXT UNIQUE NOT NULL, status_token TEXT NOT NULL, status_public INTEGER DEFAULT 1, title TEXT DEFAULT '', contact TEXT DEFAULT '', price_cpu_h REAL DEFAULT 0, price_gb_h REAL DEFAULT 0, price_backup_gb REAL DEFAULT 0, created_at REAL, net_isolated INTEGER DEFAULT 0, max_apps INTEGER DEFAULT 0);
CREATE TABLE code_changes(id INTEGER PRIMARY KEY, app_id INTEGER NOT NULL, kind TEXT NOT NULL, deployment_id INTEGER, status TEXT NOT NULL, branch TEXT DEFAULT '', sha TEXT DEFAULT '', number INTEGER,
  url TEXT DEFAULT '', title TEXT DEFAULT '', detail TEXT DEFAULT '{}', created_by TEXT, created_at REAL, finished_at REAL);
CREATE TABLE commits(id INTEGER PRIMARY KEY, app_id INTEGER NOT NULL, sha TEXT NOT NULL, parents TEXT DEFAULT '', author_name TEXT, author_email TEXT,
  authored_at REAL, committer_name TEXT, committer_email TEXT, committed_at REAL, subject TEXT, body TEXT DEFAULT '', files_count INTEGER DEFAULT 0,
  additions INTEGER DEFAULT 0, deletions INTEGER DEFAULT 0, files TEXT DEFAULT '[]', is_merge INTEGER DEFAULT 0, imported_at REAL, UNIQUE(app_id, sha));
CREATE TABLE credential_checks(id INTEGER PRIMARY KEY, name TEXT NOT NULL, at REAL NOT NULL, ok INTEGER NOT NULL, kind TEXT DEFAULT '', detail TEXT DEFAULT '', model TEXT DEFAULT '', latency_ms INTEGER, user TEXT DEFAULT '');
CREATE TABLE cron_runs(id INTEGER PRIMARY KEY, app_id INTEGER NOT NULL, trigger TEXT, status TEXT, started_at REAL, finished_at REAL, log TEXT DEFAULT '');
CREATE TABLE ctr_samples(ts REAL, kind TEXT, ref_id INTEGER, name TEXT, server TEXT, cpu REAL, mem_mb REAL, up INTEGER);
CREATE TABLE custom_networks(name TEXT PRIMARY KEY, note TEXT DEFAULT '', internal INTEGER DEFAULT 0, subnet TEXT DEFAULT '', created_by TEXT, created_at REAL);
CREATE TABLE databases(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, engine TEXT NOT NULL,
  container TEXT, volume TEXT, db_name TEXT, db_user TEXT, db_password TEXT, port INTEGER, status TEXT DEFAULT 'created', created_at REAL,
  backup_every_h INTEGER DEFAULT 24, backup_keep INTEGER DEFAULT 7, last_backup_at REAL, storage_id INTEGER, data_base TEXT DEFAULT '', image TEXT DEFAULT '', mount TEXT DEFAULT '', pw_rotated_at REAL, origin TEXT DEFAULT '', pitr_days INTEGER DEFAULT 0);
CREATE TABLE deploy_queue(app_id INTEGER PRIMARY KEY, trigger TEXT NOT NULL, actor TEXT NOT NULL, target_sha TEXT DEFAULT '', source_id INTEGER, backup_first INTEGER DEFAULT 0,
  sha TEXT DEFAULT '', msg TEXT DEFAULT '', created_at REAL NOT NULL);
CREATE TABLE deployment_commits(deployment_id INTEGER NOT NULL, sha TEXT NOT NULL, ord INTEGER DEFAULT 0, PRIMARY KEY(deployment_id, sha));
CREATE TABLE deployments(id INTEGER PRIMARY KEY, app_id INTEGER NOT NULL, commit_sha TEXT, commit_msg TEXT,
  commit_author TEXT, branch TEXT, trigger TEXT, status TEXT, image TEXT, started_at REAL, finished_at REAL,
  created_by TEXT, rollback_of INTEGER, note TEXT DEFAULT '', approval TEXT DEFAULT '', approved_by TEXT DEFAULT '', snapshot TEXT DEFAULT '', target_sha TEXT DEFAULT '', diagnosis TEXT DEFAULT '', published INTEGER DEFAULT 0, promoted_from INTEGER);
CREATE TABLE env_group_vars(group_id INTEGER NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, secret INTEGER DEFAULT 1, PRIMARY KEY(group_id,key));
CREATE TABLE env_groups(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, description TEXT DEFAULT '');
CREATE TABLE envs(app_id INTEGER NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, secret INTEGER DEFAULT 1, updated_at REAL, PRIMARY KEY(app_id,key));
CREATE TABLE findings(key TEXT PRIMARY KEY, category TEXT, severity TEXT, title TEXT, detail TEXT, hint TEXT, ref TEXT DEFAULT '', since REAL, updated_at REAL, resolved_at REAL);
CREATE TABLE gh_state(app_id INTEGER PRIMARY KEY, data TEXT, updated_at REAL);
CREATE TABLE host_samples(ts REAL, cpu REAL, load1 REAL, mem_used_mb REAL, mem_total_mb REAL, disk_used_gb REAL, disk_total_gb REAL);
CREATE TABLE inbox(id INTEGER PRIMARY KEY, ts REAL, event TEXT, severity TEXT, title TEXT, body TEXT DEFAULT '', link TEXT DEFAULT '', app_id INTEGER, app_name TEXT DEFAULT '',
  min_role TEXT DEFAULT 'viewer', dedupe TEXT DEFAULT '', count INTEGER DEFAULT 1, about TEXT DEFAULT '', settled_at REAL);
CREATE TABLE inbox_read(user TEXT NOT NULL, inbox_id INTEGER NOT NULL, PRIMARY KEY(user, inbox_id));
CREATE TABLE infra_runs(id INTEGER PRIMARY KEY, workspace_id INTEGER NOT NULL, action TEXT, status TEXT, started_at REAL, finished_at REAL, created_by TEXT, summary TEXT DEFAULT '', log TEXT DEFAULT '', plan_hash TEXT DEFAULT '', applied_by TEXT DEFAULT '');
CREATE TABLE infra_workspaces(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, path TEXT NOT NULL, vars TEXT DEFAULT '{}', secret_vars TEXT DEFAULT '[]', var_file TEXT DEFAULT '', backend TEXT DEFAULT 'local', last_plan_id INTEGER, created_at REAL);
CREATE TABLE migration_runs(id INTEGER PRIMARY KEY, name TEXT, status TEXT, created_by TEXT, created_at REAL, started_at REAL, finished_at REAL, endpoint TEXT, region TEXT, prefix TEXT, options TEXT DEFAULT '{}', summary TEXT DEFAULT '', cutover TEXT DEFAULT '');
CREATE TABLE migration_steps(id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL, ord INTEGER, area TEXT, service TEXT, title TEXT, ref TEXT, status TEXT DEFAULT 'pendente', detail TEXT DEFAULT '', started REAL, finished REAL, verify TEXT DEFAULT '', verify_detail TEXT DEFAULT '', params TEXT DEFAULT '{}', undo TEXT DEFAULT '{}');
CREATE TABLE network_links(network TEXT NOT NULL, kind TEXT NOT NULL, ref_id INTEGER NOT NULL, PRIMARY KEY(network,kind,ref_id));
CREATE TABLE osv_cache(id TEXT PRIMARY KEY, data TEXT, fetched REAL);
CREATE TABLE registries(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, host TEXT UNIQUE NOT NULL, username TEXT NOT NULL, secret TEXT NOT NULL, created_at REAL, last_ok REAL, last_error TEXT DEFAULT '', updated_at REAL);
CREATE TABLE replicas(app_id INTEGER NOT NULL, idx INTEGER NOT NULL, server_id INTEGER, host_port INTEGER NOT NULL, PRIMARY KEY(app_id, idx));
CREATE TABLE restore_tests(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, ref_id INTEGER, ref_name TEXT, file TEXT, outside INTEGER DEFAULT 0, ok INTEGER NOT NULL, detail TEXT DEFAULT '', seconds REAL, at REAL NOT NULL);
CREATE TABLE rollout_steps(id INTEGER PRIMARY KEY, deployment_id INTEGER NOT NULL, step INTEGER, weight INTEGER, probes INTEGER, errors INTEGER, avg_ms REAL, p95_ms REAL, baseline_ms REAL, ok INTEGER, ts REAL);
CREATE TABLE samples(ts REAL, app_id INTEGER, cpu REAL, mem_mb REAL, healthy INTEGER, latency_ms REAL, up INTEGER DEFAULT 1, total INTEGER DEFAULT 1);
CREATE TABLE scans(id INTEGER PRIMARY KEY, app_id INTEGER, deployment_id INTEGER, image TEXT, ts REAL, ok INTEGER, ran INTEGER, summary TEXT);
CREATE TABLE seccomp_profiles(name TEXT PRIMARY KEY, content TEXT NOT NULL, sha256 TEXT, created_by TEXT, created_at REAL);
CREATE TABLE secret_vaults(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, kind TEXT NOT NULL, config TEXT DEFAULT '{}', secrets TEXT DEFAULT '', dev_use INTEGER DEFAULT 1,
  keep_copy INTEGER DEFAULT 1, app_ids TEXT DEFAULT '', service_id INTEGER, last_check REAL, last_ok INTEGER DEFAULT 1, last_message TEXT DEFAULT '', created_at REAL, updated_at REAL);
CREATE TABLE servers(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, host TEXT NOT NULL, ssh_user TEXT NOT NULL, ssh_port INTEGER DEFAULT 22, status TEXT DEFAULT 'unknown', detail TEXT DEFAULT '', checked_at REAL, created_at REAL, kind TEXT DEFAULT 'docker', kube_context TEXT DEFAULT '', kube_namespace TEXT DEFAULT '', kube_registry TEXT DEFAULT '', kube_load_mode TEXT DEFAULT '', kube_ingress_class TEXT DEFAULT '', kube_issuer TEXT DEFAULT '', kube_mark TEXT DEFAULT '');
CREATE TABLE service_ports(service_id INTEGER NOT NULL, host_port INTEGER NOT NULL, container_port INTEGER NOT NULL, proto TEXT DEFAULT 'tcp', PRIMARY KEY(service_id, container_port, proto));
CREATE TABLE services(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, title TEXT, image TEXT, container TEXT, env TEXT, command TEXT,
  storage_id INTEGER, data_base TEXT, mounts TEXT, status TEXT DEFAULT 'created', source TEXT, item_key TEXT, expose INTEGER DEFAULT 0, is_db INTEGER DEFAULT 0, created_at REAL, domain TEXT DEFAULT '', client_id INTEGER, domain_port INTEGER DEFAULT 0, backup_every_h INTEGER DEFAULT 24, backup_keep INTEGER DEFAULT 3, backup_skip TEXT, last_backup_at REAL);
CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT, updated_at REAL);
CREATE TABLE stages(id INTEGER PRIMARY KEY, deployment_id INTEGER NOT NULL, ord INTEGER, name TEXT,
  status TEXT DEFAULT 'pending', started_at REAL, finished_at REAL, log TEXT DEFAULT '');
CREATE TABLE storage_locations(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, path TEXT UNIQUE NOT NULL, mountpoint TEXT, device TEXT,
  fstype TEXT, note TEXT DEFAULT '', created_at REAL);
CREATE TABLE terminal_sessions(id TEXT PRIMARY KEY, user TEXT, app_id INTEGER, app_name TEXT, container TEXT, server TEXT, ip TEXT, started REAL, ended REAL, bytes_out INTEGER DEFAULT 0, bytes_in INTEGER DEFAULT 0, reason TEXT DEFAULT '', rec_file TEXT DEFAULT '');
CREATE TABLE test_runs(id INTEGER PRIMARY KEY, test_id INTEGER NOT NULL, app_id INTEGER NOT NULL, place TEXT DEFAULT '', deployment_id INTEGER, sha TEXT DEFAULT '', trigger TEXT, status TEXT, actor TEXT, started_at REAL, finished_at REAL,
  total INTEGER DEFAULT 0, failed INTEGER DEFAULT 0, skipped INTEGER DEFAULT 0, note TEXT DEFAULT '', cases TEXT DEFAULT '[]', log TEXT DEFAULT '');
CREATE TABLE tokens(token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires_at REAL NOT NULL, kind TEXT DEFAULT 'session', label TEXT, created_at REAL, last_seen REAL, ip TEXT DEFAULT '', ua TEXT DEFAULT '');
CREATE TABLE usage_hourly(hour INTEGER NOT NULL, app_id INTEGER NOT NULL, n INTEGER DEFAULT 0, up_n INTEGER DEFAULT 0, cpu_sum REAL DEFAULT 0, mem_sum REAL DEFAULT 0, lat_sum REAL DEFAULT 0, lat_n INTEGER DEFAULT 0, PRIMARY KEY(hour,app_id));
CREATE TABLE used_actions(token_id TEXT PRIMARY KEY, used_at REAL, by TEXT);
CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, pass_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('admin','dev','viewer')), disabled INTEGER DEFAULT 0, created_at REAL, totp_secret TEXT DEFAULT '', totp_enabled INTEGER DEFAULT 0, totp_last INTEGER DEFAULT 0, recovery TEXT DEFAULT '[]', email TEXT DEFAULT '', email_verified INTEGER DEFAULT 0, google_sub TEXT DEFAULT '', pw_changed_at REAL, client_id INTEGER, prefs TEXT DEFAULT '', guide_at REAL, org_admin INTEGER DEFAULT 0);
CREATE TABLE vault_copies(vault_id INTEGER NOT NULL, item TEXT NOT NULL, field TEXT NOT NULL, value TEXT NOT NULL, saved_at REAL, PRIMARY KEY(vault_id,item,field));
CREATE TABLE waivers(id INTEGER PRIMARY KEY, app_id INTEGER, fingerprint TEXT NOT NULL, reason TEXT NOT NULL, created_by TEXT, created_at REAL, expires_at REAL NOT NULL,
  revoked_at REAL, revoked_by TEXT DEFAULT '', warned INTEGER DEFAULT 0);
CREATE INDEX ix_alerts ON alerts(key,resolved_at);
CREATE INDEX ix_app_tests ON app_tests(app_id);
CREATE INDEX ix_art_image ON artifacts(image);
CREATE INDEX ix_audit_ts ON audit(ts);
CREATE INDEX ix_auth_tickets_user ON auth_tickets(user_id, kind);
CREATE INDEX ix_backups ON backups(kind,ref_id,id);
CREATE INDEX ix_code_changes ON code_changes(app_id,id);
CREATE INDEX ix_commits_app ON commits(app_id, authored_at);
CREATE INDEX ix_credential_checks ON credential_checks(name, id);
CREATE INDEX ix_cron ON cron_runs(app_id,id);
CREATE INDEX ix_ctr ON ctr_samples(kind,ref_id,ts);
CREATE INDEX ix_dep_app ON deployments(app_id,id);
CREATE INDEX ix_host ON host_samples(ts);
CREATE INDEX ix_mig_steps ON migration_steps(run_id,ord);
CREATE INDEX ix_restore_tests ON restore_tests(kind,ref_id,ref_name,id);
CREATE INDEX ix_samples ON samples(app_id,ts);
CREATE INDEX ix_scans ON scans(app_id,id);
CREATE INDEX ix_stage_dep ON stages(deployment_id,ord);
CREATE INDEX ix_test_runs ON test_runs(test_id,id);
CREATE INDEX ix_test_runs_app ON test_runs(app_id,deployment_id);
CREATE UNIQUE INDEX ix_users_email ON users(email) WHERE email<>'';
CREATE UNIQUE INDEX ix_users_google ON users(google_sub) WHERE google_sub<>'';
