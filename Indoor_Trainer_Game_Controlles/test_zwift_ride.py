import unittest

from zwift_play_to_keyboard import decode_ride_buttons, parse_ride_button_map


class ZwiftRideProtocolTests(unittest.TestCase):
    def test_documented_left_button_fixture(self):
        payload = bytes.fromhex(
            "08 fe ff ff ff 0f "
            "12 18 0a 04 08 00 10 00 0a 04 08 01 10 00 "
            "0a 04 08 02 10 00 0a 04 08 03 10 00"
        )
        self.assertEqual(0xFFFFFFFE, parse_ride_button_map(payload))
        self.assertEqual({"Left"}, decode_ride_buttons(payload))

    def test_all_released(self):
        payload = bytes.fromhex("08 ff ff ff ff 0f")
        self.assertEqual(set(), decode_ride_buttons(payload))

    def test_both_shift_up_buttons(self):
        # Inverse logic: clear masks 0x0200 and 0x2000.
        button_map = 0xFFFFFFFF & ~(0x0200 | 0x2000)
        encoded = []
        value = button_map
        while value >= 0x80:
            encoded.append((value & 0x7F) | 0x80)
            value >>= 7
        encoded.append(value)
        buttons = decode_ride_buttons(bytes([0x08, *encoded]))
        self.assertEqual({"ShiftUpLeft", "ShiftUpRight"}, buttons)


if __name__ == "__main__":
    unittest.main()
