"""Test Tasmota payloads without contacting any hardware."""

import json
import unittest

from custom_components.infrared_remotes.tasmota import decode_result, encode_irsend

RAW = [9000, 4500, 560, 560, 560, 1690, 560]
SIGNED = [9000, -4500, 560, -560, 560, -1690, 560]


class TestTasmotaPayloads(unittest.TestCase):
    def test_decodes_both_firmware_payload_shapes(self):
        for message in (
            {"IrReceived": {"RawData": RAW, "RawDataInfo": [7, 7, 0]}},
            {"IrReceived": {"Repeat": 0}, "RawData": RAW, "RawDataInfo": [7, 7, 0]},
            {"IrReceived": {"RawData": "+9000-4500+560cC-1690C"}},
        ):
            with self.subTest(message=message):
                self.assertEqual(decode_result(json.dumps(message)), SIGNED)

    def test_ignores_stale_or_invalid_captures(self):
        for frame in (
            {"IrReceived": {"Repeat": 1, "RawData": RAW}},
            {"IrReceived": {"RawData": RAW, "RawDataInfo": [8, 7, 0]}},
            {"IrReceived": {"RawData": RAW, "RawDataInfo": [7, 7, 1]}},
            {"IrReceived": {"RawData": [9000, 2250, 560]}},
            {"IrReceived": {"RawData": "+9000-4500D"}},
            {"IrReceived": {"RawData": [True, *RAW[1:]]}},
            {"IRSend": "Done"},
            [],
        ):
            with self.subTest(frame=frame):
                self.assertIsNone(decode_result(json.dumps(frame)))

    def test_emitter_encodes_carrier_and_timings(self):
        self.assertEqual(encode_irsend(SIGNED, 38029), "38,9000,4500,560,560,560,1690,560")
        for timings, carrier in ((RAW, 38000), ([9000, -100000, 500], 38000), (SIGNED, 0)):
            with self.subTest(timings=timings, carrier=carrier), self.assertRaises(ValueError):
                encode_irsend(timings, carrier)
