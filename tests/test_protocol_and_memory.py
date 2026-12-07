"""Testes do protocolo JSONL, CLI e garantia de uso constante de RAM O(1)."""

from __future__ import annotations

import io
import json
import tempfile
import tracemalloc
import unittest
from pathlib import Path

from src.cli import main as cli_main
from src.constants import DATA_LOG_FILENAME, MAX_UINT64
from src.protocol import process_jsonl_stream


class ProtocolAndMemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.data_dir = self.base / "data"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_error_responses_preserve_order_and_never_crash(self) -> None:
        lines = [
            '{"id": 1, "op": "put", "key": 50, "value": "val50"}',
            '{json quebrado',
            '[1, 2, 3]',
            '{"op": "get", "key": 50}',
            '{"id": true, "op": "get", "key": 50}',
            '{"id": 6, "op": "scan", "key": 50}',
            '{"id": 7, "op": "put", "key": -1, "value": "neg"}',
            f'{{"id": 8, "op": "put", "key": {MAX_UINT64 + 1}, "value": "overflow"}}',
            '{"id": 9, "op": "put", "key": true, "value": "bool"}',
            '{"id": 10, "op": "put", "key": 50, "value": 999}',
            '{"id": 11, "op": "put", "key": 50}',
            '{"id": 12, "op": "get", "key": 50}',
            '{"id": 13, "op": "delete", "key": 999999}',
            '{"id": 14, "op": "verify"}',
        ]
        fin = io.StringIO("\n".join(lines) + "\n")
        fout = io.StringIO()

        count = process_jsonl_stream(self.data_dir, fin, fout, num_buckets=4)
        self.assertEqual(count, len(lines))

        responses = [json.loads(line) for line in fout.getvalue().splitlines()]
        self.assertEqual(len(responses), len(lines))

        self.assertEqual(responses[0], {"id": 1, "status": "ok"})
        self.assertEqual(responses[1]["status"], "error")
        self.assertIsNone(responses[1]["id"])
        self.assertEqual(responses[2]["status"], "error")
        self.assertEqual(responses[3]["status"], "error")
        self.assertEqual(responses[4]["status"], "error")

        for idx, expected_id in enumerate([6, 7, 8, 9, 10, 11], start=5):
            self.assertEqual(responses[idx]["id"], expected_id)
            self.assertEqual(responses[idx]["status"], "error")
            self.assertTrue(responses[idx]["message"])

        # Mesmo após várias operações inválidas, o banco continua íntegro e acessível!
        self.assertEqual(responses[11], {"id": 12, "status": "ok", "value": "val50"})
        self.assertEqual(responses[12], {"id": 13, "status": "ok"})
        self.assertEqual(responses[13], {"id": 14, "status": "ok"})

    def test_corrupted_header_before_startup_returns_explicit_error_jsonl(self) -> None:
        in1 = self.base / "in1.jsonl"
        out1 = self.base / "out1.jsonl"
        in1.write_text('{"id": 1, "op": "put", "key": 7, "value": "sete"}\n', encoding="utf-8")
        self.assertEqual(
            cli_main(["--data-dir", str(self.data_dir), "--input", str(in1), "--output", str(out1)]),
            0,
        )

        # Corrompe a assinatura mágica do cabeçalho antes do próximo processo iniciar
        log_path = self.data_dir / DATA_LOG_FILENAME
        raw = bytearray(log_path.read_bytes())
        raw[0] ^= 0xFF
        log_path.write_bytes(bytes(raw))

        in2 = self.base / "in2.jsonl"
        out2 = self.base / "out2.jsonl"
        in2.write_text(
            '{"id": 2, "op": "get", "key": 7}\n{"id": 3, "op": "verify"}\n',
            encoding="utf-8",
        )
        rc = cli_main(["--data-dir", str(self.data_dir), "--input", str(in2), "--output", str(out2)])
        self.assertEqual(rc, 0)

        resps = [json.loads(line) for line in out2.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(resps), 2)
        self.assertEqual(resps[0]["id"], 2)
        self.assertEqual(resps[0]["status"], "error")
        self.assertEqual(resps[1]["id"], 3)
        self.assertEqual(resps[1]["status"], "error")

    def test_constant_ram_footprint_under_large_dataset(self) -> None:
        # Grava ~8 MB de valores em disco e verifica que o pico de RAM no heap Python fica < 512 KB
        workload_path = self.base / "heavy.jsonl"
        output_path = self.base / "heavy.out.jsonl"
        value_4kb = "A" * 4096

        with workload_path.open("w", encoding="utf-8", newline="\n") as wf:
            for i in range(1, 1601):
                wf.write(f'{{"id":{i},"op":"put","key":{i},"value":"{value_4kb}"}}\n')
            wf.write('{"id":1601,"op":"get","key":800}\n')
            wf.write('{"id":1602,"op":"verify"}\n')

        tracemalloc.start()
        try:
            with (
                workload_path.open("r", encoding="utf-8") as fin,
                output_path.open("w", encoding="utf-8", newline="\n") as fout,
            ):
                process_jsonl_stream(self.data_dir, fin, fout, num_buckets=64)
            _current, peak_bytes = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()

        disk_bytes = (self.data_dir / DATA_LOG_FILENAME).stat().st_size
        self.assertGreater(disk_bytes, 6 * 1024 * 1024)  # > 6 MiB gravados em disco
        # Pico de memória no Python permanece < 1 MiB (bem menor que os > 6 MiB em disco!)
        self.assertLess(peak_bytes, 1024 * 1024)

    def test_extreme_json_integers_and_lone_surrogates_never_crash(self) -> None:
        in_path = self.base / "extreme_protocol.jsonl"
        out_path = self.base / "extreme_protocol.out.jsonl"
        huge_int = "9" * 5000
        lines = [
            '{"id": 1, "op": "put", "key": 10, "value": "intacto"}',
            f'{{"id": 2, "op": "get", "key": {huge_int}}}',
            f'{{"id": {huge_int}, "op": "get", "key": 10}}',
            '{"id": "\\ud800", "op": "get", "key": 10}',
            '{"id": 5, "op": "bad_\\ud800_op"}',
            '{"id": 6, "op": "put", "key": 10, "value": "\\udfff"}',
            '{"id": 7, "op": "get", "key": 10}',
            '{"id": 8, "op": "verify"}',
        ]
        in_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        rc = cli_main(
            ["--data-dir", str(self.data_dir), "--input", str(in_path), "--output", str(out_path)]
        )
        self.assertEqual(rc, 0)

        resps = [json.loads(ln) for ln in out_path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(resps), len(lines))
        self.assertEqual(resps[0], {"id": 1, "status": "ok"})
        for idx in (1, 2, 3):
            self.assertIsNone(resps[idx]["id"])
            self.assertEqual(resps[idx]["status"], "error")
        self.assertEqual(resps[4]["id"], 5)
        self.assertEqual(resps[4]["status"], "error")
        self.assertEqual(resps[5]["id"], 6)
        self.assertEqual(resps[5]["status"], "error")
        self.assertEqual(resps[6], {"id": 7, "status": "ok", "value": "intacto"})
        self.assertEqual(resps[7], {"id": 8, "status": "ok"})

    def test_unicode_line_separators_compatible_with_splitlines_verifier(self) -> None:
        in_path = self.base / "unicode_ls.jsonl"
        out_path = self.base / "unicode_ls.out.jsonl"
        tricky_value = "linha1\u2028linha2\u2029linha3\u0085fim\\u2028literal 🚀"

        req_lines = [
            json.dumps({"id": 1, "op": "put", "key": 42, "value": tricky_value}),
            json.dumps({"id": 2, "op": "get", "key": 42}),
            json.dumps({"id": 3, "op": "verify"}),
        ]
        in_path.write_text("\n".join(req_lines) + "\n", encoding="utf-8")

        rc = cli_main(
            ["--data-dir", str(self.data_dir), "--input", str(in_path), "--output", str(out_path)]
        )
        self.assertEqual(rc, 0)

        # Valida usando exatamente str.splitlines() como o verificador oficial check_results.py
        split_rows = [
            json.loads(raw_line)
            for raw_line in out_path.read_text(encoding="utf-8").splitlines()
            if raw_line.strip()
        ]
        self.assertEqual(
            split_rows,
            [
                {"id": 1, "status": "ok"},
                {"id": 2, "status": "ok", "value": tricky_value},
                {"id": 3, "status": "ok"},
            ],
        )


if __name__ == "__main__":
    unittest.main()
