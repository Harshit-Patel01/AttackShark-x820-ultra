import threading
import unittest
from unittest.mock import Mock, patch

from butler.core import Keyboard, decode_macro, encode_macro
from butler.server import DeviceManager, Handler


class MacroProtocolTests(unittest.TestCase):
    def test_macro_encode_decode_round_trip(self):
        original = {
            "repeat": 3,
            "events": [
                {"kind": "key", "usage": 4, "pressed": True, "delayMs": 25},
                {"kind": "key", "usage": 4, "pressed": False, "delayMs": 250},
                {"kind": "mouseButton", "button": 0, "pressed": True, "delayMs": 30},
                {"kind": "mouseButton", "button": 0, "pressed": False, "delayMs": 30},
                {"kind": "mouseMove", "dx": -12, "dy": 18, "delayMs": 20},
            ],
        }
        blob = encode_macro(original)
        self.assertEqual(len(blob), 256)
        decoded = decode_macro(blob)
        self.assertEqual(decoded, original)

    def test_set_macro_writes_driver_packets_and_reads_back(self):
        kb = Keyboard.__new__(Keyboard)
        kb.lock = threading.RLock()
        sent = []
        kb._send = lambda payload, bit=7: sent.append(kb._encode(payload, bit))
        macro = {
            "repeat": 1,
            "events": [
                {"kind": "key", "usage": 4, "pressed": True, "delayMs": 25},
                {"kind": "key", "usage": 4, "pressed": False, "delayMs": 25},
            ],
        }
        blob = encode_macro(macro)
        kb.cmd = Mock(side_effect=[blob[i * 64:(i + 1) * 64] for i in range(4)])
        with patch("butler.core.sleep_ms"):
            readback = kb.set_macro(2, macro)
        self.assertEqual(readback, macro)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][:5], bytes([11, 2, 0, 56, 1]))
        self.assertEqual(sent[0][8:64], blob[:56])


class BulkKeymapTests(unittest.TestCase):
    def test_bulk_matrix_write_and_restore_preserves_fn(self):
        kb = Keyboard.__new__(Keyboard)
        kb.lock = threading.RLock()
        sent = []
        kb._send = lambda payload, bit=7: sent.append(kb._encode(payload, bit))
        raw = bytearray(512)
        raw[0:4] = bytes([0, 0, 41, 0])
        # Corrupt slot 65 (Fn) in input backup to verify server restores [10, 1, 0, 0]
        raw[65 * 4:65 * 4 + 4] = bytes([0, 0, 4, 0])

        expected = bytearray(raw)
        expected[65 * 4:65 * 4 + 4] = bytes([10, 1, 0, 0])
        kb.get_matrix = Mock(return_value=bytes(expected))

        manager = DeviceManager()
        manager.kb = kb
        with patch("butler.server.DEV", manager), patch("butler.core.sleep_ms"):
            res = Handler.__new__(Handler)._keys_restore({"profiles": {"0": {"0": raw.hex()}}})
        self.assertTrue(res["ok"])
        self.assertEqual(res["restoredLayers"], 1)
        self.assertEqual(len(sent), 10)
        self.assertEqual(sent[-1][:7], bytes([10, 0, 255, 9, 8, 1, 0]))
        reconstructed = b"".join(pkt[8:8 + pkt[4]] for pkt in sent)
        self.assertEqual(reconstructed, bytes(expected))


if __name__ == "__main__":
    unittest.main()
