"""Exceções específicas do mecanismo de armazenamento persistente."""

from __future__ import annotations


class StorageEngineError(Exception):
    """Exceção base para todos os erros controlados do storage engine."""


class ValidationError(StorageEngineError):
    """Erro de validação de entrada ou violação do protocolo JSONL."""


class CorruptionError(StorageEngineError):
    """Corrupção estrutural ou falha de integridade (CRC32/ponteiros) nos arquivos."""


class StorageIOError(StorageEngineError):
    """Falha de entrada/saída ao manipular arquivos persistentes em disco."""
