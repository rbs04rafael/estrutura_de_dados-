"""Executa dois workloads experimentais e coleta métricas reais para o relatório PDF."""

from __future__ import annotations

import json
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.constants import DATA_LOG_FILENAME, HASH_INDEX_FILENAME
from src.protocol import process_jsonl_stream


def run_workload_1_mixed_persistence() -> dict:
    """Workload 1: 1.000 operações mistas divididas em 2 sessões com reinicialização."""
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        db_dir = base / "w1_db"
        in_a = base / "w1_session_a.jsonl"
        out_a = base / "w1_session_a.out.jsonl"
        in_b = base / "w1_session_b.jsonl"
        out_b = base / "w1_session_b.out.jsonl"

        ops_a: list[dict] = []
        op_id = 1
        # 400 inserções iniciais
        for k in range(1, 401):
            ops_a.append({"id": op_id, "op": "put", "key": k, "value": f"registro-inicial-{k:04d}"})
            op_id += 1
        # 150 sobrescritas com tamanho maior
        for k in range(1, 151):
            ops_a.append(
                {
                    "id": op_id,
                    "op": "put",
                    "key": k,
                    "value": f"registro-atualizado-v2-{k:04d}-" + ("x" * 64),
                }
            )
            op_id += 1
        # 99 remoções + 1 verify = 650 ops
        for k in range(302, 401):
            ops_a.append({"id": op_id, "op": "delete", "key": k})
            op_id += 1
        ops_a.append({"id": op_id, "op": "verify"})
        op_id += 1

        ops_b: list[dict] = []
        # 300 buscas (201 existentes + 99 removidas)
        for k in range(101, 401):
            ops_b.append({"id": op_id, "op": "get", "key": k})
            op_id += 1
        # 49 reinserções + 1 verify = 350 ops (Total = 1.000 ops)
        for k in range(302, 351):
            ops_b.append({"id": op_id, "op": "put", "key": k, "value": f"reinserido-{k:04d}"})
            op_id += 1
        ops_b.append({"id": op_id, "op": "verify"})

        in_a.write_text(
            "\n".join(json.dumps(o, ensure_ascii=False) for o in ops_a) + "\n",
            encoding="utf-8",
        )
        in_b.write_text(
            "\n".join(json.dumps(o, ensure_ascii=False) for o in ops_b) + "\n",
            encoding="utf-8",
        )

        tracemalloc.start()
        t0 = time.perf_counter()
        with in_a.open("r", encoding="utf-8") as fa, out_a.open("w", encoding="utf-8") as oa:
            count_a = process_jsonl_stream(db_dir, fa, oa)
        with in_b.open("r", encoding="utf-8") as fb, out_b.open("w", encoding="utf-8") as ob:
            count_b = process_jsonl_stream(db_dir, fb, ob)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        _, peak_ram = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        res_a = [json.loads(line) for line in out_a.read_text(encoding="utf-8").splitlines()]
        res_b = [json.loads(line) for line in out_b.read_text(encoding="utf-8").splitlines()]
        assert res_a[-1]["status"] == "ok" and res_b[-1]["status"] == "ok"
        errors = sum(1 for r in (res_a + res_b) if r["status"] == "error")
        assert errors == 0

        total_ops = count_a + count_b
        log_bytes = (db_dir / DATA_LOG_FILENAME).stat().st_size
        idx_bytes = (db_dir / HASH_INDEX_FILENAME).stat().st_size

        return {
            "name": "Workload 1 — Persistência e Mutação Mista (2 sessões)",
            "total_ops": total_ops,
            "elapsed_ms": round(elapsed_ms, 2),
            "throughput_ops_sec": round(total_ops / (elapsed_ms / 1000.0), 1),
            "data_log_kb": round(log_bytes / 1024.0, 2),
            "index_db_kb": round(idx_bytes / 1024.0, 2),
            "peak_ram_kb": round(peak_ram / 1024.0, 2),
            "verify_status": "PASS (ok)",
        }


def run_workload_2_variable_sizes_and_memory() -> dict:
    """Workload 2: mede memória e tempo para 4.000 operações com valores de 64 B a 8 KiB."""
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        db_dir = base / "w2_db"
        in_path = base / "w2.jsonl"
        out_path = base / "w2.out.jsonl"

        sizes = [64, 512, 2048, 8192]
        payloads = {sz: ("P" * sz) for sz in sizes}

        with in_path.open("w", encoding="utf-8", newline="\n") as wf:
            op_id = 1
            # 2.500 inserções com valores variáveis (~6.8 MB de payload bruto)
            for k in range(1, 2501):
                sz = sizes[k % len(sizes)]
                wf.write(
                    f'{{"id":{op_id},"op":"put","key":{k},"value":"{payloads[sz]}"}}\n'
                )
                op_id += 1
            # 500 sobrescritas + 499 remoções + 500 buscas + 1 verify = 4.000 operações
            for k in range(1, 501):
                wf.write(f'{{"id":{op_id},"op":"put","key":{k},"value":"{payloads[512]}"}}\n')
                op_id += 1
            for k in range(2002, 2501):
                wf.write(f'{{"id":{op_id},"op":"delete","key":{k}}}\n')
                op_id += 1
            for k in range(250, 750):
                wf.write(f'{{"id":{op_id},"op":"get","key":{k}}}\n')
                op_id += 1
            wf.write(f'{{"id":{op_id},"op":"verify"}}\n')

        tracemalloc.start()
        t0 = time.perf_counter()
        with in_path.open("r", encoding="utf-8") as fin, out_path.open("w", encoding="utf-8") as fout:
            total_ops = process_jsonl_stream(db_dir, fin, fout)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        _, peak_ram = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        last_line = out_path.read_text(encoding="utf-8").splitlines()[-1]
        assert json.loads(last_line) == {"id": 4000, "status": "ok"}

        log_bytes = (db_dir / DATA_LOG_FILENAME).stat().st_size
        idx_bytes = (db_dir / HASH_INDEX_FILENAME).stat().st_size

        return {
            "name": "Workload 2 — Volume Variável (64 B a 8 KB) e Limite de RAM",
            "total_ops": total_ops,
            "elapsed_ms": round(elapsed_ms, 2),
            "throughput_ops_sec": round(total_ops / (elapsed_ms / 1000.0), 1),
            "data_log_kb": round(log_bytes / 1024.0, 2),
            "index_db_kb": round(idx_bytes / 1024.0, 2),
            "peak_ram_kb": round(peak_ram / 1024.0, 2),
            "verify_status": "PASS (ok)",
        }


def main() -> int:
    r1 = run_workload_1_mixed_persistence()
    r2 = run_workload_2_variable_sizes_and_memory()
    results = {"workload_1": r1, "workload_2": r2}

    out_json = Path(__file__).resolve().parent / "benchmark_results.json"
    out_json.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(results, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
