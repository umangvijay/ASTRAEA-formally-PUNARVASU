"""Model-free checks for the SQL training reward."""
import sqlite3
import unittest

from app.model_forge.grpo_reward import group_advantages, score_group, sql_reward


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


    def test_markdown_fence_and_row_normalization(self):
        sql = "```sql\nSELECT ' Pearl ' UNION ALL SELECT 'JADE'\n```"
        self.assertEqual(sql_reward(sql, [["jade"], ["pearl"]]), 1.0)

    def test_duplicate_rows_change_the_result(self):
        sql = "SELECT 7 UNION ALL SELECT 7"
        self.assertEqual(sql_reward(sql, [["7"]]), 0.2)
        self.assertEqual(sql_reward(sql, [["7"], ["7"]]), 1.0)

    def test_empty_result_differs_from_invalid_statement(self):
        rewards, advantages = score_group(["SELECT 1 WHERE 0", "SELECT FROM"], [])
        self.assertEqual(rewards, [1.0, 0.0])
        self.assertEqual(advantages, [1.0, -1.0])

    def test_empty_sql_cannot_earn_full_reward_for_empty_gold(self):
        for sql in ("", "  ", None, "-- no answer", "```SQL\n```"):
            with self.subTest(sql=sql):
                self.assertEqual(sql_reward(sql, []), 0.0)

    def test_uppercase_sql_fence_is_valid(self):
        self.assertEqual(sql_reward("```SQL\nSELECT 4\n```", [["4"]]), 1.0)

    def test_write_is_rejected_before_changing_shared_fixture(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE sample(value INTEGER)")
        self.assertEqual(sql_reward("INSERT INTO sample VALUES (9)", [], db), 0.0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM sample").fetchone(), (0,))
