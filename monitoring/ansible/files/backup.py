#!/usr/bin/env python3
"""Consistent, root-only backups; no raw copying of live SQLite or VM data."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
import urllib.parse
import urllib.request

VM_DATA = Path('/var/lib/victoria-metrics')
GRAFANA_DATA = Path('/var/lib/grafana')
CONFIG_PATHS = (
    '/etc/grafana', '/etc/default/grafana-server', '/etc/victoriametrics',
    '/etc/systemd/system/victoriametrics.service',
    '/etc/systemd/system/grafana-server.service.d',
    '/etc/systemd/system/monitoring-backup.service',
    '/etc/systemd/system/monitoring-backup.timer',
    '/etc/apt/preferences.d/homelab-grafana',
)
BINARY_PATHS = ('/usr/local/bin/victoria-metrics', '/usr/local/lib/victoriametrics')


def require_space(destination, sources):
    # Count logical bytes conservatively, including WALs and repeated hardlinks.
    # Reserve 1 GiB for the host even if uploads fail and backups accumulate.
    required = 1024 ** 3
    for source in sources:
        source = Path(source)
        if source.is_file():
            required += source.stat().st_size
        elif source.is_dir():
            required += sum(p.stat().st_size for p in source.rglob('*') if p.is_file())
    if shutil.disk_usage(destination).free < required:
        raise RuntimeError('Insufficient free space for backup plus 1 GiB reserve')


def snapshot_api(base, operation, **params):
    url = base.rstrip('/') + '/snapshot/' + operation
    if params:
        url += '?' + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=120) as response:
        result = json.load(response)
    if result.get('status') != 'ok':
        raise RuntimeError('VictoriaMetrics snapshot API failed: ' + operation)
    return result


def backup_sqlite(source, destination):
    """SQLite's online backup API includes committed WAL data."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True)) as src:
        with closing(sqlite3.connect(destination)) as dst:
            src.backup(dst, pages=1024, sleep=0.1)
            if dst.execute('PRAGMA quick_check').fetchone() != ('ok',):
                raise RuntimeError('SQLite backup integrity check failed: ' + str(source))


def copy_grafana(source, destination):
    # Also capture the health-monitor SQLite database without personal data in Git.
    def ignore_sqlite(directory, names):
        return [name for name in names if name.endswith(('.db', '.db-wal', '.db-shm', '.db-journal'))]
    shutil.copytree(source, destination, ignore=ignore_sqlite, symlinks=True)
    for db in source.rglob('*.db'):
        backup_sqlite(db, destination / db.relative_to(source))


def prune_local(root, keep):
    # Never prune pre-deployment backups or directories not created by this tool.
    completed = sorted(p for p in root.glob('daily-*') if
                       p.is_dir() and not p.is_symlink() and (p / 'manifest.json').is_file())
    for old in completed[:-keep]:
        shutil.rmtree(old)


def create_backup(destination, vm_url, pre_deploy=False, no_upload=False, keep=7):
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(destination, 0o700)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    name = ('pre-deploy-' if pre_deploy else 'daily-') + stamp
    staging = Path(tempfile.mkdtemp(prefix='.incomplete-', dir=destination))
    snapshot = None
    completed = None
    try:
        vm_snapshot_path = None
        if VM_DATA.exists():
            snapshot = snapshot_api(vm_url, 'create')['snapshot']
            if not isinstance(snapshot, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', snapshot):
                raise RuntimeError('Unsafe snapshot name returned by VictoriaMetrics')
            vm_snapshot_path = VM_DATA / 'snapshots' / snapshot
        sources = [GRAFANA_DATA, *CONFIG_PATHS, *BINARY_PATHS]
        if vm_snapshot_path:
            sources.append(vm_snapshot_path)
        require_space(destination, sources)
        if vm_snapshot_path:
            shutil.copytree(vm_snapshot_path, staging / 'victoria-metrics')
        if GRAFANA_DATA.exists():
            copy_grafana(GRAFANA_DATA, staging / 'grafana')
        for path in CONFIG_PATHS:
            source = Path(path)
            if not source.exists():
                continue
            target = staging / 'config' / source.relative_to('/')
            target.parent.mkdir(parents=True, exist_ok=True)
            if source.is_dir():
                shutil.copytree(source, target, symlinks=True)
            else:
                shutil.copy2(source, target)
        # Preserve the pre-migration executable too; later versions live in /usr/local/lib.
        for path in BINARY_PATHS:
            source = Path(path)
            if source.exists():
                target = staging / 'binaries' / source.relative_to('/')
                target.parent.mkdir(parents=True, exist_ok=True)
                if source.is_dir():
                    shutil.copytree(source, target, symlinks=True)
                else:
                    shutil.copy2(source, target)
        manifest = {
            'format': 1, 'created_utc': stamp, 'vm_snapshot': snapshot,
            'grafana_backup': 'SQLite online backup API',
            'note': 'Restore databases while services are stopped. Restic credentials are excluded.'
        }
        (staging / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        completed = destination / name
        staging.rename(completed)
    finally:
        try:
            if snapshot:
                # Delete only our snapshot, never all snapshots from other backup jobs.
                snapshot_api(vm_url, 'delete', snapshot=snapshot)
        finally:
            if staging.exists():
                shutil.rmtree(staging)
    print('Local backup complete:', completed, flush=True)
    if os.environ.get('RESTIC_REPOSITORY') and not no_upload:
        # Stable hostname/tag identifies this backup series despite dated paths.
        subprocess.run(['restic', 'backup', '--tag', 'homelab-monitoring', str(completed)], check=True)
        print('Encrypted repository backup complete.', flush=True)
    elif not no_upload:
        print('Off-device backup is NOT configured (RESTIC_REPOSITORY is unset).', flush=True)
    # A failed upload retains all local backups for investigation/retry.
    prune_local(destination, keep)
    return completed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--destination', type=Path, default=Path('/var/backups/monitoring'))
    parser.add_argument('--vm-url', default='http://127.0.0.1:8428')
    parser.add_argument('--keep', type=int, default=7)
    parser.add_argument('--pre-deploy', action='store_true')
    parser.add_argument('--no-upload', action='store_true')
    args = parser.parse_args()
    if args.keep < 1 or not args.destination.is_absolute():
        parser.error('--keep must be positive and --destination must be absolute')
    os.umask(0o077)
    args.destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (args.destination / '.backup.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        create_backup(args.destination, args.vm_url, args.pre_deploy, args.no_upload, args.keep)


if __name__ == '__main__':
    main()
