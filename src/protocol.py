"""Processador em streaming do protocolo JSON Lines (JSONL) do Storage Engine."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, TextIO

from src.engine import StorageEngine
from src.errors import StorageEngineError
from src.hash_utils import validate_uint64_key

_SURROGATE = re.compile(r"[\ud800-\udfff]")
_MAX_JSON_INTEGER_DIGITS = 4300


def _is_valid_utf8(text: str) -> bool:
    return _SURROGATE.search(text) is None


def _extract_safe_id(payload: dict[str, Any]) -> int | str | None:
    raw_id = payload.get("id")
    if isinstance(raw_id, bool):
        return None
    if isinstance(raw_id, int):
        return raw_id
    if isinstance(raw_id, str) and _is_valid_utf8(raw_id):
        return raw_id
    return None


def serialize_response(response: dict[str, Any]) -> str:
    """Serializa um dicionário de resposta em uma única linha JSON compacta UTF-8."""
    raw = json.dumps(response, ensure_ascii=False, separators=(",", ":"))
    raw = (
        raw.replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
        .replace("\u0085", "\\u0085")
    )
    if not _is_valid_utf8(raw):
        raw = raw.encode("utf-8", errors="backslashreplace").decode("utf-8")
    return raw


def execute_operation(
    payload: dict[str, Any],
    engine: StorageEngine | None,
    init_error: StorageEngineError | None,
) -> dict[str, Any]:
    """Valida e executa uma única operação JSON decodificada contra o `StorageEngine`."""
    if "id" not in payload:
        return {"id": None, "status": "error", "message": "Campo obrigatório 'id' ausente."}

    req_id = _extract_safe_id(payload)
    if req_id is None:
        return {
            "id": None,
            "status": "error",
            "message": "O campo 'id' deve ser um inteiro ou string válido.",
        }

    raw_op = payload.get("op")
    if not isinstance(raw_op, str) or not raw_op.strip() or not _is_valid_utf8(raw_op):
        return {
            "id": req_id,
            "status": "error",
            "message": "Campo obrigatório 'op' ausente ou inválido.",
        }

    op = raw_op.strip().lower()
    if op not in ("put", "get", "delete", "verify"):
        return {
            "id": req_id,
            "status": "error",
            "message": f"Operação desconhecida: '{raw_op}'. Esperado put, get, delete ou verify.",
        }

    if init_error is not None or engine is None:
        msg = str(init_error) if init_error is not None else "Motor indisponível."
        return {"id": req_id, "status": "error", "message": msg}

    try:
        if op == "put":
            if "key" not in payload:
                return {"id": req_id, "status": "error", "message": "Campo 'key' ausente em PUT."}
            if "value" not in payload:
                return {"id": req_id, "status": "error", "message": "Campo 'value' ausente em PUT."}
            key = validate_uint64_key(payload["key"])
            value = payload["value"]
            if not isinstance(value, str):
                return {
                    "id": req_id,
                    "status": "error",
                    "message": "O campo 'value' em PUT deve ser uma string.",
                }
            engine.put(key, value)
            return {"id": req_id, "status": "ok"}

        if op == "get":
            if "key" not in payload:
                return {"id": req_id, "status": "error", "message": "Campo 'key' ausente em GET."}
            key = validate_uint64_key(payload["key"])
            found_value = engine.get(key)
            if found_value is None:
                return {"id": req_id, "status": "not_found"}
            return {"id": req_id, "status": "ok", "value": found_value}

        if op == "delete":
            if "key" not in payload:
                return {
                    "id": req_id,
                    "status": "error",
                    "message": "Campo 'key' ausente em DELETE.",
                }
            key = validate_uint64_key(payload["key"])
            engine.delete(key)
            return {"id": req_id, "status": "ok"}

        # op == "verify"
        engine.verify()
        return {"id": req_id, "status": "ok"}

    except StorageEngineError as exc:
        return {"id": req_id, "status": "error", "message": str(exc)}


def _process_line(
    raw_line: str,
    engine: StorageEngine | None,
    init_error: StorageEngineError | None,
) -> dict[str, Any]:
    error = None if _is_valid_utf8(raw_line) else "A linha contém bytes UTF-8 inválidos."

    def parse_constant(token: str) -> None:
        nonlocal error
        if error is None:
            error = f"Constante inválida em JSON: {token}."

    def parse_integer(token: str) -> int | None:
        nonlocal error
        if len(token.lstrip("-")) <= _MAX_JSON_INTEGER_DIGITS:
            try:
                return int(token)
            except ValueError:
                # O interpretador pode impor um limite menor de dígitos.
                pass
        if error is None:
            error = "Inteiro JSON excede o limite de dígitos suportado."
        return None

    try:
        parsed = json.loads(raw_line, parse_constant=parse_constant, parse_int=parse_integer)
    except (ValueError, RecursionError) as exc:
        detail = exc.msg if isinstance(exc, json.JSONDecodeError) else str(exc)
        return {"id": None, "status": "error", "message": error or f"JSON malformado: {detail}"}

    if error is not None:
        req_id = _extract_safe_id(parsed) if isinstance(parsed, dict) else None
        return {"id": req_id, "status": "error", "message": error}
    if not isinstance(parsed, dict):
        return {"id": None, "status": "error", "message": "Cada linha do workload deve ser um objeto JSON."}
    return execute_operation(parsed, engine, init_error)


def process_jsonl_stream(
    data_dir: str | Path,
    input_stream: TextIO,
    output_stream: TextIO,
    *,
    num_buckets: int | None = None,
) -> int:
    """Processa operações JSONL sem acumular o workload em memória.

    Retorna o total de operações processadas.
    """
    engine: StorageEngine | None = None
    init_error: StorageEngineError | None = None

    try:
        if num_buckets is not None:
            engine = StorageEngine(data_dir, num_buckets=num_buckets)
        else:
            engine = StorageEngine(data_dir)
    except StorageEngineError as exc:
        init_error = exc

    processed = 0
    try:
        for raw_line in input_stream:
            if not raw_line.strip(" \t\r\n"):
                continue

            processed += 1
            resp = _process_line(raw_line, engine, init_error)
            output_stream.write(serialize_response(resp) + "\n")

        output_stream.flush()
    finally:
        if engine is not None:
            engine.close()

    return processed
