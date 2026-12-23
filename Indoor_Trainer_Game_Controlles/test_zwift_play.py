import unittest

from zwift_play_to_keyboard import decode_buttons, paddle_action, parse_play_keypad_status


class ZwiftPlayProtocolTests(unittest.TestCase):
    def test_on_off_and_shifter_fields_match_documented_protocol(self):
        on_off = parse_play_keypad_status(bytes.fromhex(
            "08 00 10 01 18 01 20 01 28 01 30 00 38 01 40 00 48 00"
        ))
        self.assertEqual(["Side"], decode_buttons(on_off)["buttons"])
        shifter = parse_play_keypad_status(bytes.fromhex(
            "08 00 10 01 18 01 20 01 28 01 30 01 38 00 40 00 48 00"
        ))
        self.assertEqual(["On/Off"], decode_buttons(shifter)["buttons"])

    def test_signed_paddle_axis_is_decoded(self):
        fields = parse_play_keypad_status(bytes.fromhex(
            "08 00 10 01 18 01 20 01 28 01 30 01 38 01 40 be 01 48 c8 01"
        ))
        decoded = decode_buttons(fields)
        self.assertEqual(95, decoded["analog_lr"])

    def test_left_face_buttons_use_direction_names(self):
        fields = parse_play_keypad_status(bytes.fromhex("08 01 10 00 18 00 20 00 28 00"))
        self.assertEqual(["Up", "Left", "Right", "Down"], decode_buttons(fields, side_override="left")["buttons"])

    def test_negative_steering_uses_zigzag_decoding(self):
        fields = parse_play_keypad_status(bytes.fromhex("08 01 40 6b 48 00"))
        decoded = decode_buttons(fields)
        self.assertEqual(-54, decoded["analog_lr"])

    def test_paddle_direction_is_mirrored_between_controllers(self):
        self.assertEqual("Steer_Left", paddle_action("left", -80))
        self.assertEqual("Brake_Left", paddle_action("left", 80))
        self.assertEqual("Steer_Right", paddle_action("right", 80))
        self.assertEqual("Brake_Right", paddle_action("right", -80))


if __name__ == "__main__":
    unittest.main()
