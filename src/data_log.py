"""Gerenciador do arquivo binário append-only `data.log` com checksums CRC32."""

from __future__ import annotations

import codecs
import os
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

from src.constants import (
    DATA_LOG_HEADER_BODY_STRUCT,
    DATA_LOG_HEADER_CRC_STRUCT,
    DATA_LOG_HEADER_SIZE,
    DATA_LOG_MAGIC,
    MAX_UINT32,
    RECORD_BODY_STRUCT,
    RECORD_CRC_STRUCT,
    RECORD_HEADER_SIZE,
    RECORD_TYPE_DELETE,
    RECORD_TYPE_PUT,
    STREAM_CHUNK_SIZE,
)
from src.errors import CorruptionError, StorageIOError, ValidationError


class DataLog:
    """Manipula registros chave-valor de tamanho variável em `data.log` com RAM O(1)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._fp: BinaryIO | None = None
        self.flags: int = 0
        self.active_records: int = 0
        self.dead_bytes: int = 0
        self._open_or_init()

    def _open_or_init(self) -> None:
        try:
            if not self.path.exists() or self.path.stat().st_size == 0:
                self._fp = open(self.path, "w+b")
                self.flags = 0
                self.active_records = 0
                self.dead_bytes = 0
                self._write_header()
            else:
                self._fp = open(self.path, "r+b")
                self._read_and_validate_header()
        except OSError as exc:
            self.close()
            raise StorageIOError(f"Falha ao abrir data.log '{self.path}': {exc}") from exc
        except Exception:
            self.close()
            raise

    @property
    def fp(self) -> BinaryIO:
        if self._fp is None or self._fp.closed:
            raise StorageIOError("O arquivo data.log está fechado.")
        return self._fp

    def _write_header(self) -> None:
        body = DATA_LOG_HEADER_BODY_STRUCT.pack(
            DATA_LOG_MAGIC,
            self.flags,
            self.active_records,
            self.dead_bytes,
        )
        crc = zlib.crc32(body) & 0xFFFFFFFF
        header = body + DATA_LOG_HEADER_CRC_STRUCT.pack(crc)
        try:
            self.fp.seek(0)
            self.fp.write(header)
            self.fp.flush()
        except OSError as exc:
            raise StorageIOError(f"Falha ao gravar cabeçalho do data.log: {exc}") from exc

    def _read_and_validate_header(self) -> None:
        try:
            self.fp.seek(0, os.SEEK_END)
            file_size = self.fp.tell()
            if file_size < DATA_LOG_HEADER_SIZE:
                raise CorruptionError(
                    f"data.log truncado: tamanho {file_size} menor que cabeçalho ({DATA_LOG_HEADER_SIZE} bytes)."
                )
            self.fp.seek(0)
            raw = self.fp.read(DATA_LOG_HEADER_SIZE)
        except OSError as exc:
            raise StorageIOError(f"Falha ao ler cabeçalho do data.log: {exc}") from exc

        body = raw[: DATA_LOG_HEADER_BODY_STRUCT.size]
        (stored_crc,) = DATA_LOG_HEADER_CRC_STRUCT.unpack(raw[DATA_LOG_HEADER_BODY_STRUCT.size :])
        computed_crc = zlib.crc32(body) & 0xFFFFFFFF
        if stored_crc != computed_crc:
            raise CorruptionError(
                f"CRC32 inválido no cabeçalho do data.log (esperado {stored_crc:#010x}, calculado {computed_crc:#010x})."
            )

        magic, flags, active_records, dead_bytes = DATA_LOG_HEADER_BODY_STRUCT.unpack(body)
        if magic != DATA_LOG_MAGIC:
            raise CorruptionError("Assinatura mágica inválida no cabeçalho do data.log.")

        self.flags = flags
        self.active_records = active_records
        self.dead_bytes = dead_bytes

    def update_stats(self, active_records: int, dead_bytes: int) -> None:
        """Atualiza contadores de registros ativos e bytes obsoletos no cabeçalho."""
        self.active_records = max(0, active_records)
        self.dead_bytes = max(0, dead_bytes)
        self._write_header()

    def file_size(self) -> int:
        try:
            self.fp.seek(0, os.SEEK_END)
            return self.fp.tell()
        except OSError as exc:
            raise StorageIOError(f"Falha ao consultar tamanho do data.log: {exc}") from exc

    @staticmethod
    def record_disk_size(value_len: int) -> int:
        """Retorna o espaço total em bytes ocupado por um registro no data.log."""
        return RECORD_HEADER_SIZE + value_len

    def append_put(self, key: int, value: str) -> tuple[int, int]:
        """Anexa um registro PUT ao fim do arquivo e retorna `(record_offset, value_len)`."""
        if not isinstance(value, str):
            raise ValidationError("O campo 'value' deve ser uma string UTF-8.")
        try:
            value_bytes = value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValidationError(f"Valor contém caracteres UTF-8 inválidos: {exc}") from exc

        value_len = len(value_bytes)
        if value_len > MAX_UINT32:
            raise ValidationError(f"Tamanho do valor ({value_len}) excede o limite de uint32.")

        return self.append_raw_put(key, value_bytes)

    def append_raw_put(self, key: int, value_bytes: bytes) -> tuple[int, int]:
        """Anexa um registro PUT já codificado em UTF-8 ao fim do arquivo."""
        value_len = len(value_bytes)
        body = RECORD_BODY_STRUCT.pack(RECORD_TYPE_PUT, b"\x00\x00\x00", key, value_len)
        crc = zlib.crc32(value_bytes, zlib.crc32(body)) & 0xFFFFFFFF
        prefix = RECORD_CRC_STRUCT.pack(crc)

        try:
            self.fp.seek(0, os.SEEK_END)
            offset = self.fp.tell()
            self.fp.write(prefix)
            self.fp.write(body)
            if value_bytes:
                self.fp.write(value_bytes)
            self.fp.flush()
        except OSError as exc:
            raise StorageIOError(f"Falha ao anexar PUT no data.log: {exc}") from exc

        return offset, value_len

    def append_delete(self, key: int) -> int:
        """Anexa um marcador de remoção (tombstone) no data.log e retorna `record_offset`."""
        body = RECORD_BODY_STRUCT.pack(RECORD_TYPE_DELETE, b"\x00\x00\x00", key, 0)
        crc = zlib.crc32(body) & 0xFFFFFFFF
        prefix = RECORD_CRC_STRUCT.pack(crc)

        try:
            self.fp.seek(0, os.SEEK_END)
            offset = self.fp.tell()
            self.fp.write(prefix)
            self.fp.write(body)
            self.fp.flush()
        except OSError as exc:
            raise StorageIOError(f"Falha ao anexar DELETE no data.log: {exc}") from exc

        return offset

    def read_put_value(
        self,
        offset: int,
        expected_key: int | None = None,
        expected_len: int | None = None,
    ) -> str:
        """Lê, confere CRC32 e decodifica o valor UTF-8 de um registro PUT em `offset`."""
        raw_bytes = self.read_raw_put_value(offset, expected_key=expected_key, expected_len=expected_len)
        try:
            return raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise CorruptionError(
                f"Payload UTF-8 inválido no registro em offset {offset}: {exc}"
            ) from exc

    def read_raw_put_value(
        self,
        offset: int,
        expected_key: int | None = None,
        expected_len: int | None = None,
    ) -> bytes:
        """Lê e valida o CRC32 dos bytes brutos de um registro PUT em `offset`."""
        if offset < DATA_LOG_HEADER_SIZE:
            raise CorruptionError(
                f"Offset de registro inválido ({offset} < {DATA_LOG_HEADER_SIZE})."
            )

        try:
            self.fp.seek(offset)
            raw_header = self.fp.read(RECORD_HEADER_SIZE)
        except OSError as exc:
            raise StorageIOError(f"Falha ao ler registro em offset {offset}: {exc}") from exc

        if len(raw_header) != RECORD_HEADER_SIZE:
            raise CorruptionError(f"Cabeçalho de registro truncado em offset {offset}.")

        (stored_crc,) = RECORD_CRC_STRUCT.unpack(raw_header[: RECORD_CRC_STRUCT.size])
        body = raw_header[RECORD_CRC_STRUCT.size :]
        record_type, reserved, key, value_len = RECORD_BODY_STRUCT.unpack(body)

        if reserved != b"\x00\x00\x00":
            raise CorruptionError(f"Bytes reservados corrompidos no registro em offset {offset}.")
        if record_type != RECORD_TYPE_PUT:
            raise CorruptionError(
                f"Tipo de registro inesperado ({record_type}) ao ler PUT em offset {offset}."
            )
        if expected_key is not None and key != expected_key:
            raise CorruptionError(
                f"Chave divergente em offset {offset}: índice esperava {expected_key}, encontrado {key}."
            )
        if expected_len is not None and value_len != expected_len:
            raise CorruptionError(
                f"Tamanho divergente em offset {offset}: índice esperava {expected_len}, encontrado {value_len}."
            )

        try:
            value_bytes = self.fp.read(value_len) if value_len > 0 else b""
        except OSError as exc:
            raise StorageIOError(f"Falha ao ler payload em offset {offset}: {exc}") from exc

        if len(value_bytes) != value_len:
            raise CorruptionError(
                f"Payload truncado em offset {offset}: esperado {value_len} bytes, lido {len(value_bytes)}."
            )

        computed_crc = zlib.crc32(value_bytes, zlib.crc32(body)) & 0xFFFFFFFF
        if computed_crc != stored_crc:
            raise CorruptionError(
                f"CRC32 inválido no registro em offset {offset} (esperado {stored_crc:#010x}, calculado {computed_crc:#010x})."
            )

        return value_bytes

    def verify_record_at(self, offset: int, expected_key: int, expected_len: int) -> None:
        """Verifica em streaming (RAM O(1)) que `offset` aponta para um PUT íntegro de `(expected_key, expected_len)`."""
        total_size = self.file_size()
        if offset < DATA_LOG_HEADER_SIZE or offset + RECORD_HEADER_SIZE > total_size:
            raise CorruptionError(
                f"Ponteiro de índice fora dos limites do data.log (offset={offset}, tamanho={total_size})."
            )

        try:
            self.fp.seek(offset)
            raw_header = self.fp.read(RECORD_HEADER_SIZE)
        except OSError as exc:
            raise StorageIOError(f"Falha de leitura em offset {offset}: {exc}") from exc

        (stored_crc,) = RECORD_CRC_STRUCT.unpack(raw_header[: RECORD_CRC_STRUCT.size])
        body = raw_header[RECORD_CRC_STRUCT.size :]
        record_type, reserved, key, value_len = RECORD_BODY_STRUCT.unpack(body)

        if reserved != b"\x00\x00\x00" or record_type != RECORD_TYPE_PUT:
            raise CorruptionError(f"Registro inválido referenciado pelo índice em offset {offset}.")
        if key != expected_key or value_len != expected_len:
            raise CorruptionError(
                f"Inconsistência índice/log em offset {offset}: esperado ({expected_key}, {expected_len}), achado ({key}, {value_len})."
            )
        if offset + RECORD_HEADER_SIZE + value_len > total_size:
            raise CorruptionError(f"Payload em offset {offset} ultrapassa o fim do data.log.")

        crc = zlib.crc32(body)
        decoder = codecs.getincrementaldecoder("utf-8")("strict")
        remaining = value_len
        while remaining > 0:
            to_read = min(STREAM_CHUNK_SIZE, remaining)
            chunk = self.fp.read(to_read)
            if len(chunk) != to_read:
                raise CorruptionError(f"Leitura incompleta em offset {offset}.")
            crc = zlib.crc32(chunk, crc)
            remaining -= len(chunk)
            try:
                decoder.decode(chunk, final=(remaining == 0))
            except UnicodeDecodeError as exc:
                raise CorruptionError(f"UTF-8 inválido detectado em offset {offset}: {exc}") from exc

        if (crc & 0xFFFFFFFF) != stored_crc:
            raise CorruptionError(f"CRC32 corrompido no registro em offset {offset}.")

    def verify_sequential_scan(
        self,
        on_record: Callable[[int, int, int, int], None] | None = None,
    ) -> tuple[int, int]:
        """Varre todo o `data.log` do início ao fim com RAM O(1), validando cabeçalho, registros, CRC32 e UTF-8.

        Retorna `(put_records_count, delete_records_count)`.
        """
        self._read_and_validate_header()
        total_size = self.file_size()
        offset = DATA_LOG_HEADER_SIZE
        put_count = 0
        delete_count = 0

        while offset < total_size:
            if offset + RECORD_HEADER_SIZE > total_size:
                raise CorruptionError(
                    f"Registro truncado no final do data.log em offset {offset} (restam {total_size - offset} bytes)."
                )
            self.fp.seek(offset)
            raw_header = self.fp.read(RECORD_HEADER_SIZE)
            (stored_crc,) = RECORD_CRC_STRUCT.unpack(raw_header[: RECORD_CRC_STRUCT.size])
            body = raw_header[RECORD_CRC_STRUCT.size :]
            record_type, reserved, key, value_len = RECORD_BODY_STRUCT.unpack(body)

            if reserved != b"\x00\x00\x00":
                raise CorruptionError(f"Campo reservado corrompido em offset {offset}.")
            if record_type not in (RECORD_TYPE_PUT, RECORD_TYPE_DELETE):
                raise CorruptionError(
                    f"Tipo de registro desconhecido ({record_type}) em offset {offset}."
                )
            if record_type == RECORD_TYPE_DELETE and value_len != 0:
                raise CorruptionError(
                    f"Registro DELETE inválido com value_len={value_len} em offset {offset}."
                )
            if offset + RECORD_HEADER_SIZE + value_len > total_size:
                raise CorruptionError(
                    f"Payload truncado em offset {offset}: precisa de {value_len} bytes, arquivo termina em {total_size}."
                )

            crc = zlib.crc32(body)
            decoder = codecs.getincrementaldecoder("utf-8")("strict")
            remaining = value_len
            while remaining > 0:
                to_read = min(STREAM_CHUNK_SIZE, remaining)
                chunk = self.fp.read(to_read)
                if len(chunk) != to_read:
                    raise CorruptionError(f"Falha ao ler payload em offset {offset}.")
                crc = zlib.crc32(chunk, crc)
                remaining -= len(chunk)
                try:
                    decoder.decode(chunk, final=(remaining == 0))
                except UnicodeDecodeError as exc:
                    raise CorruptionError(
                        f"Sequência UTF-8 corrompida em offset {offset}: {exc}"
                    ) from exc

            if (crc & 0xFFFFFFFF) != stored_crc:
                raise CorruptionError(
                    f"CRC32 inválido durante varredura do data.log em offset {offset}."
                )

            if on_record is not None:
                on_record(offset, record_type, key, value_len)

            if record_type == RECORD_TYPE_PUT:
                put_count += 1
            else:
                delete_count += 1

            offset += RECORD_HEADER_SIZE + value_len

        return put_count, delete_count

    def fsync(self) -> None:
        try:
            self.fp.flush()
            os.fsync(self.fp.fileno())
        except OSError as exc:
            raise StorageIOError(f"Falha ao sincronizar data.log em disco: {exc}") from exc

    def close(self) -> None:
        if self._fp is not None and not self._fp.closed:
            try:
                self._fp.flush()
                self._fp.close()
            except OSError as exc:
                raise StorageIOError(f"Falha ao fechar data.log: {exc}") from exc
            finally:
                self._fp = None
