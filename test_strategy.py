import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from strategy import PAIRS, chunk_orders, compute_weights, gross_for, lock_decision, zscore_reversion


class TestStrategy(unittest.TestCase):
    def test_zrev_fades_stretch(self):
        flat = [1.0] * 12
        self.assertEqual(zscore_reversion(flat), 0.0)
        stretched = [1.0, 1.001, 0.999, 1.0, 1.001, 0.999, 1.0, 1.001, 0.999, 1.0, 1.02]
        self.assertLess(zscore_reversion(stretched), 0)

    def test_weights_top3_gross_capped(self):
        closes = {s: [1.0 + 0.001 * ((i * (j + 2)) % 7) for i in range(30)]
                  for j, s in enumerate(PAIRS)}
        w = compute_weights(closes)
        self.assertLessEqual(sum(1 for v in w.values() if v), 3)
        self.assertLessEqual(sum(abs(v) for v in w.values()), 2.0 + 1e-9)
        self.assertTrue(all(abs(v) <= 0.85 for v in w.values()))

    def test_chunks_under_venue_cap(self):
        chunks = chunk_orders(90000.0, 100000.0)
        self.assertTrue(all(abs(c) <= 18000.0 for c in chunks))
        self.assertAlmostEqual(sum(chunks), 90000.0)
        self.assertEqual(chunk_orders(10.0, 100000.0), [])

    def test_locks(self):
        self.assertEqual(lock_decision(0.011, 0.001, 0.001), "lock")
        self.assertEqual(lock_decision(0.0, -0.008, 0.0), "sit_out")
        self.assertEqual(lock_decision(0.004, 0.002, 0.006), "sit_out")
        self.assertEqual(lock_decision(0.002, 0.001, 0.001), "")
        self.assertEqual(gross_for(-0.02), 1.0)
        self.assertEqual(gross_for(0.0), 2.0)


if __name__ == "__main__":
    unittest.main()
