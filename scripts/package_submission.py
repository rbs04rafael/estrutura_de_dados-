"""Empacota e audita o arquivo final `ED2_2026_2_grupo-XX.zip` conforme o guia de submissão."""

from __future__ import annotations

import argparse
import re
import sys
import time
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.generate_report import main as generate_report_main

ALLOWED_TOP_LEVEL = {"README.md", "run.sh", "src", "tests", "report.pdf"}
EXCLUDED_DIR_NAMES = {"__pycache__", ".pytest_cache", ".git", ".vscode", ".idea"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".pyd", ".tmp", ".compact", ".bak"}
TEXT_LF_SUFFIXES = {".sh", ".py", ".md", ".jsonl", ".txt"}


def _make_zip_info(arcname: str, is_executable: bool = False) -> zipfile.ZipInfo:
    now_tuple = time.localtime()[:6]
    zinfo = zipfile.ZipInfo(filename=arcname, date_time=now_tuple)
    zinfo.compress_type = zipfile.ZIP_DEFLATED
    zinfo.create_system = 3  # UNIX (preserva bit +x ao extrair com unzip no Linux)
    mode = 0o100755 if is_executable else 0o100644
    zinfo.external_attr = mode << 16
    return zinfo


def _read_normalized_bytes(path: Path) -> bytes:
    raw = path.read_bytes()
    if path.suffix.lower() in TEXT_LF_SUFFIXES:
        return raw.replace(b"\r\n", b"\n")
    return raw


def _collect_dir_files(folder: Path) -> list[Path]:
    collected: list[Path] = []
    for item in sorted(folder.rglob("*")):
        if any(part in EXCLUDED_DIR_NAMES for part in item.parts):
            continue
        if item.is_dir():
            continue
        if item.suffix.lower() in EXCLUDED_SUFFIXES:
            continue
        collected.append(item)
    return collected


def build_submission_zip(group_id: str) -> Path:
    if group_id != "XX" and re.fullmatch(r"[0-9]+", group_id) is None:
        raise ValueError("Informe um número de grupo composto apenas de dígitos.")

    # Atualiza automaticamente o número do grupo no README.md e regenera o report.pdf sincronizado
    readme_path = PROJECT_ROOT / "README.md"
    if readme_path.is_file():
        readme_text = readme_path.read_text(encoding="utf-8")
        updated_readme = re.sub(
            r"^(- \*\*Grupo:\*\* `)[^`]+(`).*$",
            rf"\g<1>{group_id}\g<2>",
            readme_text,
            count=1,
            flags=re.MULTILINE,
        )
        readme_path.write_text(updated_readme, encoding="utf-8", newline="\n")

    generate_report_main(["--grupo", group_id])

    required_files = [
        PROJECT_ROOT / "README.md",
        PROJECT_ROOT / "run.sh",
        PROJECT_ROOT / "report.pdf",
    ]
    required_dirs = [
        PROJECT_ROOT / "src",
        PROJECT_ROOT / "tests",
    ]
    for rf in required_files:
        if not rf.is_file():
            raise FileNotFoundError(f"Arquivo obrigatório ausente: {rf}")
    for rd in required_dirs:
        if not rd.is_dir():
            raise FileNotFoundError(f"Diretório obrigatório ausente: {rd}")

    zip_name = f"ED2_2026_2_grupo-{group_id}.zip"
    zip_path = PROJECT_ROOT / zip_name

    entries_to_write: list[tuple[str, Path, bool]] = [
        ("README.md", PROJECT_ROOT / "README.md", False),
        ("run.sh", PROJECT_ROOT / "run.sh", True),
        ("report.pdf", PROJECT_ROOT / "report.pdf", False),
    ]
    for folder in required_dirs:
        for file_path in _collect_dir_files(folder):
            rel_posix = file_path.relative_to(PROJECT_ROOT).as_posix()
            entries_to_write.append((rel_posix, file_path, file_path.suffix == ".sh"))

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname, src_path, is_exec in entries_to_write:
            payload = _read_normalized_bytes(src_path)
            if arcname == "run.sh" and b"\r" in payload:
                raise ValueError("run.sh contém retorno de carro CRLF!")
            zinfo = _make_zip_info(arcname, is_executable=is_exec)
            zf.writestr(zinfo, payload)

    _audit_zip(zip_path)
    return zip_path


def _audit_zip(zip_path: Path) -> None:
    with zipfile.ZipFile(zip_path, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise RuntimeError(f"Entrada corrompida no ZIP: {bad}")

        names = zf.namelist()
        top_roots = {name.split("/", 1)[0] for name in names}
        if top_roots != ALLOWED_TOP_LEVEL:
            raise AssertionError(
                f"Raiz do ZIP inválida: encontrado {sorted(top_roots)}, esperado {sorted(ALLOWED_TOP_LEVEL)}"
            )

        for name in names:
            if "__pycache__" in name or name.endswith((".pyc", ".tmp", ".compact")):
                raise AssertionError(f"Arquivo temporário indevido incluído no ZIP: {name}")

        run_info = zf.getinfo("run.sh")
        unix_mode = (run_info.external_attr >> 16) & 0o777
        if (unix_mode & 0o111) == 0:
            raise AssertionError(f"run.sh sem permissão de execução no ZIP (modo oct={oct(unix_mode)})")
        if b"\r" in zf.read("run.sh"):
            raise AssertionError("run.sh dentro do ZIP contém CRLF!")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Gera e audita o pacote ED2_2026_2_grupo-XX.zip para envio no Moodle."
    )
    parser.add_argument(
        "--grupo",
        default="XX",
        help="Número oficial do grupo (ex.: 01, 05, 12). Padrão: XX.",
    )
    args = parser.parse_args()

    try:
        zip_path = build_submission_zip(args.grupo.strip())
    except ValueError as exc:
        parser.error(str(exc))
    with zipfile.ZipFile(zip_path, "r") as zf:
        print(f"Pacote validado com sucesso: {zip_path.name} ({zip_path.stat().st_size} bytes)")
        print("Conteúdo empacotado:")
        for info in zf.infolist():
            mode = oct((info.external_attr >> 16) & 0o777)
            print(f"  [{mode}] {info.filename} ({info.file_size} B)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
