"""Funções puras de hashing determinístico de 64 bits e validação de chaves."""

from __future__ import annotations

from src.constants import MAX_UINT64, MIN_UINT64
from src.errors import ValidationError


def validate_uint64_key(key: object) -> int:
    """Valida estritamente se `key` é um inteiro uint64 (rejeitando bool, float e str)."""
    if isinstance(key, bool) or not isinstance(key, int):
        raise ValidationError("O campo 'key' deve ser um inteiro sem sinal de 64 bits (uint64).")
    if key < MIN_UINT64 or key > MAX_UINT64:
        raise ValidationError(
            f"O campo 'key' ({key}) está fora do intervalo uint64 [0, {MAX_UINT64}]."
        )
    return key


def splitmix64(key: int) -> int:
    """Misturador de bits de 64 bits (SplitMix64), 100% determinístico entre processos e SOs."""
    x = key & 0xFFFFFFFFFFFFFFFF
    x = ((x ^ (x >> 30)) * 0xBF58476D1CE4E5B9) & 0xFFFFFFFFFFFFFFFF
    x = ((x ^ (x >> 27)) * 0x94D049BB133111EB) & 0xFFFFFFFFFFFFFFFF
    return (x ^ (x >> 31)) & 0xFFFFFFFFFFFFFFFF


def bucket_page_id(key: int, num_buckets: int) -> int:
    """Retorna o page_id (1 .. num_buckets) correspondente à chave `uint64`."""
    if num_buckets <= 0:
        raise ValueError("num_buckets deve ser positivo.")
    return (splitmix64(key) % num_buckets) + 1
