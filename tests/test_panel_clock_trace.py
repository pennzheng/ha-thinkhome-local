import unittest

from tools.panel_clock_trace import decode


class TestPanelClockTrace(unittest.TestCase):
    def test_request_is_not_a_panel_reading(self):
        request = bytes.fromhex("90130013100800000000000000003d13")
        # Synthetic broadcast built from the gateway firmware's 0x0801AE58 layout.
        broadcast = bytes.fromhex("000600001008ea070c1306002727e208")
        buf = b"noise" + request + broadcast[:-1] + b"\x00" + broadcast
        for split in range(len(buf) + 1):
            self.assertEqual(list(decode([buf[:split], buf[split:]])), [
                "K8pro 90 time request, payload=0000000000000000",
                "P9S broadcast 2026-12-19 00:39:39 weekday=6",
            ])

    def test_ebrain_sunday_broadcast(self):
        raw = bytes.fromhex("00060000100807ea0c140000052a7cfa")
        self.assertEqual(list(decode([raw])), ["P9S broadcast 2026-12-20 00:05:42 weekday=0"])
