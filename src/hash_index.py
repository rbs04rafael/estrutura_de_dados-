"""Índice Hash Paginado em Disco (`index.db`) com páginas fixas de 4 KB e CRC32."""

from __future__ import annotations

import os
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterator

from src.constants import (
    DEFAULT_NUM_BUCKETS,
    INDEX_MAGIC,
    INDEX_SUPER_META_STRUCT,
    INDEX_SUPER_PREFIX_STRUCT,
    INDEX_VERSION,
    PAGE_FLAG_FREE,
    PAGE_FLAG_OVERFLOW,
    PAGE_FLAG_PRIMARY,
    PAGE_HEADER_SIZE,
    PAGE_MAGIC,
    PAGE_META_STRUCT,
    PAGE_PREFIX_STRUCT,
    PAGE_SIZE,
    SLOT_STRUCT,
    SLOTS_PER_PAGE,
)
from src.errors import CorruptionError, StorageIOError
from src.hash_utils import bucket_page_id


@dataclass(slots=True)
class IndexPage:
    """Representação em memória de uma única página de 4096 bytes do `index.db`."""

    page_id: int
    flags: int
    next_page_id: int
    entries: list[tuple[int, int, int]]  # (key, record_offset, value_len)


class HashIndex:
    """Tabela hash persistente em páginas fixas de 4 KB com cadeias de overflow e free-list."""

    def __init__(self, path: Path, num_buckets: int = DEFAULT_NUM_BUCKETS) -> None:
        if num_buckets <= 0:
            raise ValueError("num_buckets deve ser maior que zero.")
        self.path = path
        self._initial_num_buckets = num_buckets
        self._fp: BinaryIO | None = None

        self.version: int = INDEX_VERSION
        self.page_size: int = PAGE_SIZE
        self.num_buckets: int = num_buckets
        self.total_pages: int = 1 + num_buckets
        self.free_page_head: int = 0
        self.active_keys: int = 0

        self._open_or_init()

    @property
    def fp(self) -> BinaryIO:
        if self._fp is None or self._fp.closed:
            raise StorageIOError("O arquivo index.db está fechado.")
        return self._fp

    def _open_or_init(self) -> None:
        try:
            if not self.path.exists() or self.path.stat().st_size == 0:
                self._fp = open(self.path, "w+b")
                self._initialize_new_file()
            else:
                self._fp = open(self.path, "r+b")
                self._read_and_validate_superblock()
        except OSError as exc:
            self.close()
            raise StorageIOError(f"Falha ao abrir index.db '{self.path}': {exc}") from exc
        except Exception:
            self.close()
            raise

    def _initialize_new_file(self) -> None:
        self.version = INDEX_VERSION
        self.page_size = PAGE_SIZE
        self.num_buckets = self._initial_num_buckets
        self.total_pages = 1 + self.num_buckets
        self.free_page_head = 0
        self.active_keys = 0

        self._write_superblock(flush=False)
        empty_primary_template = self._encode_page(
            IndexPage(page_id=1, flags=PAGE_FLAG_PRIMARY, next_page_id=0, entries=[])
        )
        try:
            self.fp.seek(PAGE_SIZE)
            for _ in range(self.num_buckets):
                self.fp.write(empty_primary_template)
            self.fp.flush()
        except OSError as exc:
            raise StorageIOError(f"Falha ao inicializar buckets em index.db: {exc}") from exc

    def _write_superblock(self, flush: bool = True) -> None:
        buf = bytearray(PAGE_SIZE)
        meta_end = INDEX_SUPER_PREFIX_STRUCT.size + INDEX_SUPER_META_STRUCT.size
        INDEX_SUPER_META_STRUCT.pack_into(
            buf,
            INDEX_SUPER_PREFIX_STRUCT.size,
            self.version,
            self.page_size,
            self.num_buckets,
            self.total_pages,
            self.free_page_head,
            self.active_keys,
        )
        # bytes [meta_end:PAGE_SIZE] permanecem zerados e protegidos pelo CRC32
        _ = meta_end
        crc = zlib.crc32(memoryview(buf)[INDEX_SUPER_PREFIX_STRUCT.size :]) & 0xFFFFFFFF
        INDEX_SUPER_PREFIX_STRUCT.pack_into(buf, 0, INDEX_MAGIC, crc)

        try:
            self.fp.seek(0)
            self.fp.write(buf)
            if flush:
                self.fp.flush()
        except OSError as exc:
            raise StorageIOError(f"Falha ao gravar superbloco do index.db: {exc}") from exc

    def _read_and_validate_superblock(self) -> None:
        try:
            self.fp.seek(0, os.SEEK_END)
            file_size = self.fp.tell()
            if file_size < PAGE_SIZE or (file_size % PAGE_SIZE) != 0:
                raise CorruptionError(
                    f"Tamanho inválido do index.db ({file_size} bytes): deve ser múltiplo de {PAGE_SIZE}."
                )
            self.fp.seek(0)
            raw = self.fp.read(PAGE_SIZE)
        except OSError as exc:
            raise StorageIOError(f"Falha ao ler superbloco do index.db: {exc}") from exc

        magic, stored_crc = INDEX_SUPER_PREFIX_STRUCT.unpack_from(raw, 0)
        if magic != INDEX_MAGIC:
            raise CorruptionError("Assinatura mágica inválida no superbloco do index.db.")

        computed_crc = zlib.crc32(memoryview(raw)[INDEX_SUPER_PREFIX_STRUCT.size :]) & 0xFFFFFFFF
        if computed_crc != stored_crc:
            raise CorruptionError(
                f"CRC32 inválido no superbloco do index.db (esperado {stored_crc:#010x}, calculado {computed_crc:#010x})."
            )

        (
            version,
            page_size,
            num_buckets,
            total_pages,
            free_page_head,
            active_keys,
        ) = INDEX_SUPER_META_STRUCT.unpack_from(raw, INDEX_SUPER_PREFIX_STRUCT.size)

        meta_end = INDEX_SUPER_PREFIX_STRUCT.size + INDEX_SUPER_META_STRUCT.size
        if any(b != 0 for b in raw[meta_end:]):
            raise CorruptionError("Área reservada do superbloco do index.db não está zerada.")

        if version != INDEX_VERSION or page_size != PAGE_SIZE:
            raise CorruptionError(
                f"Versão/page_size incompatível no index.db (version={version}, page_size={page_size})."
            )
        if num_buckets <= 0 or total_pages < (1 + num_buckets):
            raise CorruptionError("Metadados de páginas inconsistentes no superbloco do index.db.")
        if file_size != total_pages * PAGE_SIZE:
            raise CorruptionError(
                f" Contagem total_pages ({total_pages}) diverge do tamanho real em disco ({file_size // PAGE_SIZE} páginas)."
            )
        if free_page_head != 0 and (free_page_head <= num_buckets or free_page_head >= total_pages):
            raise CorruptionError(
                f"Ponteiro free_page_head inválido ({free_page_head}) no superbloco do index.db."
            )

        self.version = version
        self.page_size = page_size
        self.num_buckets = num_buckets
        self.total_pages = total_pages
        self.free_page_head = free_page_head
        self.active_keys = active_keys

    @staticmethod
    def _encode_page(page: IndexPage) -> bytes:
        if len(page.entries) > SLOTS_PER_PAGE:
            raise ValueError(f"Excesso de entradas na página {page.page_id}: {len(page.entries)}")

        buf = bytearray(PAGE_SIZE)
        PAGE_META_STRUCT.pack_into(
            buf,
            PAGE_PREFIX_STRUCT.size,
            len(page.entries),
            page.flags,
            page.next_page_id,
            0,
        )
        offset = PAGE_HEADER_SIZE
        for key, rec_offset, val_len in page.entries:
            SLOT_STRUCT.pack_into(buf, offset, key, rec_offset, val_len)
            offset += SLOT_STRUCT.size

        crc = zlib.crc32(memoryview(buf)[PAGE_PREFIX_STRUCT.size :]) & 0xFFFFFFFF
        PAGE_PREFIX_STRUCT.pack_into(buf, 0, PAGE_MAGIC, crc)
        return bytes(buf)

    def _read_page(self, page_id: int, strict_zero_tail: bool = False) -> IndexPage:
        if page_id < 1 or page_id >= self.total_pages:
            raise CorruptionError(
                f"Tentativa de leitura de page_id fora dos limites ({page_id}; total_pages={self.total_pages})."
            )
        try:
            self.fp.seek(page_id * PAGE_SIZE)
            raw = self.fp.read(PAGE_SIZE)
        except OSError as exc:
            raise StorageIOError(f"Falha ao ler página {page_id} do index.db: {exc}") from exc

        if len(raw) != PAGE_SIZE:
            raise CorruptionError(f"Página {page_id} truncada no index.db.")

        magic, stored_crc = PAGE_PREFIX_STRUCT.unpack_from(raw, 0)
        if magic != PAGE_MAGIC:
            raise CorruptionError(f"Assinatura mágica inválida na página {page_id} do index.db.")

        computed_crc = zlib.crc32(memoryview(raw)[PAGE_PREFIX_STRUCT.size :]) & 0xFFFFFFFF
        if computed_crc != stored_crc:
            raise CorruptionError(
                f"CRC32 inválido na página {page_id} do index.db (esperado {stored_crc:#010x}, calculado {computed_crc:#010x})."
            )

        entry_count, flags, next_page_id, reserved = PAGE_META_STRUCT.unpack_from(
            raw, PAGE_PREFIX_STRUCT.size
        )
        if reserved != 0:
            raise CorruptionError(f"Campo reservado não-zero na página {page_id} do index.db.")
        if flags not in (PAGE_FLAG_FREE, PAGE_FLAG_PRIMARY, PAGE_FLAG_OVERFLOW):
            raise CorruptionError(f"Flag de página desconhecida ({flags}) na página {page_id}.")
        if entry_count > SLOTS_PER_PAGE:
            raise CorruptionError(
                f"entry_count inválido ({entry_count} > {SLOTS_PER_PAGE}) na página {page_id}."
            )
        if flags == PAGE_FLAG_FREE and entry_count != 0:
            raise CorruptionError(
                f"Página livre {page_id} contém entry_count={entry_count} diferente de zero."
            )
        if next_page_id != 0 and (next_page_id <= self.num_buckets or next_page_id >= self.total_pages):
            raise CorruptionError(
                f"Ponteiro next_page_id inválido ({next_page_id}) na página {page_id}."
            )

        entries: list[tuple[int, int, int]] = []
        pos = PAGE_HEADER_SIZE
        for _ in range(entry_count):
            entries.append(SLOT_STRUCT.unpack_from(raw, pos))
            pos += SLOT_STRUCT.size

        if strict_zero_tail and any(b != 0 for b in raw[pos:]):
            raise CorruptionError(
                f"Bytes residuais não-zero encontrados na área livre da página {page_id}."
            )

        return IndexPage(page_id=page_id, flags=flags, next_page_id=next_page_id, entries=entries)

    def _write_page(self, page: IndexPage, flush: bool = False) -> None:
        raw = self._encode_page(page)
        try:
            self.fp.seek(page.page_id * PAGE_SIZE)
            self.fp.write(raw)
            if flush:
                self.fp.flush()
        except OSError as exc:
            raise StorageIOError(f"Falha ao gravar página {page.page_id} do index.db: {exc}") from exc

    def _alloc_overflow_page(self) -> int:
        """Aloca uma página de overflow reutilizando a free-list ou estendendo o arquivo."""
        if self.free_page_head != 0:
            reused_id = self.free_page_head
            free_page = self._read_page(reused_id)
            if free_page.flags != PAGE_FLAG_FREE:
                raise CorruptionError(
                    f"Página {reused_id} na free-list não está marcada como livre."
                )
            self.free_page_head = free_page.next_page_id
            return reused_id

        new_id = self.total_pages
        self.total_pages += 1
        return new_id

    def lookup(self, key: int) -> tuple[int, int] | None:
        """Busca `key` em tempo médio O(1) e retorna `(record_offset, value_len)` ou `None`."""
        pid = bucket_page_id(key, self.num_buckets)
        steps = 0
        while pid != 0:
            steps += 1
            if steps > self.total_pages:
                raise CorruptionError("Ciclo detectado na cadeia de páginas durante lookup.")
            page = self._read_page(pid)
            for slot_key, rec_offset, val_len in page.entries:
                if slot_key == key:
                    return rec_offset, val_len
            pid = page.next_page_id
        return None

    def upsert(self, key: int, record_offset: int, value_len: int) -> tuple[bool, int]:
        """Insere ou substitui `key`. Retorna `(replaced_existing, old_value_len)`."""
        pid = bucket_page_id(key, self.num_buckets)
        first_available_page: IndexPage | None = None
        tail_page: IndexPage | None = None
        steps = 0

        while pid != 0:
            steps += 1
            if steps > self.total_pages:
                raise CorruptionError("Ciclo detectado na cadeia de páginas durante upsert.")
            page = self._read_page(pid)
            for idx, (slot_key, _old_off, old_len) in enumerate(page.entries):
                if slot_key == key:
                    page.entries[idx] = (key, record_offset, value_len)
                    self._write_page(page, flush=True)
                    return True, old_len

            if first_available_page is None and len(page.entries) < SLOTS_PER_PAGE:
                first_available_page = page
            tail_page = page
            pid = page.next_page_id

        if first_available_page is not None:
            first_available_page.entries.append((key, record_offset, value_len))
            self._write_page(first_available_page, flush=False)
        else:
            assert tail_page is not None
            overflow_pid = self._alloc_overflow_page()
            overflow_page = IndexPage(
                page_id=overflow_pid,
                flags=PAGE_FLAG_OVERFLOW,
                next_page_id=0,
                entries=[(key, record_offset, value_len)],
            )
            tail_page.next_page_id = overflow_pid
            self._write_page(overflow_page, flush=False)
            self._write_page(tail_page, flush=False)

        self.active_keys += 1
        self._write_superblock(flush=True)
        return False, 0

    def remove(self, key: int) -> tuple[bool, int]:
        """Remove `key` do índice caso exista. Retorna `(removed, old_value_len)`."""
        pid = bucket_page_id(key, self.num_buckets)
        prev_page: IndexPage | None = None
        steps = 0

        while pid != 0:
            steps += 1
            if steps > self.total_pages:
                raise CorruptionError("Ciclo detectado na cadeia de páginas durante remove.")
            page = self._read_page(pid)
            for idx, (slot_key, _old_off, old_len) in enumerate(page.entries):
                if slot_key == key:
                    last_entry = page.entries.pop()
                    if idx < len(page.entries):
                        page.entries[idx] = last_entry

                    if len(page.entries) == 0 and page.flags == PAGE_FLAG_OVERFLOW:
                        assert prev_page is not None
                        prev_page.next_page_id = page.next_page_id
                        self._write_page(prev_page, flush=False)

                        page.flags = PAGE_FLAG_FREE
                        page.next_page_id = self.free_page_head
                        self.free_page_head = page.page_id
                        self._write_page(page, flush=False)
                    else:
                        self._write_page(page, flush=False)

                    self.active_keys -= 1
                    self._write_superblock(flush=True)
                    return True, old_len

            prev_page = page
            pid = page.next_page_id

        return False, 0

    def iter_all_entries(self) -> Iterator[tuple[int, int, int]]:
        """Itera sobre todas as entradas `(key, record_offset, value_len)` lendo 1 página (4 KB) por vez."""
        for primary_pid in range(1, self.num_buckets + 1):
            pid = primary_pid
            steps = 0
            while pid != 0:
                steps += 1
                if steps > self.total_pages:
                    raise CorruptionError("Ciclo detectado durante iteração do índice.")
                page = self._read_page(pid)
                for entry in page.entries:
                    yield entry
                pid = page.next_page_id

    def verify_structure(self) -> int:
        """Verifica toda a estrutura física e lógica do `index.db` e retorna total de chaves ativas."""
        self._read_and_validate_superblock()
        visited = bytearray(self.total_pages)
        visited[0] = 1
        counted_keys = 0

        for primary_pid in range(1, self.num_buckets + 1):
            pid = primary_pid
            is_head = True
            seen_keys_in_bucket: set[int] = set()

            while pid != 0:
                if visited[pid]:
                    raise CorruptionError(
                        f"Ciclo ou referência cruzada detectada na página {pid} do index.db."
                    )
                visited[pid] = 1
                page = self._read_page(pid, strict_zero_tail=True)

                expected_flag = PAGE_FLAG_PRIMARY if is_head else PAGE_FLAG_OVERFLOW
                if page.flags != expected_flag:
                    raise CorruptionError(
                        f"Flag incorreta na página {pid}: esperado {expected_flag}, encontrado {page.flags}."
                    )
                if not is_head and len(page.entries) == 0:
                    raise CorruptionError(
                        f"Página de overflow vazia {pid} permaneceu acoplada na cadeia."
                    )

                for key, rec_offset, _val_len in page.entries:
                    if bucket_page_id(key, self.num_buckets) != primary_pid:
                        raise CorruptionError(
                            f"Chave {key} armazenada no bucket incorreto ({primary_pid})."
                        )
                    if key in seen_keys_in_bucket:
                        raise CorruptionError(
                            f"Chave duplicada ({key}) detectada no bucket {primary_pid}."
                        )
                    if rec_offset == 0:
                        raise CorruptionError(f"Offset nulo para chave {key} no bucket {primary_pid}.")
                    seen_keys_in_bucket.add(key)
                    counted_keys += 1

                is_head = False
                pid = page.next_page_id

        # Verifica cadeia de páginas livres (free-list)
        free_pid = self.free_page_head
        while free_pid != 0:
            if visited[free_pid]:
                raise CorruptionError(
                    f"Ciclo ou página em uso ({free_pid}) referenciada pela free-list."
                )
            visited[free_pid] = 1
            free_page = self._read_page(free_pid, strict_zero_tail=True)
            if free_page.flags != PAGE_FLAG_FREE or len(free_page.entries) != 0:
                raise CorruptionError(f"Página inválida {free_pid} dentro da free-list.")
            free_pid = free_page.next_page_id

        # Garante que não existem páginas órfãs não alcançadas
        for pid in range(1, self.total_pages):
            if not visited[pid]:
                raise CorruptionError(f"Página órfã ({pid}) detectada no index.db.")

        if counted_keys != self.active_keys:
            raise CorruptionError(
                f"Contagem active_keys ({self.active_keys}) diverge das entradas reais ({counted_keys})."
            )

        return counted_keys

    def fsync(self) -> None:
        try:
            self.fp.flush()
            os.fsync(self.fp.fileno())
        except OSError as exc:
            raise StorageIOError(f"Falha ao sincronizar index.db em disco: {exc}") from exc

    def close(self) -> None:
        if self._fp is not None and not self._fp.closed:
            try:
                self._fp.flush()
                self._fp.close()
            except OSError as exc:
                raise StorageIOError(f"Falha ao fechar index.db: {exc}") from exc
            finally:
                self._fp = None
