import unittest

from tools.pronto_to_tasmota import encode_press


class TestSinglePress(unittest.TestCase):
    def test_prefers_intro_and_leaves_out_trailing_idle(self):
        pronto = "0000 006D 0002 0001 0010 0020 0008 0100 0040 0100"
        self.assertEqual(encode_press(pronto), "38,421,841,210")

    def test_supports_repeat_only_command(self):
        self.assertEqual(encode_press("0000 006D 0000 0001 0010 0100"), "38,421")

    def test_rejects_bad_frame_lengths(self):
        with self.assertRaisesRegex(ValueError, "frame lengths"):
            encode_press("0000 006D 0002 0000 0010 0100")

    def test_rejects_out_of_range_timings(self):
        with self.assertRaisesRegex(ValueError, "raw range"):
            encode_press("0000 006D 0001 0000 FFFF 0100")
