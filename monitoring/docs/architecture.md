## Decision: native systemd, managed from the repository

Keep VictoriaMetrics single-node and Grafana as native services on this Pi.
Use Ansible for versioned installation/configuration, Grafana file provisioning
for dashboards/data sources, systemd for isolation/restarts/resource control,
and consistent snapshots with optional restic storage for recovery.

This is a judgment about the inspected host, not a claim that containers are
inherently inefficient or unsuitable for Raspberry Pi.

| Option | Benefit | Cost on this host | Decision |
| --- | --- | --- | --- |
| Native systemd | Already running; standard Grafana Debian package; VM is a single binary; existing users, paths, journald and Pi-hole coexist | Need explicit versioning, configuration management and backups | Best fit here; address the missing operational pieces |
| Docker Compose | Convenient packaging, image pinning and service composition; good if the rest of the homelab standardizes on it | Introduces a daemon/network layer and requires migration of Grafana plugins, local health SQLite database, volumes and permissions | Viable, but offers little immediate benefit for these two healthy services |
| systemd-sysext | Useful for extending an immutable OS image with versioned read-only `/usr` or `/opt` content | Requires building compatible images and coordinating OS metadata; mutable `/etc` and `/var` plus service lifecycle still need management | Poor fit for this mutable Debian/Pi-hole installation |

Systemd's own documentation says sysext is not a general dependency-aware
package manager. It becomes more interesting if the whole Pi moves to an
immutable OS with a tested image/update pipeline. Containers or sysext do not
themselves solve database backups, storage failure, or compatibility after
schema migrations.

## What was actually running on 2026-09-19

- Raspberry Pi, ARM64, Debian 12/bookworm, kernel 6.12.47, systemd 252.39.
- Approximately 8 GiB RAM; about 6.4 GiB free during inspection.
- One 64 GB-class microSD card, ext4 root, about 44 GiB free; no SSD/NVMe mounted.
- VictoriaMetrics 1.151.0, manual binary `/usr/local/bin/victoria-metrics`,
  root service, binary owned by login user `jakub`, five-year retention,
  `/var/lib/victoria-metrics`, listening on 8428. About 93 MiB RSS and 568 KiB
  on-disk data at inspection, 35 time series created since process start.
- Grafana 12.2.0 from its APT repository, user `grafana`, packaged hardened unit,
  `/var/lib/grafana`, listening on 3000. About 300 MiB RSS and 261 MiB state/plugins.
- Both services enabled, no automatic restarts recorded, and no warnings in
  the queried journal. Docker was not installed.
- No monitoring backup timer was found. No nftables rules appeared in inspection;
  this does not establish whether an upstream router firewall restricts access.
- Existing Grafana sources: VictoriaMetrics (Prometheus), health-monitor (SQLite),
  and a legacy BTHome JSON endpoint at `localhost:8000`. The legacy collector and
  web units were disabled and nothing was listening on port 8000.
- The health database updater is a separate project under `/home/jakub/gym`.

The repository contains dashboard definitions, not personal health measurements,
Grafana databases, passwords, or the updater's credentials.

## Changes that matter

1. Run VM as `victoriametrics`, not root. Install its verified executable in a
   root-owned versioned directory. Restrict writes to its state directory,
   remove capabilities, and protect kernel settings/devices/home directories.
2. Keep Grafana's existing package sandbox rather than replacing it with a
   restrictive syscall/JIT policy that may break native datasource plugins.
   Add memory accounting, restart delay and a longer shutdown allowance.
3. Give each service a 768 MiB soft memory threshold and 1 GiB hard ceiling.
   VM's 256 MiB cache budget is **not** a total-memory limit. These are starting
   budgets based on observed RSS, leaving substantial room for the host and
   Pi-hole; review OOM events before expanding workload.
4. Leave room for recovery: VM's free-space guard is 1 GiB. Keep its current
   five-year retention initially rather than deleting history during adoption.
   Limit self-scraping to a small set of health/storage/process metrics.
5. Provision Grafana with stable existing UIDs and a single source for the
   Shelly dashboard. Archive the retired BTHome dashboard without restarting its
   collectors or deleting its UI-managed source.
6. Back up the actual state. VM snapshots and SQLite online backups are suitable
   inputs to restic; copying live database files blindly is not. A local copy is
   only local recovery; an encrypted remote repository protects against losing
   the Pi/card.

## What is not solved by more systemd options

The microSD card remains the single storage device. A USB SSD/NVMe and reliable
power are the next storage improvements if this history becomes important.
The current data set is tiny, so there is no evidence of a capacity problem
today. Five-year retention and new scrapes will grow it; measure growth rather
than extrapolating from the current few hundred kilobytes. Seven full local
backup copies consume additional space and writes, so revisit staging retention
once off-device backup is configured.

VM's HTTP port currently accepts unauthenticated writes, reads, and management
requests from reachable clients. We preserve the Shelly endpoint during adoption.
Do not expose ports 8428/3000 through internet port forwarding. If the LAN includes
untrusted devices, a route-aware proxy (allow Shelly only `/write`, keep admin
APIs local) or VLAN/firewall policy is a separate useful improvement. A port-only
allowlist does not separate `/write` from snapshot/delete APIs. We do not rewrite
the whole host firewall because this Pi also provides DNS/Pi-hole.

An agent or Prometheus server is unnecessary at this scale: VM can scrape its
own health metrics and Grafana directly. No Kubernetes, VM cluster, or extra
database is justified by the observed load. If remote alert delivery is added,
define sensor freshness/backup failures and an external heartbeat for the Pi
itself; local dashboards alone cannot report total host failure.

References:

- [VictoriaMetrics single-node operation, snapshots and limits](https://docs.victoriametrics.com/victoriametrics/single-server-victoriametrics/)
- [Grafana Debian installation](https://grafana.com/docs/grafana/latest/setup-grafana/installation/debian/)
- [Grafana provisioning](https://grafana.com/docs/grafana/latest/administration/provisioning/)
- [systemd-sysext purpose and limitations](https://www.freedesktop.org/software/systemd/man/latest/systemd-sysext.html)
- [SQLite online backup API](https://www.sqlite.org/backup.html)
- [restic repository backends](https://restic.readthedocs.io/en/stable/030_preparing_a_new_repo.html)
