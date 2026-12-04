import unittest

import numpy as np

from arkbridge.templates import _ncc


class NccTest(unittest.TestCase):
    def test_finds_exact_patch(self):
        rng = np.random.default_rng(7)
        image = rng.integers(0, 255, size=(120, 160)).astype(np.float64)
        patch = image[40:70, 60:100].copy()
        scores = _ncc(image, patch)
        self.assertEqual(scores.shape, (120 - 30 + 1, 160 - 40 + 1))
        y, x = divmod(int(np.argmax(scores)), scores.shape[1])
        self.assertEqual((y, x), (40, 60))
        self.assertAlmostEqual(float(scores[y, x]), 1.0, places=6)

    def test_brightness_shift_is_invariant(self):
        rng = np.random.default_rng(11)
        image = rng.integers(0, 255, size=(80, 90)).astype(np.float64)
        patch = image[20:40, 30:60].copy()
        scores = _ncc(image + 40.0, patch)
        y, x = divmod(int(np.argmax(scores)), scores.shape[1])
        self.assertEqual((y, x), (20, 30))
        self.assertGreater(float(scores[y, x]), 0.999)

    def test_missing_patch_scores_lower(self):
        rng = np.random.default_rng(3)
        image = rng.integers(0, 255, size=(64, 64)).astype(np.float64)
        patch = np.tile(np.array([[0.0, 255.0], [255.0, 0.0]]), (10, 10))
        best = float(_ncc(image, patch).max())
        self.assertLess(best, 0.9)


if __name__ == '__main__':
    unittest.main()
