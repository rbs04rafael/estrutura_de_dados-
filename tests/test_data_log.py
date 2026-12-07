"""Testes unitários isolados para o módulo binário `src/data_log.py`."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.constants import DATA_LOG_HEADER_SIZE, MAX_UINT64
from src.data_log import DataLog
from src.errors import CorruptionError


class DataLogTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.log_path = Path(self._tmp.name) / "data.log"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_init_append_reopen_and_unicode_values(self) -> None:
        log = DataLog(self.log_path)
        off0, len0 = log.append_put(0, "")
        off1, len1 = log.append_put(42, "olá mundo 🚀\nlinha 2")
        off_max, len_max = log.append_put(MAX_UINT64, "x" * 150_000)  # > 64 KB (múltiplos chunks)
        off_del = log.append_delete(42)
        log.update_stats(active_records=2, dead_bytes=128)
        log.close()

        self.assertEqual(off0, DATA_LOG_HEADER_SIZE)
        self.assertGreater(off_del, off_max)

        reopened = DataLog(self.log_path)
        self.assertEqual(reopened.active_records, 2)
        self.assertEqual(reopened.dead_bytes, 128)
        self.assertEqual(reopened.read_put_value(off0, expected_key=0, expected_len=len0), "")
        self.assertEqual(
            reopened.read_put_value(off1, expected_key=42, expected_len=len1),
            "olá mundo 🚀\nlinha 2",
        )
        self.assertEqual(
            reopened.read_put_value(off_max, expected_key=MAX_UINT64, expected_len=len_max),
            "x" * 150_000,
        )
        puts, deletes = reopened.verify_sequential_scan()
        self.assertEqual((puts, deletes), (3, 1))
        reopened.verify_record_at(off_max, expected_key=MAX_UINT64, expected_len=len_max)
        reopened.close()

    def test_detects_payload_bit_flip_via_crc32(self) -> None:
        log = DataLog(self.log_path)
        off, length = log.append_put(10, "valor-integro")
        log.close()

        raw = bytearray(self.log_path.read_bytes())
        raw[-1] ^= 0x01  # Inverte 1 bit no último byte do valor
        self.log_path.write_bytes(bytes(raw))

        reopened = DataLog(self.log_path)
        with self.assertRaises(CorruptionError):
            reopened.read_put_value(off, expected_key=10, expected_len=length)
        with self.assertRaises(CorruptionError):
            reopened.verify_sequential_scan()
        reopened.close()

    def test_detects_header_corruption_and_truncation(self) -> None:
        log = DataLog(self.log_path)
        log.append_put(99, "abcdef")
        log.close()

        # Truncamento no meio do payload
        original = self.log_path.read_bytes()
        self.log_path.write_bytes(original[:-2])
        reopened = DataLog(self.log_path)
        with self.assertRaises(CorruptionError):
            reopened.verify_sequential_scan()
        reopened.close()

        # Corrupção na assinatura mágica do cabeçalho
        bad_header = bytearray(original)
        bad_header[0] ^= 0xFF
        self.log_path.write_bytes(bytes(bad_header))
        with self.assertRaises(CorruptionError):
            DataLog(self.log_path)


if __name__ == "__main__":
    unittest.main()
