"""Testes unitários isolados para o índice hash paginado `src/hash_index.py`."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.constants import MAX_UINT64, PAGE_SIZE, SLOTS_PER_PAGE
from src.errors import CorruptionError
from src.hash_index import HashIndex


class HashIndexTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.index_path = Path(self._tmp.name) / "index.db"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_crud_boundary_keys_and_persistence(self) -> None:
        idx = HashIndex(self.index_path, num_buckets=4)
        self.assertIsNone(idx.lookup(0))

        replaced, old_len = idx.upsert(0, 32, 0)
        self.assertEqual((replaced, old_len), (False, 0))
        replaced, old_len = idx.upsert(MAX_UINT64, 64, 12)
        self.assertEqual((replaced, old_len), (False, 0))

        # Sobrescrita da chave 0
        replaced, old_len = idx.upsert(0, 128, 99)
        self.assertEqual((replaced, old_len), (True, 0))
        self.assertEqual(idx.lookup(0), (128, 99))
        self.assertEqual(idx.lookup(MAX_UINT64), (64, 12))
        self.assertEqual(idx.verify_structure(), 2)
        idx.close()

        # Reabertura em nova instância
        reopened = HashIndex(self.index_path, num_buckets=4)
        self.assertEqual(reopened.active_keys, 2)
        self.assertEqual(reopened.lookup(0), (128, 99))
        self.assertEqual(reopened.lookup(MAX_UINT64), (64, 12))
        removed, old_len = reopened.remove(0)
        self.assertEqual((removed, old_len), (True, 99))
        self.assertIsNone(reopened.lookup(0))
        self.assertEqual(reopened.remove(0), (False, 0))
        self.assertEqual(reopened.verify_structure(), 1)
        reopened.close()

    def test_overflow_chain_allocation_and_freelist_reuse(self) -> None:
        # Usa apenas 1 bucket para forçar múltiplas páginas de overflow rapidamente
        idx = HashIndex(self.index_path, num_buckets=1)
        total_items = SLOTS_PER_PAGE * 2 + 15  # 421 chaves -> 1 primária + 2 páginas de overflow

        for k in range(total_items):
            idx.upsert(k, 32 + k * 30, k % 50)

        self.assertEqual(idx.active_keys, total_items)
        self.assertEqual(idx.total_pages, 4)  # superbloco + 1 primária + 2 overflow
        self.assertEqual(idx.verify_structure(), total_items)

        # Remove todas as chaves que caíram nas páginas de overflow para forçar reciclagem
        for k in range(SLOTS_PER_PAGE, total_items):
            removed, _ = idx.remove(k)
            self.assertTrue(removed)

        self.assertEqual(idx.active_keys, SLOTS_PER_PAGE)
        self.assertNotEqual(idx.free_page_head, 0)
        pages_before_reinsert = idx.total_pages
        self.assertEqual(idx.verify_structure(), SLOTS_PER_PAGE)

        # Reinsere chaves: deve reutilizar páginas da free-list sem aumentar total_pages!
        for k in range(10_000, 10_000 + SLOTS_PER_PAGE + 5):
            idx.upsert(k, 9000 + k, 10)

        self.assertEqual(idx.total_pages, pages_before_reinsert)
        self.assertEqual(idx.free_page_head, 0)
        self.assertEqual(idx.verify_structure(), SLOTS_PER_PAGE * 2 + 5)
        idx.close()

    def test_detects_page_crc_corruption(self) -> None:
        idx = HashIndex(self.index_path, num_buckets=2)
        idx.upsert(77, 100, 5)
        idx.close()

        raw = bytearray(self.index_path.read_bytes())
        # Corrompe 1 byte dentro da página 1 ou 2
        bucket_offset = PAGE_SIZE + 30
        raw[bucket_offset] ^= 0xFF
        self.index_path.write_bytes(bytes(raw))

        reopened = HashIndex(self.index_path, num_buckets=2)
        with self.assertRaises(CorruptionError):
            reopened.verify_structure()
        reopened.close()


if __name__ == "__main__":
    unittest.main()
