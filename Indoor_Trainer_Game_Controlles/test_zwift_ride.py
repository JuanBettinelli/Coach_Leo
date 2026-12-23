import unittest

from zwift_play_to_keyboard import decode_ride_buttons, decode_ride_controls, parse_ride_button_map, parse_ride_status


def encode_varint(value):
    result = []
    while value >= 0x80:
        result.append((value & 0x7F) | 0x80); value >>= 7
    result.append(value)
    return bytes(result)


def analog_press(location, value):
    zigzag = (value << 1) if value >= 0 else ((-value << 1) - 1)
    body = bytes([0x08, location, 0x10]) + encode_varint(zigzag)
    return bytes([0x0A, len(body)]) + body


def ride_payload(button_map=0xFFFFFFFF, analog=None):
    payload = bytes([0x08]) + encode_varint(button_map)
    if analog:
        group = b"".join(analog_press(location, value) for location, value in analog.items())
        payload += bytes([0x12, len(group)]) + group
    return payload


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

    def test_signed_analog_values_are_decoded(self):
        payload = ride_payload(analog={0: -75, 1: 80, 2: -10, 3: 0})
        button_map, analog = parse_ride_status(payload)
        self.assertEqual(0xFFFFFFFF, button_map)
        self.assertEqual({0: -75, 1: 80, 2: -10, 3: 0}, analog)
        controls, _ = decode_ride_controls(payload)
        self.assertEqual({"AnalogLeftNegative", "AnalogRightPositive"}, controls)

    def test_analog_hysteresis(self):
        pressed, _ = decode_ride_controls(ride_payload(analog={0: 60}))
        retained, _ = decode_ride_controls(ride_payload(analog={0: 35}), pressed)
        released, _ = decode_ride_controls(ride_payload(analog={0: 20}), retained)
        self.assertEqual({"AnalogLeftPositive"}, pressed)
        self.assertEqual({"AnalogLeftPositive"}, retained)
        self.assertEqual(set(), released)


if __name__ == "__main__":
    unittest.main()
