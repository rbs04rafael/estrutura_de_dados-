"""Interface de linha de comando (CLI) do Persistent Storage Engine."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.constants import (
    DATA_LOG_BACKUP_FILENAME,
    DATA_LOG_COMPACT_FILENAME,
    DATA_LOG_FILENAME,
    HASH_INDEX_COMPACT_FILENAME,
    HASH_INDEX_FILENAME,
)
from src.protocol import process_jsonl_stream


def _same_path(first: Path, second: Path) -> bool:
    if first.resolve() == second.resolve():
        return True
    try:
        return first.samefile(second)
    except FileNotFoundError:
        return False


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run.sh",
        description="Persistent Storage Engine — Estrutura de Dados II",
    )
    parser.add_argument(
        "--data-dir",
        required=True,
        help="Caminho do diretório de armazenamento persistente.",
    )
    parser.add_argument(
        "--input",
        required=True,
        dest="input_path",
        help="Caminho do arquivo de entrada no formato JSONL.",
    )
    parser.add_argument(
        "--output",
        required=True,
        dest="output_path",
        help="Caminho do arquivo de saída no formato JSONL.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    data_dir = Path(args.data_dir)
    input_path = Path(args.input_path)
    output_path = Path(args.output_path)

    if not input_path.is_file():
        print(f"ERRO: Arquivo de entrada não encontrado: '{input_path}'", file=sys.stderr)
        return 2

    try:
        storage_names = (
            DATA_LOG_FILENAME,
            HASH_INDEX_FILENAME,
            DATA_LOG_COMPACT_FILENAME,
            HASH_INDEX_COMPACT_FILENAME,
            DATA_LOG_BACKUP_FILENAME,
        )
        protected_paths = (input_path, data_dir, *(data_dir / name for name in storage_names))
        for path in protected_paths:
            if _same_path(output_path, path):
                print(
                    f"ERRO: --output aponta para a entrada ou para um caminho reservado: '{path}'.",
                    file=sys.stderr,
                )
                return 2

        output_path.parent.mkdir(parents=True, exist_ok=True)

        with (
            input_path.open("r", encoding="utf-8-sig", errors="surrogateescape") as fin,
            output_path.open("w", encoding="utf-8", newline="\n") as fout,
        ):
            process_jsonl_stream(data_dir=data_dir, input_stream=fin, output_stream=fout)
    except OSError as exc:
        print(f"ERRO de E/S ao processar workload: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
