"""Model-free checks for the SQL training reward."""
import sqlite3
import unittest

from app.model_forge.grpo_reward import group_advantages, score_group


class RewardContractTests(unittest.TestCase):
    def test_distinguishes_correct_wrong_and_invalid_queries(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        rewards, advantages = score_group(
            ["SELECT 7", "SELECT 8", "SELECT FROM"], [["7"]], db
        )
        self.assertEqual(rewards, [1.0, 0.2, 0.0])
        self.assertAlmostEqual(sum(advantages), 0.0)
        self.assertGreater(advantages[0], advantages[1])
        self.assertGreater(advantages[1], advantages[2])
        self.assertEqual(db.execute("SELECT 1").fetchone(), (1,))

    def test_uniform_scores_have_no_training_signal(self):
        for rewards in ([], [1.0], [0.2, 0.2, 0.2]):
            with self.subTest(rewards=rewards):
                self.assertEqual(group_advantages(rewards), [0.0] * len(rewards))

    def test_advantages_use_population_deviation(self):
        self.assertEqual(group_advantages([0.0, 1.0]), [-1.0, 1.0])
