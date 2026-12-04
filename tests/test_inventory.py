import json
from pathlib import Path
import tempfile
import unittest


class InventoryTests(unittest.TestCase):
    def packet(self, count, *, done=True, truncated=False, taskchain='Depot'):
        detail = {'what': 'DepotInfo', 'taskchain': taskchain,
                  'details': {'done': done, 'data': json.dumps({'3303': count})}}
        return dict(message=20003, details_truncated=truncated, details_json_excerpt=json.dumps(detail))

    def extract(self, packets, completed=True):
        from arkbridge.inventory import extract_inventory
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'result.json').write_text(json.dumps({'module': 'inventory', 'chain_completed': completed,
                                                        'executed': True, 'worker_exit_code': 0,
                                                        'callbacks_dropped': 0}), encoding='utf8')
            (root / 'callbacks.jsonl').write_text('\n'.join(map(json.dumps, packets)), encoding='utf8')
            return extract_inventory(root)

    def test_uses_complete_snapshot_instead_of_partial_counts(self):
        result = self.extract([self.packet(3, done=False), self.packet(65)])
        self.assertEqual(result['counts'], {'3303': 65})
        self.assertFalse(result['account_counts_manually_verified'])

    def test_refuses_incomplete_or_truncated_or_other_chain(self):
        for packet in [self.packet(65, done=False), self.packet(65, truncated=True), self.packet(65, taskchain='Award')]:
            with self.subTest(packet=packet), self.assertRaises(ValueError):
                self.extract([packet])

    def test_failed_chain_cannot_publish_inventory(self):
        with self.assertRaises(ValueError):
            self.extract([self.packet(65)], completed=False)

    def test_invalid_counts_and_contradictory_complete_frames_rejected(self):
        for rows in [[self.packet(True)], [self.packet(-2)], [self.packet(3), self.packet(65)]]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.extract(rows)
