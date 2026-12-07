"""Executor unificado da suíte de testes unitários, de integração e workloads do grupo."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _load_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _run_cli_subprocess(data_dir: Path, input_path: Path, output_path: Path) -> None:
    cmd = [
        sys.executable,
        str(PROJECT_ROOT / "src" / "cli.py"),
        "--data-dir",
        str(data_dir),
        "--input",
        str(input_path),
        "--output",
        str(output_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"CLI retornou código {proc.returncode}:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
        )


def run_group_workloads() -> None:
    workloads_dir = Path(__file__).resolve().parent / "workloads"

    # 1. Workload de casos de borda (uint64=0, uint64_max, UTF-8, string vazia, DELETE idempotente)
    with tempfile.TemporaryDirectory() as tmp1:
        base1 = Path(tmp1)
        out_edge = base1 / "edge-out.jsonl"
        _run_cli_subprocess(
            data_dir=base1 / "db-edge",
            input_path=workloads_dir / "group-edge-cases.jsonl",
            output_path=out_edge,
        )
        expected_edge = _load_jsonl(workloads_dir / "group-edge-cases.expected.jsonl")
        actual_edge = _load_jsonl(out_edge)
        if expected_edge != actual_edge:
            raise AssertionError(f"Divergência em group-edge-cases:\n{actual_edge}")
        print(f"PASS [group-edge-cases]: {len(expected_edge)} respostas conferidas.")

    # 2. Workload de persistência em dois processos distintos compartilhando o mesmo --data-dir
    with tempfile.TemporaryDirectory() as tmp2:
        base2 = Path(tmp2)
        shared_db = base2 / "db-persist"
        out_p1 = base2 / "part1-out.jsonl"
        out_p2 = base2 / "part2-out.jsonl"

        _run_cli_subprocess(
            data_dir=shared_db,
            input_path=workloads_dir / "group-persistence-part1.jsonl",
            output_path=out_p1,
        )
        exp_p1 = _load_jsonl(workloads_dir / "group-persistence-part1.expected.jsonl")
        act_p1 = _load_jsonl(out_p1)
        if exp_p1 != act_p1:
            raise AssertionError(f"Divergência em group-persistence-part1:\n{act_p1}")
        print(f"PASS [group-persistence-part1]: {len(exp_p1)} respostas conferidas.")

        _run_cli_subprocess(
            data_dir=shared_db,
            input_path=workloads_dir / "group-persistence-part2.jsonl",
            output_path=out_p2,
        )
        exp_p2 = _load_jsonl(workloads_dir / "group-persistence-part2.expected.jsonl")
        act_p2 = _load_jsonl(out_p2)
        if exp_p2 != act_p2:
            raise AssertionError(f"Divergência em group-persistence-part2:\n{act_p2}")
        print(f"PASS [group-persistence-part2]: {len(exp_p2)} respostas conferidas.")


def main() -> int:
    print("=== 1/2 Executando suíte unittest ===")
    loader = unittest.TestLoader()
    suite = loader.discover(start_dir=str(Path(__file__).resolve().parent), pattern="test_*.py")
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    if not result.wasSuccessful():
        return 1

    print("\n=== 2/2 Executando workloads JSONL do grupo em subprocessos isolados ===")
    run_group_workloads()
    print("\nTODOS OS TESTES DO GRUPO TERMINARAM COM SUCESSO (PASS).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
