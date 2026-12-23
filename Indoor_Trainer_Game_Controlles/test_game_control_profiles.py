import unittest

from game_control_profiles import ControlProfileEvaluator, ControlRuleError, DEFAULT_CONFIG, parse_rules, validate_profiles


class GameControlProfileTests(unittest.TestCase):
    def test_mario_kart_cadence_mapping_matches_legacy_behavior(self):
        profile = DEFAULT_CONFIG["profiles"]["Mario Kart"]
        evaluator = ControlProfileEvaluator(profile)
        self.assertEqual("up", profile["controller_mappings"]["zwift_play_left"]["Up"])
        self.assertEqual("left", profile["controller_mappings"]["zwift_play_left"]["Steer_Left"])
        self.assertEqual("b", profile["controller_mappings"]["zwift_play_left"]["Brake_Left"])
        self.assertEqual("right", profile["controller_mappings"]["zwift_click"]["Plus"])
        self.assertEqual("left", profile["controller_mappings"]["zwift_ride"]["AnalogLeftNegative"])
        self.assertEqual({"b"}, evaluator.keys({"cadence": 29}))
        self.assertEqual(set(), evaluator.keys({"cadence": 30}))
        self.assertEqual(set(), evaluator.keys({"cadence": 65}))
        self.assertEqual({"a"}, evaluator.keys({"cadence": 66}))
        self.assertEqual({"a"}, evaluator.keys({"cadence": 100}))
        self.assertEqual({"a", "up"}, evaluator.keys({"cadence": 101}))

    def test_comparison_aliases_and_boolean_operators(self):
        evaluator = ControlProfileEvaluator({"power": "power => 200 and power <> 250: a", "cadence": "", "heart_rate": "heart_rate = 170: up"})
        self.assertEqual({"a", "up"}, evaluator.keys({"power": 220, "heart_rate": 170}))

    def test_arbitrary_code_and_unknown_keys_are_rejected(self):
        with self.assertRaises(ControlRuleError):
            parse_rules("cadence > 50: launch_program", "cadence")
        with self.assertRaises(ControlRuleError):
            parse_rules("__import__('os'): a", "cadence")

    def test_profile_validation_requires_existing_active_profile(self):
        with self.assertRaises(ControlRuleError):
            validate_profiles({"active_profile": "missing", "profiles": {"other": {}}})


if __name__ == "__main__":
    unittest.main()
