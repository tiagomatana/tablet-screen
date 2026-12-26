import struct
import unittest

from tablet_screen import HELLO, TOUCH, new_connector, parse_hello, parse_touch, pick_encoder


class ProtocolTest(unittest.TestCase):
    def test_hello_scales_to_even_size(self):
        self.assertEqual(parse_hello(HELLO.pack(2000, 1200)), (1600, 960))
        self.assertEqual(parse_hello(HELLO.pack(2001, 1203)), (1600, 962))

    def test_hello_rejects_absurd_size(self):
        for size in [(0, 0), (100000, 100000), (-1, 800)]:
            with self.assertRaises(ValueError):
                parse_hello(HELLO.pack(*size))

    def test_touch_scales_and_clamps(self):
        self.assertEqual(parse_touch(TOUCH.pack(0, 1, 2.0, -1.0), 1000, 800), (0, 1, 999.0, 0.0))

    def test_touch_rejects_garbage(self):
        for event in [(3, 0, 0.0, 0.0), (0, 10, 0.0, 0.0), (0, 0, float("nan"), 0.0)]:
            with self.assertRaises(ValueError):
                parse_touch(TOUCH.pack(*event), 1000, 800)

    def test_new_connector_ignores_existing_virtual_monitors(self):
        self.assertEqual(new_connector({"eDP-1", "Meta-0"}, {"eDP-1", "Meta-0", "Meta-1"}), "Meta-1")
        self.assertIsNone(new_connector({"eDP-1"}, {"eDP-1"}))

    def test_pick_encoder_takes_first_that_works(self):
        self.assertEqual(pick_encoder(["a", "b", "c"], works=lambda e: e != "a"), "b")

    def test_pick_encoder_explains_when_none_works(self):
        with self.assertRaisesRegex(RuntimeError, "plugins-ugly"):
            pick_encoder(["a"], works=lambda e: False)


if __name__ == "__main__":
    unittest.main()
