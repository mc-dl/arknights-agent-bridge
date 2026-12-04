import json
import shutil
import tempfile
import unittest
from pathlib import Path

from arkbridge.config import Config
from arkbridge.dataset_export import export_dataset
from arkbridge.state import StateStore


class DatasetExportTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.config = Config(dataset_root=self.root / 'dataset',
                             maa_project_root=self.root / 'maa',
                             mastery_project_root=self.root / 'mastery',
                             output_dir=self.root / 'data/runs')
        self.config.output_dir.mkdir(parents=True)
        # one tap-verified action record with the fields produced at runtime
        actions = self.config.output_dir / 'actions'
        actions.mkdir()
        (actions / 'tap_fix1.json').write_text(json.dumps({
            'kind': 'tap_verified', 'created_at': 1793970310.0,
            'reason': '首次真机执行：主页右下任务tile(锚点规则)',
            'observation_id': 'obs_ref', 'coordinates': [1255, 875],
            'input_kind': 'touchscreen', 'executed': True, 'status': 'tapped',
            'anchor': [1140, 810, 1360, 930],
            'identity_check': {'method': 'anchor_crop', 'identity_ok': True,
                               'target_ratio': 3.7e-05},
            'observation_before': {'observation_id': 'obs_pre', 'sha256': 'a'},
            'observation_after': {'observation_id': 'obs_post', 'sha256': 'b'},
        }, ensure_ascii=False), encoding='utf-8')
        # a malformed action record that must be skipped without failing the run
        (actions / 'tap_bad.json').write_text('{not json', encoding='utf-8')
        # two traces: one approved, one unreviewed
        traces = self.config.output_dir / 'traces'
        traces.mkdir()
        messages = [{'role': 'user', 'content': '任务说明'},
                    {'role': 'assistant', 'reasoning_content': 'private-internal',
                     'content': '回答'}]
        base = {'schema': 'arkbridge.trace.v1',
                'notice': 'Observation trace',
                'result': {'status': 'completed', 'executed': False, 'messages': messages}}
        (traces / 'trace_approved.json').write_text(json.dumps(dict(
            base, created_at='x', training_ready=True, human_reviewed=True, result=base['result']),
            ensure_ascii=False), encoding='utf-8')
        (traces / 'trace_unreviewed.json').write_text(json.dumps(dict(
            base, created_at='y', training_ready=False, human_reviewed=False, result=base['result']),
            ensure_ascii=False), encoding='utf-8')
        (traces / 'trace_broken.json').write_text('[]', encoding='utf-8')
        # one pending evidence row in the state store
        self.store = StateStore(self.config.output_dir / 'state.sqlite')
        self.store.update('CN', self.store.game_day(), 'daily/free-pull', 'pending',
                          {'mode': 'dry_run', 'module': 'free-pull'})
        self.out = self.root / 'dataset_out'

    def tearDown(self):
        self.temp.cleanup()

    def test_default_export_shares_gated_results_and_rag_facts(self):
        result = export_dataset(self.config, output_dir=self.out)
        self.assertEqual(set(result['files']), {'rag_chunks', 'sft_samples'})
        rag_path = Path(result['files']['rag_chunks']['path'])
        rows = [json.loads(line) for line in rag_path.read_text(encoding='utf-8').splitlines() if line]
        kinds = {row['chunk_type'] for row in rows}
        self.assertIn('verified_action', kinds)
        self.assertIn('state_evidence', kinds)
        action = next(r for r in rows if r['chunk_type'] == 'verified_action')
        self.assertEqual(action['coordinates'], [1255, 875])
        self.assertEqual(action['input_kind'], 'touchscreen')
        self.assertIn('input touchscreen tap', action['text'])
        manifest = json.loads((self.out / 'manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(manifest['files']['rag_chunks']['rows'], len(rows))

    def test_unreviewed_traces_are_excluded_by_default(self):
        export_dataset(self.config, output_dir=self.out)
        rows = self._sft_rows()
        self.assertEqual([row['review_status'] for row in rows], ['approved'])

    def test_all_flag_exports_unreviewed_as_candidates(self):
        export_dataset(self.config, include_unreviewed=True, output_dir=self.out)
        rows = self._sft_rows()
        self.assertEqual(sorted(row['review_status'] for row in rows), ['approved', 'unreviewed'])
        unreviewed = next(r for r in rows if r['review_status'] == 'unreviewed')
        self.assertFalse(unreviewed['training_ready'])
        text = (self.out / 'sft_samples.jsonl').read_text(encoding='utf-8')
        self.assertNotIn('private-internal', text, 'provider reasoning must never be exported')
        self.assertNotIn('base64,', text)

    def test_review_ledger_approves_and_rejects(self):
        out = self.out
        out.mkdir(parents=True, exist_ok=True)
        (out / 'review.json').write_text(json.dumps({
            'sft_trace_approved': {'verdict': 'approved', 'note': 'checked by user'},
            'sft_trace_unreviewed': {'verdict': 'rejected', 'note': 'bad answer'},
        }, ensure_ascii=False), encoding='utf-8')
        result = export_dataset(self.config, output_dir=out)
        rows = self._sft_rows()
        self.assertEqual([r['review_status'] for r in rows], ['approved'])
        self.assertTrue(rows[0]['training_ready'])
        self.assertEqual(rows[0]['review_note'], 'checked by user')
        self.assertNotIn('sft_trace_unreviewed', [r['id'] for r in rows])
        self.assertEqual(result['files']['sft_samples']['rejected'], ['sft_trace_unreviewed'])

    def test_skip_flags_and_malformed_inputs(self):
        result = export_dataset(self.config, sft=False, rag=False, output_dir=self.out)
        self.assertEqual(result['files'], {})
        manifest = json.loads((self.out / 'manifest.json').read_text(encoding='utf-8'))
        self.assertIn('gate_notice', manifest)

    def _sft_rows(self):
        lines = (self.out / 'sft_samples.jsonl').read_text(encoding='utf-8').splitlines()
        return [json.loads(line) for line in lines if line]


if __name__ == '__main__':
    unittest.main()
