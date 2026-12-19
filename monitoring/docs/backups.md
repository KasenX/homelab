## What is backed up

The daily systemd job runs around 03:30 local time, with up to 15 minutes of
jitter. It creates a VictoriaMetrics snapshot, copies its immutable contents,
and deletes only that temporary snapshot. Grafana's SQLite databases (including
the existing health-monitor DB) are copied through SQLite's online backup API
and checked with `PRAGMA quick_check`. Plugins, Grafana configuration, managed
units, and VM binaries are included. Files stay under a root-only directory.

The structure of each completed backup is:

```text
/var/backups/monitoring/daily-<UTC timestamp>/
  manifest.json
  victoria-metrics/       # Contents of a VM snapshot
  grafana/               # /var/lib/grafana, with consistent .db files
  config/etc/            # Service and Grafana configuration
  binaries/usr/local/    # VM executables
```

Seven completed daily copies are kept locally. Pre-deployment copies have a
`pre-deploy-` prefix and are not automatically pruned. Failed copies are never
published as completed. A failed remote upload marks the service failed and
retains local copies for retry. Temporary VM snapshots are cleaned up on handled
errors; a power loss or forced kill may leave a snapshot/incomplete directory
requiring inspection. No script can finish cleanup after power loss.

Before copying, the job estimates the full copy size and requires another 1 GiB
free for the host. This is a preflight guard, not a filesystem quota: concurrent
writes can still consume space. A disk-space failure requires intervention and
does not delete the last good backups to make room.

Local copies are on the same card and do **not** protect against card/Pi failure.
Restic credentials and its password file are deliberately excluded: keep those
in your password manager separately. Grafana's DB/config may contain credentials
and personal data, so only send these backups to your encrypted repository.

## S3-compatible object storage

Create a private bucket or dedicated prefix and access credentials scoped to
that repository. Restic needs list/read/write access; deletion is needed when
you intentionally prune snapshots. Do not configure an object-age lifecycle
rule that independently deletes live restic data chunks.

After applying the stack, on the Pi create the files privately:

```sh
sudo install -d -m 0700 /etc/monitoring
sudo install -m 0600 /dev/null /etc/monitoring/backup.env
sudo install -m 0600 /dev/null /etc/monitoring/restic-password
sudoedit /etc/monitoring/backup.env
sudoedit /etc/monitoring/restic-password
```

Use this environment-file structure, replacing the example values:

```ini
RESTIC_REPOSITORY=s3:https://s3.example.net/your-bucket/monitoring
RESTIC_PASSWORD_FILE=/etc/monitoring/restic-password
AWS_ACCESS_KEY_ID=your-repository-access-key
AWS_SECRET_ACCESS_KEY=your-repository-secret
# AWS_DEFAULT_REGION=us-east-1
```

The password file contains only a strong unique restic password. Record it
outside the Pi; losing it makes the encrypted backup unrecoverable. These files
are root-only and never committed to Git. Do not rerun the `install /dev/null`
commands over existing configured files: they intentionally create empty files.

Initialize the repository once, passing credentials through systemd rather than
printing them or putting them on the command line:

```sh
sudo systemd-run --wait --pipe --collect \
  -p EnvironmentFile=/etc/monitoring/backup.env \
  /usr/bin/restic init
sudo systemctl start monitoring-backup.service
sudo journalctl -u monitoring-backup.service -n 50 --no-pager
```

Subsequent scheduled backups automatically use that environment file. No
repository is initialized implicitly. A wrong repository/password causes a
visible service failure rather than silently starting another backup history.

Verify the remote repository:

```sh
sudo systemd-run --wait --pipe --collect \
  -p EnvironmentFile=/etc/monitoring/backup.env \
  /usr/bin/restic snapshots --tag homelab-monitoring
sudo systemd-run --wait --pipe --collect \
  -p EnvironmentFile=/etc/monitoring/backup.env \
  /usr/bin/restic check
```

Remote pruning is deliberately manual initially. First preview a retention
policy. `--group-by host,tags` is important because each local backup path is dated:

```sh
sudo systemd-run --wait --pipe --collect \
  -p EnvironmentFile=/etc/monitoring/backup.env \
  /usr/bin/restic forget --tag homelab-monitoring --group-by host,tags \
  --keep-daily 7 --keep-weekly 4 --keep-monthly 12 --dry-run
```

Only after reviewing that output, replace `--dry-run` with `--prune` to apply it.
Versioned buckets can retain deleted chunks and incur storage charges, so align
bucket version lifecycle with your recovery requirements. Restic deduplicates
the uncompressed backup files across runs, even though local copies are full.

## How a NAS would fit

A NAS is a separate always-on machine with storage and network file access.
You can buy an appliance or use a spare Linux PC/second Pi with an SSD. It needs
a stable LAN address, its own filesystem/dataset for backups, a dedicated backup
account, and a service such as SMB, NFS, or SFTP. A single disk works; mirrored
disks help availability but do not replace backups. Don't put it on the same
microSD card as the machine you are protecting.

For ordinary shared files, expose an authenticated SMB share. For this automated
Linux backup job, an NFS-mounted folder or restic's SFTP backend is also suitable.
The current hardened service supports an NFS path with this explicit setup:

1. On the NAS, create an export dedicated to this Pi. Grant write access to the
   backup identity and restrict the export to the Pi's address `192.168.0.188`.
   Configure UID mapping/ACLs intentionally; don't disable root-squashing on a
   broad share merely to make a permission error go away.
2. On the Pi, install `nfs-common`, create `/mnt/monitoring-backups`, and add the
   NAS export to `/etc/fstab`, for example:

   ```fstab
   nas.local:/srv/backups/pi /mnt/monitoring-backups nfs4 defaults,_netdev,nofail 0 0
   ```

3. Mount it and verify that it really is mounted before initializing restic:

   ```sh
   sudo mount /mnt/monitoring-backups
   findmnt /mnt/monitoring-backups
   ```

4. Set `RESTIC_REPOSITORY=/mnt/monitoring-backups/restic` in `backup.env`, retain
   `RESTIC_PASSWORD_FILE`, and remove the AWS variables. Add a backup service
   drop-in with `sudo systemctl edit monitoring-backup.service`:

   ```ini
   [Unit]
   RequiresMountsFor=/mnt/monitoring-backups
   AssertPathIsMountPoint=/mnt/monitoring-backups

   [Service]
   ReadWritePaths=/mnt/monitoring-backups
   ```

5. Initialize restic using the same command above, then run a backup. On later
   scheduled runs the unit must have the actual mount, so an unavailable NAS
   cannot silently redirect backups onto the Pi's root filesystem.

The NAS still shares your home's power/network/location. For protection from
theft/fire/firewall mistakes, keep an off-site copy too. If you only need backup
storage and do not already need file sharing, object storage avoids maintaining
another machine. A USB SSD on this same Pi is useful primary storage, but is not
an independent NAS backup.

## Restore and rollback

Periodically restore a backup to a spare directory or test host and open its
SQLite DBs/check VM queries. A successful upload alone is not a restore drill.

To retrieve an encrypted backup without overwriting live state:

```sh
sudo systemd-run --wait --pipe --collect \
  -p EnvironmentFile=/etc/monitoring/backup.env \
  /usr/bin/restic restore latest --tag homelab-monitoring --target /var/tmp/monitoring-restore
```

Restic preserves the backed-up absolute path below that target. Locate its
`manifest.json` and use its sibling data/config directories. Recovery is a
deliberate maintenance operation:

1. Disable the backup timer and stop Grafana and VictoriaMetrics. Stop the
   separate health database writer (`hevy-updater.timer` and any running
   `hevy-updater.service`) too if restoring that database. Prevent automatic
   restarts while recovering. Preserve the failed state under another name.
2. Restore the contents of `victoria-metrics/` to an **empty**
   `/var/lib/victoria-metrics` and `grafana/` to an **empty** `/var/lib/grafana`.
   Never merge a snapshot into an existing VM data directory or retain old
   SQLite `-wal`/`-shm` files alongside restored DBs.
3. Restore matching Grafana config (especially any encryption secret) and VM
   unit/binary. Use the Grafana package version corresponding to the backup;
   the playbook refuses a downgrade, so package rollback is a separate reviewed
   operation. Current managed configs can be redeployed for a same-version
   restore; don't start either service before its data/config is ready.
4. Set ownership of Grafana state to `grafana:grafana`. For the managed VM unit,
   set its state to `victoriametrics:victoriametrics`. The pre-adoption VM unit
   instead ran as root; use the user defined by the unit you restore.
5. Run `systemctl daemon-reload`, start VM and Grafana, check health, query both
   host labels and climate locations, and check SQLite dashboard queries. Then
   re-enable the backup timer and any paused health updater.

For rollback of the first adoption, copy the saved original
`config/etc/systemd/system/victoriametrics.service` and `config/etc/grafana/`
back, restore the saved VM executable, and remove only the newly introduced
Grafana `monitoring.conf` drop-in and `homelab.yml` provisioning files if they
did not exist in that recovery copy. Disable the new backup timer if rolling
back the entire change. Merely copying old files over new directories does not
remove new provisioning files. Restore the Grafana DB if you need to reverse
the adoption of UI dashboards/data sources by file provisioning.

References: [VM snapshots](https://docs.victoriametrics.com/victoriametrics/single-server-victoriametrics/#how-to-work-with-snapshots),
[SQLite online backup](https://www.sqlite.org/backup.html),
[restic repositories](https://restic.readthedocs.io/en/stable/030_preparing_a_new_repo.html),
[restic retention](https://restic.readthedocs.io/en/stable/060_forget.html).
