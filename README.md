# Persistent Storage Engine — Estrutura de Dados II (UFRRJ)

Implementação de um mecanismo de armazenamento persistente chave-valor (*Persistent Storage Engine*) em memória secundária para o desafio semestral da disciplina **Estrutura de Dados II**.

---

## 1. Identificação do Grupo

- **Grupo:** `XX` *(quando o número for divulgado, basta rodar `python scripts/package_submission.py --grupo NUMERO`)*
- **Integrantes:**
  - **Rafael Barbosa da Silva** — Matrícula: `20240014320`
  - **Kayke Santana Barros** — Matrícula: `20240013735`

---

## 2. Linguagem, Versão e Pré-requisitos

- **Linguagem:** Python `3.10+` (validado em **Python 3.12 no Ubuntu Linux** e **Python 3.14**).
- **Dependências externas:** **Nenhuma.** O motor utiliza exclusivamente módulos da biblioteca padrão do Python (`os`, `sys`, `io`, `json`, `struct`, `zlib`, `codecs`, `argparse`, `pathlib`), sem uso de `sqlite3`, `dbm`, `shelve` ou qualquer SGBD/engine de terceiros.
- **Compilação:** Não há etapa de compilação necessária.
- **Ambiente operacional de referência:** Linux com `bash` e `python3` disponíveis no `PATH` (ex.: `sudo apt install python3 bash` em distribuições Debian/Ubuntu).

Garanta permissão de execução no script principal caso necessário:

```bash
chmod +x run.sh
```

---

## 3. Como Executar o Engine e os Testes

### 3.1 Contrato Obrigatório de Execução

```bash
./run.sh --data-dir CAMINHO --input CAMINHO --output CAMINHO
```

- Cria automaticamente o diretório `--data-dir` (e seus arquivos binários `data.log` e `index.db`) quando ainda não existir.
- Processa as operações JSONL sequencialmente em *streaming* (uma linha por vez) e grava exatamente uma resposta JSON por operação em `--output`, preservando o `id`.

### 3.2 Validação nos Workloads Públicos Oficiais

Executando os dois testes públicos em processos separados sobre o mesmo diretório `./data-publica`:

```bash
./run.sh --data-dir ./data-publica --input workloads/public/persistence-setup.jsonl --output setup-results.jsonl
python3 scripts/check_results.py workloads/public/persistence-setup.expected.jsonl setup-results.jsonl

# Segundo processo reutilizando ./data-publica (verifica persistência após reinicialização)
./run.sh --data-dir ./data-publica --input workloads/public/persistence-restart.jsonl --output restart-results.jsonl
python3 scripts/check_results.py workloads/public/persistence-restart.expected.jsonl restart-results.jsonl
```

### 3.3 Suíte de Testes Criada pelo Grupo (`tests/`)

Para executar todos os testes unitários (`data.log`, `index.db`, persistência multi-sessão, detecção de corrupção por `VERIFY`, compactação e auditoria de limite de RAM) somados aos workloads JSONL autorais em `tests/workloads/`:

```bash
python3 tests/run_all_tests.py
```

Ou diretamente via `unittest` padrão:

```bash
python3 -m unittest discover -s tests -v
```

---

## 4. Arquitetura Adotada e Uso Constante de Memória RAM

O motor separa os metadados de indexação dos valores de tamanho variável em dois arquivos binários dentro de `--data-dir`, operando com **consumo de memória RAM estritamente $O(1)$** (independente da quantidade de chaves ou do tamanho total do dataset em disco):

1. **`src/protocol.py` & `src/cli.py` (Camada JSONL em Streaming):** Lê uma operação por vez do arquivo `--input`, valida tipos estritamente (`uint64` em `[0, 2^64 - 1]`, rejeitando booleanos, negativos, *overflow* e tipos inválidos) e emite erros explícitos `{"id": ..., "status": "error", "message": "..."}` sem encerramento abrupto.
2. **`src/hash_index.py` (`index.db` — Tabela Hash Paginada em Disco):** Divide o arquivo em páginas fixas de **`4096 bytes`**. Usa a função determinística de 64 bits **`SplitMix64`** (`src/hash_utils.py`) para mapear chaves `uint64` uniformemente entre `512` buckets primários sem depender do `hash()` aleatório do Python entre processos. Cada acesso lê ou grava apenas páginas individuais de 4 KB. Quando um bucket enche (`203` slots), páginas de *overflow* são encadeadas em disco; quando esvaziam após `DELETE`, são recicladas em uma *free-list* persistente no superbloco.
3. **`src/data_log.py` (`data.log` — Log Binário Append-Only):** Armazena valores UTF-8 de tamanho variável sequencialmente ao final do arquivo, retornando `(record_offset, value_len)` para o índice. Sobrescritas e remoções invalidam os bytes antigos e atualizam o contador `dead_bytes`; ao atingir o limiar de fragmentação, `StorageEngine.compact()` reescreve apenas os registros vivos em *streaming* e substitui os arquivos via `os.replace`.

---

## 5. Formato Binário dos Arquivos Persistentes

Todos os inteiros binários são codificados em **Little-Endian**:

### 5.1 Arquivo `data.log`
- **File Header (`32 bytes`, offset `0`, `<8sIQQI`):**
  - `magic` (`8B` = `ED2DLOG\x01`), `flags` (`uint32`), `active_records` (`uint64`), `dead_bytes` (`uint64`), `header_crc32` (`uint32` sobre os primeiros 28 bytes).
- **Registros de Dados (`20 bytes` + `value_len` bytes, offset `>= 32`, `<IB3sQI`):**
  - `record_crc32` (`uint32` cobrindo cabeçalho interno + payload), `record_type` (`uint8`: `1 = PUT`, `2 = DELETE`), `reserved` (`3B` zeros), `key` (`uint64`), `value_len` (`uint32`) e `value_bytes` (UTF-8).

### 5.2 Arquivo `index.db`
- **Página `0` — Superbloco (`4096 bytes`):**
  - `magic` (`8B` = `ED2HIDX\x01`), `header_crc32` (`uint32` cobrindo bytes `12..4095`), `version` (`uint32 = 1`), `page_size` (`uint32 = 4096`), `num_buckets` (`uint32 = 512`), `total_pages` (`uint64`), `free_page_head` (`uint64`), `active_keys` (`uint64`) e área reservada zerada.
- **Páginas `1..N` (Buckets Primários) e `> N` (Overflow / Free) (`4096 bytes` cada):**
  - **Cabeçalho (`24 bytes`, `<4sIHHQI`):** `page_magic` (`4B` = `ED2P`), `page_crc32` (`uint32` cobrindo bytes `8..4095`), `entry_count` (`uint16`, máx. `203`), `page_flags` (`0 = FREE`, `1 = PRIMARY`, `2 = OVERFLOW`), `next_page_id` (`uint64`), `reserved` (`uint32 = 0`).
  - **Slots (`203 x 20 bytes = 4060 bytes`, `<QQI`):** pares compactos `(key: uint64, record_offset: uint64, value_len: uint32)`, seguidos de `12 bytes` de alinhamento zerados.

### 5.3 Verificação de Integridade (`VERIFY`)
A operação `VERIFY` executa três checagens completas com memória $O(1)$:
1. Varredura sequencial do `data.log` em blocos de `64 KB` conferindo truncamento, `CRC32` e decodificação UTF-8 incremental;
2. Auditoria estrutural de todas as páginas de `index.db` (`page_crc32`, ausência de ciclos ou páginas órfãs, mapeamento correto do bucket e unicidade das chaves);
3. Validação cruzada garantindo que todo ponteiro ativo em `index.db` referencia um registro `PUT` íntegro em `data.log` com a mesma chave e comprimento.

---

## 6. Limitações Conhecidas

1. **Ausência de varredura ordenada por intervalo (`SCAN`):** O índice hash paginado otimiza buscas pontuais (`PUT`, `GET`, `DELETE`) em $O(1)$ médio, não mantendo ordem lexicográfica/numérica entre chaves (recurso explicitamente fora do escopo desta edição).
2. **Sem recuperação transacional após queda abrupta (*crash recovery*):** Caso o processo sofra interrupção abrupta de energia no meio de uma escrita entre `data.log` e `index.db`, não há *Write-Ahead Log* (WAL) de *replay* automático, embora o `VERIFY` detecte prontamente qualquer divergência ou truncamento resultante.
3. **Operação `DELETE` idempotente:** Remover uma chave inexistente retorna `{"status": "ok"}`, assegurando pós-condição de ausência da chave.
4. **Compactação *stop-the-world*:** Durante a reescrita de compactação (acionada apenas após `>= 16 MB` de bytes obsoletos superando os bytes vivos), as operações aguardam a substituição atômica dos arquivos.
