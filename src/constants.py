"""Constantes de protocolo, limites de tipos e formatos binários em disco."""

from __future__ import annotations

import struct

# Limites de inteiros sem sinal
MIN_UINT64: int = 0
MAX_UINT64: int = (1 << 64) - 1
MAX_UINT32: int = (1 << 32) - 1

# Nomes padrão dos arquivos persistentes dentro de --data-dir
DATA_LOG_FILENAME: str = "data.log"
HASH_INDEX_FILENAME: str = "index.db"
DATA_LOG_COMPACT_FILENAME: str = "data.log.compact"
HASH_INDEX_COMPACT_FILENAME: str = "index.db.compact"
DATA_LOG_BACKUP_FILENAME: str = "data.log.compact.bak"

# ============================================================================
# Formato binário do data.log (Append-Only Data Log)
# ============================================================================
# File Header (32 bytes no offset 0):
#   magic (8s) | flags (I) | active_records (Q) | dead_bytes (Q) | header_crc32 (I)
DATA_LOG_MAGIC: bytes = b"ED2DLOG\x01"
DATA_LOG_HEADER_BODY_STRUCT = struct.Struct("<8sIQQ")  # 28 bytes
DATA_LOG_HEADER_CRC_STRUCT = struct.Struct("<I")       # 4 bytes
DATA_LOG_HEADER_SIZE: int = DATA_LOG_HEADER_BODY_STRUCT.size + DATA_LOG_HEADER_CRC_STRUCT.size  # 32 bytes

# Record Header (20 bytes em offset >= 32):
#   record_crc32 (I) | record_type (B) | reserved (3s) | key (Q) | value_len (I)
RECORD_CRC_STRUCT = struct.Struct("<I")          # 4 bytes
RECORD_BODY_STRUCT = struct.Struct("<B3sQI")     # 16 bytes
RECORD_HEADER_SIZE: int = RECORD_CRC_STRUCT.size + RECORD_BODY_STRUCT.size  # 20 bytes

RECORD_TYPE_PUT: int = 1
RECORD_TYPE_DELETE: int = 2

# ============================================================================
# Formato binário do index.db (Tabela Hash Paginada em Disco)
# ============================================================================
PAGE_SIZE: int = 4096
DEFAULT_NUM_BUCKETS: int = 512

# Superbloco na Página 0 (4096 bytes):
#   [0:8]   magic (8s)
#   [8:12]  header_crc32 (I) -> CRC32 calculado sobre page[12:4096]
#   [12:48] version (I) | page_size (I) | num_buckets (I) |
#           total_pages (Q) | free_page_head (Q) | active_keys (Q)
#   [48:4096] zeros de preenchimento
INDEX_MAGIC: bytes = b"ED2HIDX\x01"
INDEX_VERSION: int = 1
INDEX_SUPER_PREFIX_STRUCT = struct.Struct("<8sI")       # 12 bytes
INDEX_SUPER_META_STRUCT = struct.Struct("<IIIQQQ")      # 36 bytes

# Páginas de Bucket / Overflow / Free (page_id >= 1, 4096 bytes cada):
#   [0:4]   page_magic (4s)
#   [4:8]   page_crc32 (I) -> CRC32 calculado sobre page[8:4096]
#   [8:24]  entry_count (H) | page_flags (H) | next_page_id (Q) | reserved (I)
#   [24:4084] 203 slots de 20 bytes cada: key (Q) | record_offset (Q) | value_len (I)
#   [4084:4096] 12 bytes zeros de alinhamento
PAGE_MAGIC: bytes = b"ED2P"
PAGE_PREFIX_STRUCT = struct.Struct("<4sI")              # 8 bytes
PAGE_META_STRUCT = struct.Struct("<HHQI")               # 16 bytes
PAGE_HEADER_SIZE: int = PAGE_PREFIX_STRUCT.size + PAGE_META_STRUCT.size  # 24 bytes

SLOT_STRUCT = struct.Struct("<QQI")                     # 20 bytes
SLOTS_PER_PAGE: int = (PAGE_SIZE - PAGE_HEADER_SIZE) // SLOT_STRUCT.size  # 203 slots
PAGE_TRAILING_PAD: int = PAGE_SIZE - PAGE_HEADER_SIZE - (SLOTS_PER_PAGE * SLOT_STRUCT.size)  # 12 bytes

PAGE_FLAG_FREE: int = 0
PAGE_FLAG_PRIMARY: int = 1
PAGE_FLAG_OVERFLOW: int = 2

# ============================================================================
# Parâmetros operacionais de streaming e compactação
# ============================================================================
STREAM_CHUNK_SIZE: int = 64 * 1024  # 64 KB por leitura incremental
DEFAULT_COMPACTION_MIN_DEAD_BYTES: int = 16 * 1024 * 1024  # 16 MB
