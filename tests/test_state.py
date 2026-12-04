from datetime import datetime
import importlib
from pathlib import Path
import tempfile
import unittest


class StateTests(unittest.TestCase):
    def setUp(self):
        try:self.module=importlib.import_module('arkbridge.state')
        except ModuleNotFoundError:self.fail('StateStore module is not implemented')
        self.temporary=tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path=Path(self.temporary.name)/'state.sqlite3'

    def test_game_day_before_and_after_shanghai_reset(self):
        store=self.module.StateStore(self.path)
        self.assertEqual(store.game_day(datetime.fromisoformat('2026-11-06T03:59:59+08:00')),'2026-11-05')
        self.assertEqual(store.game_day(datetime.fromisoformat('2026-11-06T04:00:00+08:00')),'2026-11-06')
        self.assertEqual(store.game_day(datetime.fromisoformat('2026-11-05T20:00:00+00:00')),'2026-11-06')
        with self.assertRaises(ValueError):store.game_day(datetime(2026,11,6))

    def test_configurable_reset_hour(self):
        store=self.module.StateStore(self.path,reset_hour=6)
        self.assertEqual(store.game_day(datetime.fromisoformat('2026-11-06T05:59:59+08:00')),'2026-11-05')
        with self.assertRaises(ValueError):self.module.StateStore(self.path,reset_hour=24)

    def test_persistent_key_scoping_and_evidence(self):
        store=self.module.StateStore(self.path)
        self.assertIsNone(store.get('cn','2026-11-06','daily'))
        store.update('cn','2026-11-06','daily','running',{'screenshot':'before.png'},updated_at=100)
        row=self.module.StateStore(self.path).get('cn','2026-11-06','daily')
        self.assertEqual(row['status'],'running')
        self.assertEqual(row['evidence'],{'screenshot':'before.png'})
        self.assertIsNone(store.get('bilibili','2026-11-06','daily'))
        self.assertIsNone(store.get('cn','2026-11-07','daily'))

    def test_complete_requires_evidence_and_cannot_rerun_without_reset(self):
        store=self.module.StateStore(self.path)
        with self.assertRaises(ValueError):store.update('cn','2026-11-06','daily','complete',{},updated_at=100)
        store.update('cn','2026-11-06','daily','complete',{'verified':True},updated_at=100)
        with self.assertRaises(ValueError):store.update('cn','2026-11-06','daily','running',{},updated_at=101)
        store.update('cn','2026-11-06','daily','running',{},updated_at=101,reset=True)
        self.assertEqual(store.get('cn','2026-11-06','daily')['status'],'running')

    def test_old_or_equal_timestamp_cannot_overwrite_state(self):
        store=self.module.StateStore(self.path)
        store.update('cn','2026-11-06','daily','complete',{'verified':True},updated_at=100)
        for timestamp in [99,100]:
            with self.subTest(timestamp=timestamp),self.assertRaises(ValueError):
                store.update('cn','2026-11-06','daily','blocked',{'reason':'old'},updated_at=timestamp,reset=True)
        self.assertEqual(store.get('cn','2026-11-06','daily')['status'],'complete')

    def test_invalid_status_or_nonfinite_timestamp_is_rejected(self):
        store=self.module.StateStore(self.path)
        with self.assertRaises(ValueError):store.update('cn','2026-11-06','daily','success',{})
        for timestamp in [float('nan'),float('inf')]:
            with self.assertRaises(ValueError):store.update('cn','2026-11-06','daily','running',{},updated_at=timestamp)

    def test_list_scopes_server_and_day_and_returns_decoded_evidence(self):
        store=self.module.StateStore(self.path)
        store.update('cn','2026-11-06','z_daily','running',{'screenshot':'z.png'},updated_at=100)
        store.update('cn','2026-11-06','a_base','blocked',{'reason':'occupied'},updated_at=100)
        store.update('bilibili','2026-11-06','other','running',{},updated_at=100)
        store.update('cn','2026-11-05','previous','running',{},updated_at=100)
        records=store.list_tasks('cn','2026-11-06')
        self.assertEqual([r['task_id'] for r in records],['a_base','z_daily'])
        self.assertEqual(records[1]['evidence'],{'screenshot':'z.png'})
        self.assertEqual(store.list_tasks('cn','2026-11-07'),[])
