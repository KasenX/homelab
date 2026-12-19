import importlib.util
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('backup', Path(__file__).parents[1] / 'ansible/files/backup.py')
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.vm = self.root / 'vm'
        self.grafana = self.root / 'grafana'
        self.dest = self.root / 'backups'
        self.grafana.mkdir()
        self.snapshot = self.vm / 'snapshots' / 'test-snapshot'
        self.snapshot.mkdir(parents=True)
        (self.snapshot / 'sample').write_bytes(b'immutable snapshot data')
        for name, value in [('VM_DATA', self.vm), ('GRAFANA_DATA', self.grafana), ('CONFIG_PATHS', ())]:
            context = patch.object(backup, name, value)
            context.start()
            self.addCleanup(context.stop)
        context = patch.dict('os.environ', {}, clear=True)
        context.start()
        self.addCleanup(context.stop)

    def test_sqlite_backup_includes_committed_wal_data(self):
        source = self.grafana / 'grafana.db'
        connection = sqlite3.connect(source)
        self.addCleanup(connection.close)
        connection.execute('PRAGMA journal_mode=WAL')
        connection.execute('CREATE TABLE samples(value INTEGER)')
        connection.execute('INSERT INTO samples VALUES(42)')
        connection.commit()
        self.assertTrue(Path(str(source) + '-wal').exists())
        with patch.object(backup, 'snapshot_api', return_value={'status':'ok','snapshot':'test-snapshot'}) as api:
            completed = backup.create_backup(self.dest, 'http://vm', no_upload=True)
        self.assertFalse((completed / 'grafana/grafana.db-wal').exists())
        restored = sqlite3.connect(completed / 'grafana/grafana.db')
        self.addCleanup(restored.close)
        self.assertEqual(restored.execute('SELECT value FROM samples').fetchall(), [(42,)])
        self.assertEqual((completed / 'victoria-metrics/sample').read_bytes(), b'immutable snapshot data')
        api.assert_any_call('http://vm', 'delete', snapshot='test-snapshot')

    def test_copy_failure_cleans_snapshot_and_does_not_prune(self):
        prior = self.dest / 'daily-old'
        prior.mkdir(parents=True)
        (prior / 'manifest.json').write_text('{}')
        with patch.object(backup, 'snapshot_api', return_value={'status':'ok','snapshot':'test-snapshot'}) as api:
            with patch.object(backup.shutil, 'copytree', side_effect=OSError('disk full')):
                with self.assertRaises(OSError):
                    backup.create_backup(self.dest, 'http://vm', no_upload=True)
        api.assert_any_call('http://vm', 'delete', snapshot='test-snapshot')
        self.assertTrue(prior.exists())
        self.assertEqual(list(self.dest.glob('.incomplete-*')), [])

    def test_upload_failure_retains_completed_local_backup(self):
        with patch.dict('os.environ', {'RESTIC_REPOSITORY':'s3:https://example.test/bucket'}):
            with patch.object(backup, 'snapshot_api', return_value={'status':'ok','snapshot':'test-snapshot'}):
                with patch.object(backup.subprocess, 'run', side_effect=subprocess.CalledProcessError(1, 'restic')):
                    with self.assertRaises(subprocess.CalledProcessError):
                        backup.create_backup(self.dest, 'http://vm')
        self.assertEqual(len(list(self.dest.glob('daily-*/manifest.json'))), 1)

    def test_retention_preserves_predeploy_and_unmanaged_directories(self):
        for name in ['daily-1','daily-2','daily-3','pre-deploy-1','unmanaged']:
            path = self.dest / name
            path.mkdir(parents=True)
            (path / 'manifest.json').write_text(json.dumps({'format':1}))
        backup.prune_local(self.dest, 2)
        self.assertFalse((self.dest / 'daily-1').exists())
        self.assertTrue((self.dest / 'daily-2').exists())
        self.assertTrue((self.dest / 'pre-deploy-1').exists())
        self.assertTrue((self.dest / 'unmanaged').exists())

    def test_low_disk_space_aborts_before_copy_and_deletes_snapshot(self):
        with patch.object(backup.shutil, 'disk_usage', return_value=SimpleNamespace(free=1024)):
            with patch.object(backup, 'snapshot_api', return_value={'status':'ok','snapshot':'test-snapshot'}) as api:
                with self.assertRaisesRegex(RuntimeError, 'Insufficient free space'):
                    backup.create_backup(self.dest, 'http://vm', no_upload=True)
        api.assert_any_call('http://vm', 'delete', snapshot='test-snapshot')
        self.assertEqual(list(self.dest.glob('daily-*')), [])


if __name__ == '__main__':
    unittest.main()
