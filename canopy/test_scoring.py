import unittest
from canopy.scoring import vote, agreement, score_item

class ScoringTests(unittest.TestCase):
    def test_vote(self):
        self.assertEqual(vote(["A", "A", None]), "A")
        self.assertIsNone(vote(["A", "B", "C"]))
        self.assertIsNone(vote([None, None, "A"]))

    def test_agreement(self):
        self.assertEqual(agreement(["A", "A", None], "A")["valid_pairs"], 1)
        self.assertTrue(agreement(["B", "B", "B"], "A")["unanimous_wrong"])
        self.assertFalse(agreement(["A", "A", None], "A")["unanimous_correct"])

    def test_consensus_can_damage_accuracy(self):
        result = score_item(["A", "B", "C"], ["A", "B", "B"], ["C", "C", "C"], "B")
        self.assertTrue(result["vote_correct"]["independent"])
        self.assertFalse(result["vote_correct"]["collaborative"])
        self.assertEqual(result["peer_vs_independent"]["damage"], 1)
        self.assertTrue(result["agreement"]["collaborative"]["unanimous_wrong"])

    def test_rescue(self):
        result = score_item(["A", "A", "B"], ["A", "A", "B"], ["B", "B", "B"], "B")
        self.assertEqual(result["peer_vs_independent"]["net"], 1)
        self.assertEqual(result["model_transitions"]["collaborative"][0]["rescues"], 1)

if __name__ == "__main__":
    unittest.main()
