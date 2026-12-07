"""Orquestrador principal do Persistent Storage Engine (`data.log` + `index.db`)."""

from __future__ import annotations

import os
from pathlib import Path
from types import TracebackType

from src.constants import (
    DATA_LOG_BACKUP_FILENAME,
    DATA_LOG_COMPACT_FILENAME,
    DATA_LOG_FILENAME,
    DATA_LOG_HEADER_SIZE,
    DEFAULT_COMPACTION_MIN_DEAD_BYTES,
    DEFAULT_NUM_BUCKETS,
    HASH_INDEX_COMPACT_FILENAME,
    HASH_INDEX_FILENAME,
    RECORD_TYPE_DELETE,
    RECORD_TYPE_PUT,
)
from src.data_log import DataLog
from src.errors import CorruptionError, StorageIOError, ValidationError
from src.hash_index import HashIndex
from src.hash_utils import validate_uint64_key


class StorageEngine:
    """Motor persistente chave-valor com índice hash paginado em disco e log append-only."""

    def __init__(
        self,
        data_dir: str | Path,
        num_buckets: int = DEFAULT_NUM_BUCKETS,
        compaction_min_dead_bytes: int = DEFAULT_COMPACTION_MIN_DEAD_BYTES,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.compaction_min_dead_bytes = compaction_min_dead_bytes

        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StorageIOError(
                f"Não foi possível criar/acessar o diretório de dados '{self.data_dir}': {exc}"
            ) from exc

        self.data_log_path = self.data_dir / DATA_LOG_FILENAME
        self.hash_index_path = self.data_dir / HASH_INDEX_FILENAME
        self._backup_log_path = self.data_dir / DATA_LOG_BACKUP_FILENAME
        self._check_no_compaction_backup()

        missing_files = []
        for path in (self.data_log_path, self.hash_index_path):
            try:
                size = path.stat().st_size
            except FileNotFoundError:
                if path.is_symlink():
                    raise CorruptionError(f"Arquivo persistente '{path.name}' aponta para um caminho ausente.")
                missing_files.append(path.name)
                continue
            except OSError as exc:
                raise StorageIOError(f"Falha ao consultar arquivo persistente '{path}': {exc}") from exc
            if size == 0:
                raise CorruptionError(f"Arquivo persistente '{path.name}' está vazio.")
        if len(missing_files) == 1:
            raise CorruptionError(
                f"Diretório de dados inconsistente: arquivo '{missing_files[0]}' ausente."
            )

        self.data_log: DataLog | None = None
        self.hash_index: HashIndex | None = None
        self._open_files(num_buckets)

    def _check_no_compaction_backup(self) -> None:
        try:
            self._backup_log_path.lstat()
        except FileNotFoundError:
            return
        except OSError as exc:
            raise StorageIOError(f"Falha ao consultar reserva da compactação: {exc}") from exc
        raise CorruptionError(
            f"Reserva de uma compactação anterior encontrada em '{self._backup_log_path}'. "
            "Verifique os arquivos de dados antes de continuar."
        )

    def _open_files(self, num_buckets: int) -> None:
        try:
            self.data_log = DataLog(self.data_log_path)
            self.hash_index = HashIndex(self.hash_index_path, num_buckets=num_buckets)
        except Exception:
            self.close()
            raise

    def __enter__(self) -> StorageEngine:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()

    def _require_open(self) -> tuple[DataLog, HashIndex]:
        if self.data_log is None or self.hash_index is None:
            raise StorageIOError("O StorageEngine encontra-se fechado.")
        return self.data_log, self.hash_index

    def put(self, key: int, value: str) -> None:
        """Insere ou substitui o valor associado a `key` de forma persistente."""
        clean_key = validate_uint64_key(key)
        if not isinstance(value, str):
            raise ValidationError("O campo 'value' em PUT deve ser uma string.")

        data_log, hash_index = self._require_open()
        record_offset, value_len = data_log.append_put(clean_key, value)
        replaced, old_value_len = hash_index.upsert(clean_key, record_offset, value_len)

        dead_delta = DataLog.record_disk_size(old_value_len) if replaced else 0
        data_log.update_stats(
            active_records=hash_index.active_keys,
            dead_bytes=data_log.dead_bytes + dead_delta,
        )
        self._maybe_compact()

    def get(self, key: int) -> str | None:
        """Retorna o valor associado a `key`, ou `None` quando a chave não existir."""
        clean_key = validate_uint64_key(key)
        data_log, hash_index = self._require_open()

        location = hash_index.lookup(clean_key)
        if location is None:
            return None

        record_offset, value_len = location
        return data_log.read_put_value(
            record_offset,
            expected_key=clean_key,
            expected_len=value_len,
        )

    def delete(self, key: int) -> bool:
        """Remove `key` e seu valor caso existam. Retorna `True` se existia, `False` caso contrário."""
        clean_key = validate_uint64_key(key)
        data_log, hash_index = self._require_open()

        removed, old_value_len = hash_index.remove(clean_key)
        if removed:
            data_log.append_delete(clean_key)
            dead_delta = DataLog.record_disk_size(old_value_len) + DataLog.record_disk_size(0)
            data_log.update_stats(
                active_records=hash_index.active_keys,
                dead_bytes=data_log.dead_bytes + dead_delta,
            )
            self._maybe_compact()

        return removed

    def verify(self) -> None:
        """Verifica integridade completa de `data.log`, `index.db` e referências cruzadas."""
        data_log, hash_index = self._require_open()

        active_in_index = hash_index.verify_structure()
        matched_active_records = 0

        def _check_log_record(offset: int, record_type: int, key: int, value_len: int) -> None:
            nonlocal matched_active_records
            loc = hash_index.lookup(key)
            if record_type == RECORD_TYPE_PUT:
                if loc is not None:
                    idx_offset, idx_len = loc
                    if idx_offset < offset:
                        raise CorruptionError(
                            f"Índice aponta chave {key} para registro PUT obsoleto "
                            f"(offset={idx_offset} < {offset})."
                        )
                    if idx_offset == offset:
                        if idx_len != value_len:
                            raise CorruptionError(
                                f"Divergência de tamanho para chave {key} em offset {offset}: "
                                f"índice={idx_len}, log={value_len}."
                            )
                        matched_active_records += 1
            elif record_type == RECORD_TYPE_DELETE:
                if loc is not None and loc[0] <= offset:
                    raise CorruptionError(
                        f"Índice aponta chave {key} para registro anterior a DELETE "
                        f"(offset={loc[0]} <= delete em {offset})."
                    )

        put_count, _delete_count = data_log.verify_sequential_scan(on_record=_check_log_record)

        if data_log.active_records != active_in_index:
            raise CorruptionError(
                f"Divergência de contagem ativa entre data.log ({data_log.active_records}) e index.db ({active_in_index})."
            )
        if active_in_index > put_count:
            raise CorruptionError(
                f"Índice possui mais chaves ativas ({active_in_index}) do que registros PUT no log ({put_count})."
            )
        if matched_active_records != active_in_index:
            raise CorruptionError(
                f"Nem todas as entradas do índice coincidem com fronteiras válidas de registros PUT no data.log "
                f"(encontradas={matched_active_records}, esperadas={active_in_index})."
            )

        live_bytes_in_index = 0
        for key, record_offset, value_len in hash_index.iter_all_entries():
            data_log.verify_record_at(
                record_offset,
                expected_key=key,
                expected_len=value_len,
            )
            live_bytes_in_index += DataLog.record_disk_size(value_len)

        expected_log_size = DATA_LOG_HEADER_SIZE + live_bytes_in_index + data_log.dead_bytes
        actual_log_size = data_log.file_size()
        if expected_log_size != actual_log_size:
            raise CorruptionError(
                f"Inconsistência de tamanho/dead_bytes no data.log: esperado {expected_log_size} bytes "
                f"(cabeçalho + ativos + dead_bytes), encontrado {actual_log_size} bytes."
            )

    def _maybe_compact(self) -> None:
        if self.compaction_min_dead_bytes <= 0:
            return
        data_log, _ = self._require_open()
        if data_log.dead_bytes < self.compaction_min_dead_bytes:
            return
        payload_bytes = max(0, data_log.file_size() - DATA_LOG_HEADER_SIZE)
        live_bytes = max(0, payload_bytes - data_log.dead_bytes)
        if data_log.dead_bytes > live_bytes:
            self.compact()

    def compact(self) -> None:
        """Compacta o log e o índice copiando um registro vivo por vez."""
        data_log, hash_index = self._require_open()
        num_buckets = hash_index.num_buckets
        self._check_no_compaction_backup()

        tmp_log_path = self.data_dir / DATA_LOG_COMPACT_FILENAME
        tmp_idx_path = self.data_dir / HASH_INDEX_COMPACT_FILENAME
        for stale in (tmp_log_path, tmp_idx_path):
            if stale.exists():
                try:
                    stale.unlink()
                except OSError as exc:
                    raise StorageIOError(f"Falha ao limpar temporário '{stale}': {exc}") from exc

        tmp_log: DataLog | None = None
        tmp_idx: HashIndex | None = None
        try:
            tmp_log = DataLog(tmp_log_path)
            tmp_idx = HashIndex(tmp_idx_path, num_buckets=num_buckets)

            for key, old_offset, expected_len in hash_index.iter_all_entries():
                raw_val = data_log.read_raw_put_value(
                    old_offset,
                    expected_key=key,
                    expected_len=expected_len,
                )
                new_offset, new_len = tmp_log.append_raw_put(key, raw_val)
                tmp_idx.upsert(key, new_offset, new_len)

            tmp_log.update_stats(active_records=tmp_idx.active_keys, dead_bytes=0)
            tmp_log.fsync()
            tmp_idx.fsync()
            tmp_log.close()
            tmp_idx.close()
            tmp_log = None
            tmp_idx = None
        except Exception:
            if tmp_log is not None:
                tmp_log.close()
            if tmp_idx is not None:
                tmp_idx.close()
            for stale in (tmp_log_path, tmp_idx_path):
                if stale.exists():
                    stale.unlink(missing_ok=True)
            raise

        self._install_compacted_files(tmp_log_path, tmp_idx_path, num_buckets)

    def _install_compacted_files(self, tmp_log: Path, tmp_index: Path, num_buckets: int) -> None:
        # O índice original permanece disponível até a última substituição.
        self.close()
        try:
            os.link(self.data_log_path, self._backup_log_path)
        except OSError as exc:
            self._open_files(num_buckets)
            raise StorageIOError(f"Falha ao preservar o log original antes da compactação: {exc}") from exc

        log_replaced = False
        try:
            os.replace(tmp_log, self.data_log_path)
            log_replaced = True
            os.replace(tmp_index, self.hash_index_path)
        except OSError as exc:
            try:
                if log_replaced:
                    os.replace(self._backup_log_path, self.data_log_path)
                else:
                    self._backup_log_path.unlink()
            except OSError as rollback_error:
                raise StorageIOError(
                    f"Falha na compactação ({exc}) e na restauração do log ({rollback_error}). "
                    f"A reserva original foi mantida em '{self._backup_log_path}'."
                ) from rollback_error
            self._open_files(num_buckets)
            raise StorageIOError(f"Falha na compactação. Arquivos originais preservados: {exc}") from exc

        self._open_files(num_buckets)
        try:
            self._backup_log_path.unlink()
        except OSError as exc:
            raise StorageIOError(f"Compactação concluída, mas a reserva não pôde ser removida: {exc}") from exc

    def close(self) -> None:
        """Fecha ambos os descritores de arquivo com segurança."""
        first_err: Exception | None = None
        if self.hash_index is not None:
            try:
                self.hash_index.close()
            except Exception as exc:  # pragma: no cover
                first_err = exc
            finally:
                self.hash_index = None

        if self.data_log is not None:
            try:
                self.data_log.close()
            except Exception as exc:  # pragma: no cover
                if first_err is None:
                    first_err = exc
            finally:
                self.data_log = None

        if first_err is not None:
            raise first_err
