import unittest
from unittest.mock import patch

from arkbridge import navigate


class IdentifyTest(unittest.TestCase):
    def test_identify_picks_highest_scoring_page(self):
        scores = {
            'page_home': 0.42,
            'page_base_bright': 0.93,
            'page_base_dim': 0.31,
            'page_room_sign': 0.55,
            'panel_vol3': 0.22,
            'panel_slot': 0.18,
            'page_corridor': 0.4,
        }

        def fake_locate(_config, name, threshold=0.0, image_path=None):
            return {'template': name, 'score': scores[name], 'matched': scores[name] >= threshold,
                    'threshold': threshold, 'center': [1, 2], 'box': [0, 0, 1, 1],
                    'elapsed_ms': 1.0}

        with patch.object(navigate, 'locate', side_effect=fake_locate):
            result = navigate.identify(object(), image_path='x.png')
        self.assertEqual(result['page'], 'base')
        self.assertAlmostEqual(result['score'], 0.93, places=4)
        self.assertEqual(set(result['scores']), set(scores))

    def test_page_registry_targets_are_registered(self):
        # every page must have at least one (template, floor) pair
        for page, entries in navigate.PAGE_TEMPLATES.items():
            self.assertTrue(entries, f'{page} has no templates')
            for name, floor in entries:
                self.assertIsInstance(name, str)
                self.assertGreater(floor, 0.0)
                self.assertLessEqual(floor, 1.0)


if __name__ == '__main__':
    unittest.main()
