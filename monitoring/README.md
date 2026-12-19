The monitoring stack runs as native systemd services on `pi` (Debian 12 ARM64).
Ansible manages the deployments, Grafana provisioning, and backup timer.
See [the deployment decision](docs/architecture.md) for the comparison with
Docker and systemd-sysext and the inspection findings.

The current change is prepared and check-mode validated; it has **not** been
applied to the running Pi. Inspection did not restart services. Rendered units
passed the Pi's systemd 252 verifier (using existing executable paths for the
not-yet-installed files), and its VictoriaMetrics binary accepted the proposed
flags and scrape configuration in `-promscrape.config.dryRun` mode. Backup tests
cover committed SQLite WAL data, disk/copy/upload failures, and local retention.

Files:

- `ansible/deploy.yml`: adoption/install playbook, including pre-deployment backup.
- `ansible/vars.yml`: versions, checksums, retention, resource budgets, and UIDs.
- `ansible/templates/`: service definitions and Grafana settings.
- `ansible/files/backup.py`: consistent local backups and optional restic upload.
- `grafana/dashboards/health-monitor.json`: existing dashboard exported from the Pi.
- `grafana/archive/bthome.json`: retired dashboard, archived but not provisioned.
- [`../shelly/victoriametrics/grafana-dashboard.json`](../shelly/victoriametrics/grafana-dashboard.json):
  canonical Shelly dashboard, reused by provisioning without maintaining a second copy.
- [Backup and restore instructions](docs/backups.md), including S3 and NAS options.

## Preview and deploy

The controller needs Python 3.12 or later, SSH access through the existing `pi`
alias, and passwordless sudo on the Pi (or pass `--ask-become-pass`). The target
needs Debian 12 ARM64 and Python 3.11. No Ansible agent runs on the Pi.

From the repository root:

```sh
python3 -m venv .venv
.venv/bin/pip install -r monitoring/ansible/requirements.txt
cd monitoring/ansible
../../.venv/bin/ansible-playbook deploy.yml --syntax-check
../../.venv/bin/ansible-playbook deploy.yml --check --diff
```

Check mode previews configuration and package changes. Downloads, binary
adoption, backups, plugin installation, restarts, and health checks are skipped.
It is not an end-to-end deployment test. On an empty host some tasks depend on
accounts or directories created by package installation, so start by reviewing
the configuration locally; the checked adoption target is the existing Pi.

Apply explicitly when ready for brief service restarts:

```sh
../../.venv/bin/ansible-playbook deploy.yml
```

Every apply first makes a root-only `pre-deploy-*` recovery copy if either
service is already installed. Failure to back up aborts adoption. These copies
are retained until manually removed. The playbook then installs pinned
artifacts, writes configuration, and restarts only services notified by changed
configuration. Subsequent unchanged runs still create a recovery copy but do
not intentionally restart services. It does not uninstall any other Pi services.

VictoriaMetrics retains `/var/lib/victoria-metrics`, port 8428, and five-year
retention. A root-owned versioned binary replaces use of the existing executable
owned by `jakub`. `StateDirectory=` transfers the database to `victoriametrics`
when systemd starts the new service, after the old process has stopped.
The old `/usr/local/bin/victoria-metrics` is preserved for rollback.

Grafana retains `/var/lib/grafana`, its users, plugins, SQLite databases, and
port 3000. Provisioning reuses the existing datasource and dashboard UIDs.
The new small `grafana.ini` replaces the inspected all-default configuration;
review the diff before applying if you have since customized it. Dashboard
edits become repo-managed; export UI experiments back to JSON before deploying.
Unrelated data sources and dashboards are not pruned.

For host-specific overrides, create gitignored `ansible/local.yml` and pass
`-e @local.yml` to preview and apply. Preserve the default port/listen settings
unless you also update the clients, self-scrape targets, and backup URL.

## Verify after applying

```sh
ssh pi 'systemctl status victoriametrics grafana-server monitoring-backup.timer --no-pager'
ssh pi 'systemctl show victoriametrics -p User -p MemoryCurrent -p MemoryMax'
ssh pi 'curl -fsS http://127.0.0.1:8428/health'
ssh pi 'curl -fsS http://127.0.0.1:3000/api/health'
```

In Grafana or VMUI, check these queries:

```promql
shelly_power{host=~"main|workstation"}
last_over_time(shelly_climate_temperature{location=~"indoor|balcony"}[30m])
up{job=~"victoriametrics|grafana"}
vm_free_disk_space_bytes
```

Expect two plug series, two climate series once sensors have reported, and two
`up=1` series after the 30-second self-scrape interval. The playbook's HTTP
checks verify process health, not sensor freshness. There is no external alert
delivery configured yet; a dead Pi cannot alert through services on that Pi.

## Updates and recovery

The initial pins match the inspected Pi: VictoriaMetrics 1.151.0 and Grafana
12.2.0. They are an adoption baseline, not a claim that both are the newest or
currently recommended security patch. Review release/security notes and update
the version, artifact URL, and SHA-256 together in `vars.yml`. The VM binary
checksum must match the binary inside the archive too. Grafana is APT-pinned
to avoid an unrelated unattended database migration; update that pin through
this playbook during planned maintenance. Debian security updates remain managed
by the host. Do not leave application pins unreviewed indefinitely.

A backup is created before updates. Grafana downgrades are refused: an older
binary may not understand a migrated database. Roll back using a matching
database backup and package version, not just a version string. For an initial
adoption failure, the recovery copy contains the previous unit, config, data,
and VM executable. Follow [the restore procedure](docs/backups.md).

The health-monitor database and its `/home/jakub/gym` updater are existing
external state. The database is backed up and the SQLite plugin is versioned,
but this repo does not recreate that separate application's code or credentials.
On a clean host restore its database, or set `health_monitor_enabled: false`.
The disabled BTHome collector/web services are not re-enabled; the Shelly gateway
has replaced that ingestion path.

Local backup checks:

```sh
python3 -m unittest discover -s monitoring/tests -v
```
