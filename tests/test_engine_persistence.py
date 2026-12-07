"""Testes de integração do StorageEngine: persistência, sobrescrita, VERIFY e compactação."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.constants import DATA_LOG_FILENAME, HASH_INDEX_FILENAME, MAX_UINT64, PAGE_SIZE
from src.engine import StorageEngine
from src.errors import CorruptionError, ValidationError


class EnginePersistenceAndVerifyTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name) / "db"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_full_lifecycle_across_multiple_restarts(self) -> None:
        # Sessão 1: inserção, sobrescrita maior/menor, delete e chaves extremas
        with StorageEngine(self.data_dir, num_buckets=8) as eng:
            eng.put(0, "zero")
            eng.put(10, "alfa")
            eng.put(20, "beta-longo-1234567890")
            eng.put(MAX_UINT64, "limite-maximo-uint64")
            self.assertEqual(eng.get(10), "alfa")

            eng.put(10, "alfa-v2-maior")
            eng.put(20, "curto")
            self.assertEqual(eng.get(10), "alfa-v2-maior")
            self.assertEqual(eng.get(20), "curto")

            self.assertTrue(eng.delete(20))
            self.assertFalse(eng.delete(20))  # Idempotente
            self.assertIsNone(eng.get(20))
            eng.verify()

        # Sessão 2: reinicialização em nova instância sobre o mesmo diretório
        with StorageEngine(self.data_dir, num_buckets=8) as eng2:
            self.assertEqual(eng2.get(0), "zero")
            self.assertEqual(eng2.get(10), "alfa-v2-maior")
            self.assertEqual(eng2.get(MAX_UINT64), "limite-maximo-uint64")
            self.assertIsNone(eng2.get(20))

            # Reinserção de chave anteriormente removida
            eng2.put(20, "beta-reinserido")
            self.assertEqual(eng2.get(20), "beta-reinserido")
            eng2.verify()

        # Sessão 3: confirmação pós-reinserção
        with StorageEngine(self.data_dir, num_buckets=8) as eng3:
            self.assertEqual(eng3.get(20), "beta-reinserido")
            eng3.verify()

    def test_automatic_and_manual_compaction_reclaims_space(self) -> None:
        # Configura limiar baixo (4 KB) para exercitar compactação automática determinística
        with StorageEngine(
            self.data_dir,
            num_buckets=4,
            compaction_min_dead_bytes=4096,
        ) as eng:
            payload = "V" * 600
            for version in range(30):
                eng.put(1, f"{payload}-{version}")
                eng.put(2, f"{payload}-{version}")

            eng.delete(2)
            eng.compact()

            log_size = (self.data_dir / DATA_LOG_FILENAME).stat().st_size
            # Após compactação, apenas 1 registro de ~603 bytes + cabeçalho (32B) + cabeçalho registro (20B)
            self.assertLess(log_size, 1024)
            self.assertEqual(eng.get(1), f"{payload}-29")
            self.assertIsNone(eng.get(2))
            eng.verify()

        # Garante que os arquivos compactados reabrem perfeitamente
        with StorageEngine(self.data_dir, num_buckets=4) as eng_reopened:
            self.assertEqual(eng_reopened.get(1), f"{payload}-29")
            self.assertIsNone(eng_reopened.get(2))
            eng_reopened.verify()

    def test_verify_detects_corrupted_log_index_and_missing_pair_file(self) -> None:
        with StorageEngine(self.data_dir, num_buckets=4) as eng:
            eng.put(100, "valor-importante")
            eng.put(200, "outro-valor")

        log_path = self.data_dir / DATA_LOG_FILENAME
        idx_path = self.data_dir / HASH_INDEX_FILENAME
        clean_log = log_path.read_bytes()
        clean_idx = idx_path.read_bytes()

        # Caso 1: Corrupção de 1 bit no payload do data.log
        corrupted_log = bytearray(clean_log)
        corrupted_log[-1] ^= 0x04
        log_path.write_bytes(bytes(corrupted_log))
        with StorageEngine(self.data_dir, num_buckets=4) as eng:
            with self.assertRaises(CorruptionError):
                eng.verify()
        log_path.write_bytes(clean_log)

        # Caso 2: Corrupção de 1 bit em uma página de bucket do index.db
        corrupted_idx = bytearray(clean_idx)
        corrupted_idx[PAGE_SIZE + 12] ^= 0x01
        idx_path.write_bytes(bytes(corrupted_idx))
        with StorageEngine(self.data_dir, num_buckets=4) as eng:
            with self.assertRaises(CorruptionError):
                eng.verify()
        idx_path.write_bytes(clean_idx)

        # Caso 3: Exclusão isolada de index.db deixando data.log órfão
        idx_path.unlink()
        with self.assertRaises(CorruptionError):
            StorageEngine(self.data_dir, num_buckets=4)

    def test_strict_key_and_value_validation(self) -> None:
        with StorageEngine(self.data_dir, num_buckets=4) as eng:
            for invalid_key in (-1, MAX_UINT64 + 1, True, False, "10", 3.14, None):
                with self.assertRaises(ValidationError):
                    eng.put(invalid_key, "x")  # type: ignore[arg-type]
                with self.assertRaises(ValidationError):
                    eng.get(invalid_key)  # type: ignore[arg-type]
                with self.assertRaises(ValidationError):
                    eng.delete(invalid_key)  # type: ignore[arg-type]

            with self.assertRaises(ValidationError):
                eng.put(10, 12345)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
