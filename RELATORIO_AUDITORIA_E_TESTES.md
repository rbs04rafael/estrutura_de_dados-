# Relatório Detalhado de Auditoria Técnica, Conformidade e Testes — Persistent Storage Engine (ED2)

**Data da Auditoria:** 07/12/2026  
**Repositório Auditado:** `D:\UFRRJ\Estrutura_de_Dados_2`  
**Escopo:** Código-fonte (`src/`), contrato de execução (`run.sh`), suíte de testes (`tests/`), ferramentas de empacotamento/relatório (`scripts/`), pacote de submissão (`ED2_2026_2_grupo-XX.zip`) e toda a documentação (`descrição_tarefas.txt`, `guia-submissao-validacao.pdf`, `README.md`, `report.pdf`, `GUIA_ESTUDO_TRABALHO_ED2.md`).

---

## 1. Resumo Executivo e Veredito Geral

O motor de armazenamento desenvolvido pelo grupo apresenta **excelente qualidade arquitetural e de engenharia de sistemas** para os objetivos da disciplina **Estrutura de Dados II**:

- **Persistência e Memória Secundária Reais:** Nenhum dicionário global de dados/chaves é mantido em memória RAM e nenhum SGBD ou biblioteca proibida (`sqlite3`, `dbm`, `shelve`, RocksDB, LevelDB) foi utilizado.
- **Correção Funcional Sólida:** Em um teste de *fuzzing* diferencial com **15.000 operações aleatórias** (`PUT`, `GET`, `DELETE`, `VERIFY`), valores de `0 B` a `70 KB`, caracteres especiais (`\x00`, emojis UTF-8, quebras de linha), cadeias profundas de *overflow*, reciclagem via *free-list*, múltiplas compactações automáticas e **10 reinicializações completas**, o motor obteve **100% de exatidão** frente ao oráculo de referência.
- **Consumo Constante/Limitado de RAM Comprovado:** Em nosso teste de escala com **10.000 chaves** (~20 MiB em `data.log` + 2 MiB em `index.db`), o pico de memória alocada no Python permaneceu em **566,14 KB** (`< 0,56 MiB`). Em um único registro de **4,5 MB**, a auditoria `VERIFY` em *streaming* consumiu apenas **384,76 KB** de pico de RAM.
- **Pacote `.zip` e Compatibilidade Linux:** Todos os arquivos de código e scripts usam quebras de linha Unix (`LF`, zero `CRLF`), `run.sh` possui atributo executável Unix `0755` (`create_system=3`) dentro do `.zip`, e o contrato `./run.sh --data-dir ... --input ... --output ...` passou integralmente nos workloads públicos oficiais (`8/8 PASS` e `5/5 PASS`), inclusive a partir de outro diretório de trabalho e com espaços nos caminhos.

Apesar da solidez do núcleo binário (`data.log` e `index.db`), a auditoria profunda e os testes adversariais identificaram **12 achados** — incluindo **1 ação obrigatória antes do envio no Moodle**, **3 falhas de robustez no protocolo JSONL** capazes de derrubar o processo ou falhar no `check_results.py` sob entradas extremas, **1 divergência técnica importante entre o que a documentação afirma sobre o `VERIFY` e o que o código realmente detecta** (muito relevante para a apresentação oral), **2 detalhes de empacotamento/layout visual no `report.pdf`** e **5 observações menores de CLI/testes/documentação**.

### Matriz Resumida de Achados

| ID | Severidade | Componente | Resumo do Achado |
| :--- | :--- | :--- | :--- |
| **F-01** | **Bloqueador de Entrega** | Submissão (`.zip`, `README.md`, `report.pdf`) | Identificador do grupo ainda está com o placeholder `XX` (`ED2_2026_2_grupo-XX.zip`). |
| **F-02** | **Alta** | `src/protocol.py` (L139–148) | Crash não tratado (`ValueError`) quando uma linha JSON contém inteiro com `> 4.300` dígitos (`int_max_str_digits` do Python 3.11+). |
| **F-03** | **Alta** | `src/protocol.py` (L14–25, L160) e `src/cli.py` (L59–64) | Crash não tratado (`UnicodeEncodeError`) quando `id` ou `op` contêm *lone surrogates* UTF-16 (ex.: `\ud800`). |
| **F-04** | **Alta** | `src/protocol.py` (L25) vs. `scripts/check_results.py` (L12) | Valores com separadores de linha Unicode (`U+2028`, `U+2029`, `U+0085`) são gravados sem escape (`ensure_ascii=False`) e quebram o `splitlines()` do verificador oficial `check_results.py`. |
| **F-05** | **Média** | `src/engine.py` (L128–150) vs. `report.pdf` / `README.md` | Documentação afirma que `VERIFY` detecta qualquer inconsistência de queda de energia entre `data.log` e `index.db`, mas 3 cenários simulados passaram com `status: "ok"`. |
| **F-06** | **Média** | `src/cli.py` (L58–64) | Bytes brutos não-UTF-8 em `--input` geram *traceback* Python bruto (`UnicodeDecodeError` não é `OSError`), e arquivos com BOM UTF-8 (`EF BB BF`) falham na 1ª linha. |
| **F-07** | **Média** | `src/cli.py` (L57–60) | Passar o mesmo arquivo em `--input` e `--output` apaga silenciosamente todo o arquivo de entrada (`0 bytes`) e encerra com código `0`. |
| **F-08** | **Média** | `scripts/package_submission.py` (L59–65) e `README.md` (L9) | Rodar `package_submission.py --grupo NUMERO` substitui `XX`, mas deixa a nota interna `*(quando o número for divulgado, basta rodar ...)*` no `README.md` final. |
| **F-09** | **Média (Visual)** | `report.pdf` (Pág. 1, Tab. 2.1) e `scripts/generate_report.py` | Texto da última coluna da Tabela 2.1 (`"...ou DELETE)"`) ultrapassa visivelmente a borda direita da tabela na Página 1 do PDF. |
| **F-10** | **Baixa** | `tests/test_*.py` | Executar um arquivo de teste isolado diretamente (`python3 tests/test_data_log.py`) falha com `ModuleNotFoundError: No module named 'src'`. |
| **F-11** | **Baixa** | `src/hash_index.py` (L405, L412) e `src/engine.py` (L182–190) | Nuance teórica sobre $O(1)$ de RAM no `VERIFY` (`visited` usa $O(P)$ e `seen_keys_in_bucket` usa $O(N/512)$) e excesso de `flush`/escritas de superbloco durante `compact()`. |
| **F-12** | **Baixa / Preventiva** | Protocolo e Documentação | Conferir no Moodle se `DELETE` em chave inexistente exige `"ok"` ou `"not_found"`; pequeno ajuste de unidade (`KB`/`MiB` vs `MB`) no `GUIA_ESTUDO_TRABALHO_ED2.md`. |

---

## 2. Checklist de Conformidade com o Edital e Guia de Submissão

Confrontamos cada exigência de `descrição_tarefas.txt` e `guia-submissao-validacao.pdf` contra o repositório e o arquivo `.zip`:

| Requisito Oficial | Status | Evidência Verificada |
| :--- | :---: | :--- |
| Nome do arquivo `ED2_2026_2_grupo-XX.zip` (com número real) | **PENDENTE (`F-01`)** | Atualmente `ED2_2026_2_grupo-XX.zip`; precisa rodar com o número real do grupo antes do upload. |
| Raiz do `.zip` contém **apenas** `README.md`, `run.sh`, `src/`, `tests/`, `report.pdf` | **CONFORME** | Auditado via `zipfile`: apenas os 5 itens permitidos; sem `__pycache__`, `.pyc`, `.git`, `scripts/` ou datasets grandes. |
| Contrato `./run.sh --data-dir CAMINHO --input CAMINHO --output CAMINHO` | **CONFORME** | Testado via Bash; cria `--data-dir` automaticamente, respeita a ordem e preserva o `id`. |
| Quebras de linha Unix (`LF`) e permissão `+x` em `run.sh` | **CONFORME** | `run.sh` tem `0 bytes` `\r` (`CRLF=0`) e modo `0o755` (`create_system=3` UNIX) dentro do `.zip`. |
| Chaves `uint64` `[0, 2^64 - 1]` e valores de tamanho variável | **CONFORME** | Testado em `0`, `18446744073709551615`, negativos, booleanos, floats, strings vazias e valores de `4,5 MB`. |
| Operações `PUT` (inserção/sobrescrita/reinserção), `GET`, `DELETE`, `VERIFY` | **CONFORME** | Todas implementadas e validadas em múltiplos ciclos de encerramento e reinicialização. |
| Proibição de SQLite, RocksDB, LevelDB, Berkeley DB, `dbm`, `shelve` | **CONFORME** | Auditados todos os `import`s em `src/`: apenas `argparse`, `codecs`, `dataclasses`, `json`, `os`, `pathlib`, `struct`, `sys`, `types`, `typing`, `zlib`. |
| Suporte a datasets maiores que a RAM disponível | **CONFORME** | Paginação real de `4096 B` em `index.db` + leitura/escrita direta por offset em `data.log` (`< 600 KB` de RAM para `> 20 MiB` em disco). |
| Falhas geram resposta explícita `{"id": ..., "status": "error", "message": "..."}` | **PARCIAL (`F-02`, `F-03`)** | Funciona para quase todos os erros, mas sofre crash não tratado nos casos extremos `F-02` e `F-03`. |
| `README.md` com integrantes, linguagem/versão, dependências, comandos, arquitetura, formato e limitações | **CONFORME** | Todas as seções exigidas estão presentes e claras em `README.md`. |
| `report.pdf` entre 2 e 4 páginas com todos os tópicos obrigatórios + nota de IA | **CONFORME (com `F-09`)** | Possui exatas **3 páginas**, cobrindo arquitetura, formato binário, persistência, limitações, 2 workloads, contribuições e nota sobre IA. |

---

## 3. Detalhamento Técnico das Falhas e Possíveis Erros Encontrados

### F-01 [Bloqueador de Entrega] — Placeholder `Grupo XX` no pacote `.zip`, `README.md` e `report.pdf`
- **Onde:** `ED2_2026_2_grupo-XX.zip`, `README.md` (linha 9) e `report.pdf` (rodapé das páginas 1 a 3).
- **Descrição:** O Guia de Submissão exige: *"Cada grupo deve enviar um único arquivo .zip com o nome: `ED2_2026_2_grupo-XX.zip`. Substitua XX pelo número do grupo informado pela disciplina."*
- **Como resolver:** Antes de enviar no Moodle (prazo: **07/12/2026 às 23h59**), executar `python scripts/package_submission.py --grupo <NUMERO>` (após corrigir o regex apontado em **F-08**) e enviar apenas o `.zip` gerado com o número oficial.

---

### F-02 [Severidade Alta] — Crash abrupto (`ValueError`) ao receber inteiro JSON com mais de 4.300 dígitos
- **Onde:** `src/protocol.py`, linhas `139–148`.
- **Causa raiz:** Desde o Python 3.11 (incluindo Python 3.12 e 3.14, versões declaradas no `README.md`), `json.loads()` impõe um limite de segurança (`sys.get_int_max_str_digits() == 4300`) ao converter números inteiros muito longos e lança **`ValueError`** puro (e **não** `json.JSONDecodeError`, pois `JSONDecodeError` é subclasse de `ValueError`, não o inverso). Como `process_jsonl_stream` captura apenas `except json.JSONDecodeError:`, a exceção escapa, derruba o processo no meio do workload e deixa as linhas seguintes sem resposta.
- **Reprodução comprovada em teste:**
  ```json
  {"id": 1, "op": "get", "key": 999999... (5000 dígitos)}
  {"id": 2, "op": "verify"}
  ```
  **Resultado obtido:** `UNHANDLED CRASH: ValueError: Exceeds the limit (4300 digits) for integer string conversion` (a operação `id: 2` nunca é executada e o programa aborta com código de erro).
- **Correção sugerida em `src/protocol.py`:**
  ```python
  try:
      parsed = json.loads(raw_line)
  except (json.JSONDecodeError, ValueError) as exc:
      msg = exc.msg if isinstance(exc, json.JSONDecodeError) else str(exc)
      resp = {
          "id": None,
          "status": "error",
          "message": f"JSON malformado ou limite numérico excedido: {msg}",
      }
      output_stream.write(serialize_response(resp) + "\n")
      continue
  ```

---

### F-03 [Severidade Alta] — Crash abrupto (`UnicodeEncodeError`) com *lone surrogates* UTF-16 em `id` ou `op`
- **Onde:** `src/protocol.py` (linhas `14–25`, `58`, `160`) e `src/cli.py` (linhas `59–64`).
- **Causa raiz:** Em JSON, sequências como `"\ud800"` são decodificadas por `json.loads()` em uma `str` Python contendo um *surrogate* isolado (inválido em UTF-8 estrito). No campo `value` do `PUT`, `DataLog.append_put()` trata isso corretamente capturando `UnicodeEncodeError` e devolvendo `status: "error"`. Porém, se `"\ud800"` vier no campo `"id"` ou no campo `"op"`, `execute_operation()` coloca essa string diretamente no dicionário de resposta, `json.dumps(..., ensure_ascii=False)` mantém o caractere `\ud800` cru, e `output_stream.write(...)` (aberto com `encoding="utf-8"`) lança **`UnicodeEncodeError`** — que não é capturado em `cli.py` (pois `UnicodeEncodeError` herda de `ValueError`, não de `OSError`), abortando todo o motor.
- **Reprodução comprovada em teste:**
  - Entrada 1: `{"id": "\ud800", "op": "get", "key": 10}` -> **Crash:** `UnicodeEncodeError: 'utf-8' codec can't encode character '\ud800'`.
  - Entrada 2: `{"id": 1, "op": "bad_\ud800_op"}` -> **Crash:** `UnicodeEncodeError: 'utf-8' codec can't encode character '\ud800'`.
- **Correção sugerida em `src/protocol.py`:**
  1. Em `_extract_safe_id()`, rejeitar strings que não codifiquem em UTF-8 (`try: raw_id.encode("utf-8") except UnicodeEncodeError: return None`).
  2. Ao montar mensagens de erro com `raw_op`, usar `ascii(raw_op)` ou sanitizar `surrogatepass`/`backslashreplace`, e validar `serialize_response()` garantindo codificação UTF-8 segura.

---

### F-04 [Severidade Alta] — Quebra de linha no verificador oficial `check_results.py` quando `value` possui `U+2028`, `U+2029` ou `U+0085`
- **Onde:** `src/protocol.py` (linha `25`) em interação com `scripts/check_results.py` (linha `12`).
- **Causa raiz:** `serialize_response` usa `json.dumps(response, ensure_ascii=False, separators=(",", ":"))`. O `json.dumps` do Python escapa `\n` e `\r` (`\n`, `\r`), mas quando `ensure_ascii=False` está ativo, ele **não** escapa os caracteres Unicode `U+2028` (*Line Separator*), `U+2029` (*Paragraph Separator*) nem `U+0085` (*Next Line*), emitindo-os literalmente no arquivo `--output`. Em seguida, o script oficial do professor (`scripts/check_results.py`) lê a saída com `path.read_text(encoding="utf-8").splitlines()`. Diferente da iteração `for line in fp:`, o método `str.splitlines()` do Python **divide linhas em `U+2028`, `U+2029` e `U+0085`**, partindo o objeto JSON de resposta ao meio!
- **Reprodução comprovada em teste:**
  - `PUT(10, "a\u2028b\u2029c\u0085d")` seguido de `GET(10)` executou sem erros no engine, mas `python scripts/check_results.py` **reprovou a saída** (`rc=2`) com:
    `ERRO: ...:2: JSON inválido: Unterminated string starting at`.
- **Correção sugerida em `src/protocol.py`:**
  Escapar explicitamente esses três separadores após `json.dumps(..., ensure_ascii=False)`:
  ```python
  def serialize_response(response: dict[str, Any]) -> str:
      raw = json.dumps(response, ensure_ascii=False, separators=(",", ":"))
      return (
          raw.replace("\u2028", "\\u2028")
          .replace("\u2029", "\\u2029")
          .replace("\u0085", "\\u0085")
      )
  ```
  *(Mantém acentos e emojis em UTF-8 legível, continua sendo 100% JSON válido pelo RFC 8259 e passa sem falhas no `splitlines()` do `check_results.py`.)*

---

### F-05 [Severidade Média — Crítico para a Apresentação Oral] — `VERIFY` não detecta quedas abruptas entre `data.log` e `index.db` como prometido na documentação
- **Onde:** `src/engine.py` (linhas `128–150`) vs. `report.pdf` (Pág. 2, Seção 4.2), `README.md` (linha 109) e `GUIA_ESTUDO_TRABALHO_ED2.md` (linha 299).
- **Importante sobre o edital:** A especificação oficial (`descrição_tarefas.txt`, linha 44) deixa explícito que *crash recovery* **não** é requisito. Portanto, isso não viola o edital por si só, **mas contradiz uma afirmação explícita feita pelo grupo no relatório e no guia de apresentação**.
- **O que a documentação afirma:**
  > *"Caso ocorra queda de energia exatamente entre a escrita no `data.log` e a atualização do `index.db`, não há replay automático por Write-Ahead Log, mas o comando `VERIFY` identifica qualquer inconsistência gerada."* (`report.pdf`, Pág. 2)
- **O que realmente acontece no código (3 falhas comprovadas em teste):**
  1. **Janela A (queda logo após `data_log.append_put` na linha 85, antes de `hash_index.upsert` na linha 86):** Um registro `PUT` completo e com `CRC32` válido fica gravado no final do `data.log`, enquanto o cabeçalho do `data.log` (`active_records`) e o `index.db` (`active_keys`) continuam com o valor anterior (ex.: `2 == 2`). No `verify()`, `data_log.active_records == active_in_index` (`2 == 2`) passa, `active_in_index <= put_count` (`2 <= 3`) passa, e todos os ponteiros do índice apontam para registros válidos. **Resultado do `VERIFY`: `status: "ok"` (`detected=False`)!**
  2. **Janela B (queda durante sobrescrita logo após `hash_index.upsert` na linha 86, antes de `data_log.update_stats` na linha 89):** Como é sobrescrita (`replaced=True`), `active_keys` não mudou, mas `dead_bytes` ficou defasado no cabeçalho do `data.log`. **Resultado do `VERIFY`: `status: "ok"` (`detected=False`)!**
  3. **Janela C (ponteiro obsoleto para versão antiga da mesma chave):** Se `data.log` recebeu um novo `PUT(10, "novo")` no fim do arquivo antes da queda, mas `index.db` ainda aponta `key=10` para o offset antigo de `PUT(10, "antigo")`, o `verify_record_at` vê um registro `PUT` íntegro com `key == 10` e tamanho correspondente ao antigo. **Resultado do `VERIFY`: `status: "ok"` (`detected=False`)!**
- **Por que o `VERIFY` deixou passar?** Porque `StorageEngine.verify()` nunca confere a invariante exata de contabilidade de bytes do `data.log`:
  $$\text{DATA\_LOG\_HEADER\_SIZE (32)} + \sum_{(k, off, len) \in \text{index.db}} (20 + len) + \text{data\_log.dead\_bytes} == \text{data\_log.file\_size()}$$
  Qualquer escrita parcial entre `data.log`, `index.db` e `update_stats` quebra imediatamente essa igualdade!
- **Correção sugerida (simples e em memória $O(1)$) em `src/engine.py` (`verify()`):**
  Acumular `live_bytes_in_index += DataLog.record_disk_size(value_len)` durante o loop `for key, record_offset, value_len in hash_index.iter_all_entries():` (linhas 144–149) e ao final validar:
  ```python
  expected_file_size = DATA_LOG_HEADER_SIZE + live_bytes_in_index + data_log.dead_bytes
  actual_file_size = data_log.file_size()
  if expected_file_size != actual_file_size:
      raise CorruptionError(
          f"Inconsistência de bytes no data.log: esperado {expected_file_size} bytes "
          f"(ativos + dead_bytes), encontrado {actual_file_size} bytes."
      )
  ```
  Com apenas essas 6 linhas, as Janelas A, B e C passam a ser **100% detectadas em $O(1)$ de RAM**, tornando a afirmação do `report.pdf` e da apresentação oral completamente verdadeira!

---

### F-06 [Severidade Média] — Falta de tratamento para bytes não-UTF-8 brutos e BOM UTF-8 (`EF BB BF`) em `--input`
- **Onde:** `src/cli.py` (linhas `58–64`).
- **Descrição:**
  1. Se o arquivo `--input` contiver um byte corrompido não-UTF-8 (ex.: `0xFF`), `for raw_line in input_stream:` lança `UnicodeDecodeError`. Como `cli.py` captura apenas `except OSError as exc:` (e `UnicodeDecodeError` é subclasse de `ValueError`), o Python imprime um *traceback* não tratado no `stderr`.
  2. Se um arquivo `.jsonl` for salvo no Windows (Bloco de Notas ou `Out-File -Encoding utf8` do PowerShell 5.1) com **UTF-8 BOM (`EF BB BF`)**, `encoding="utf-8"` mantém o caractere `\ufeff` no início da linha 1 e `json.loads` falha na primeira operação com `{"id":null,"status":"error","message":"JSON malformado: Unexpected UTF-8 BOM (decode using utf-8-sig)"}`.
- **Correção sugerida em `src/cli.py`:**
  - Abrir `input_path` com `encoding="utf-8-sig"` (que é idêntico a `"utf-8"` quando não há BOM, e ignora o BOM transparentemente caso exista);
  - Capturar `(OSError, UnicodeError)` no bloco `try/except` de `main()`.

---

### F-07 [Severidade Média] — Truncamento silencioso se `--input` e `--output` forem o mesmo arquivo
- **Onde:** `src/cli.py` (linhas `46–61`).
- **Descrição:** Se o usuário executar `./run.sh --data-dir ./db --input arq.jsonl --output arq.jsonl`, `output_path.open("w")` trunca `arq.jsonl` para `0 bytes` antes da leitura começar, apagando o workload e retornando código `0` sem aviso.
- **Correção sugerida em `src/cli.py`:**
  ```python
  if output_path.exists() and input_path.resolve() == output_path.resolve():
      print("ERRO: --input e --output não podem apontar para o mesmo arquivo.", file=sys.stderr)
      return 2
  ```

---

### F-08 [Severidade Média] — Regex de `package_submission.py` mantém comentário de rascunho no `README.md`
- **Onde:** `scripts/package_submission.py` (linhas `59–65`) e `README.md` (linha `9`).
- **Reprodução comprovada:** A linha 9 atual do `README.md` é:
  `- **Grupo:** \`XX\` *(quando o número for divulgado, basta rodar \`python scripts/package_submission.py --grupo NUMERO\`)*`
  Ao rodar `package_submission.py --grupo 07`, o regex `r"(- \*\*Grupo:\*\* `)[^`]+(`)"` produz:
  `- **Grupo:** \`07\` *(quando o número for divulgado, basta rodar \`python scripts/package_submission.py --grupo NUMERO\`)*`
  Ou seja, o avaliador verá dentro do `.zip` final uma instrução de rascunho citando `scripts/package_submission.py` (pasta que nem faz parte do `.zip`).
- **Correção sugerida:** Alterar o regex (ou editar `README.md`) para limpar o sufixo em itálico quando `group_id != "XX"`:
  ```python
  updated_readme = re.sub(
      r"(- \*\*Grupo:\*\* `)[^`]+(`).*$",
      rf"\g<1>{group_id}\g<2>",
      readme_text,
      count=1,
      flags=re.MULTILINE,
  )
  ```

---

### F-09 [Severidade Média / Visual] — Transbordamento horizontal de texto na Tabela 2.1 do `report.pdf`
- **Onde:** `report.pdf` (Página 1, Seção 2.1, Tabela *"Layout do Arquivo de Dados (data.log)"*) e `scripts/generate_report.py` (linhas `225–234` e `408–412`).
- **Descrição:** Na inspeção visual da renderização do `report.pdf`, o método `PDFCanvas.draw_table()` desenha cada célula em linha única sem quebra automática e usa `font_size=8.3` na Tabela 2.1 (enquanto a Tabela 2.2 usa `font_size=7.9`). Como resultado, na linha `Record Payload`, o texto `"Bytes do valor codificado em UTF-8 (0 bytes em strings vazias ou DELETE)"` **ultrapassa a borda vertical direita da tabela**, invadindo a margem direita da Página 1 (a palavra `DELETE)` fica fora da grade).
- **Correção sugerida em `scripts/generate_report.py`:** Passar `font_size=7.8` na chamada `pdf.draw_table(...)` da seção 2.1 (linha 412) ou encurtar levemente o texto para `"Bytes UTF-8 do valor (0 bytes em string vazia ou DELETE)"`.

---

### F-10 [Severidade Baixa] — Execução direta de módulos individuais em `tests/` falha com `ModuleNotFoundError`
- **Onde:** `tests/test_data_log.py`, `tests/test_hash_index.py`, `tests/test_engine_persistence.py`, `tests/test_protocol_and_memory.py`.
- **Descrição:** Todos os quatro arquivos terminam com `if __name__ == "__main__": unittest.main()`, dando a entender que podem ser executados diretamente (`python3 tests/test_data_log.py`). Contudo, diferentemente de `tests/run_all_tests.py` e `src/cli.py`, eles não inserem `PROJECT_ROOT` em `sys.path`. Rodar `python tests/test_data_log.py` falha com:
  `ModuleNotFoundError: No module named 'src'`.
  *(Nota: Os dois comandos documentados no `README.md` — `python3 tests/run_all_tests.py` e `python3 -m unittest discover -s tests -v` — funcionam perfeitamente!)*

---

### F-11 [Severidade Baixa / Arquitetura] — Complexidade teórica de memória do `VERIFY` e I/O durante `compact()`
- **Onde:** `src/hash_index.py` (linhas `405`, `412`) e `src/engine.py` (linhas `182–190`).
- **Observação 1 (Para responder com precisão na apresentação caso o professor pergunte):** O `README.md` e o `report.pdf` afirmam que `VERIFY` usa memória estritamente $O(1)$. Para os **valores** no `data.log`, isso é 100% verdade (são lidos em *chunks* fixos de `64 KB`, mesmo para valores de vários megabytes). Já na validação estrutural do `index.db` (`verify_structure()`):
  - `visited = bytearray(self.total_pages)` aloca `1 byte` por página de `4 KB` ($O(P)$, ou `0,024%` do tamanho do índice);
  - `seen_keys_in_bucket: set[int]` guarda as chaves de **um bucket por vez** ($O(N / 512)$). Como o número de buckets (`512`) é fixo, assintoticamente $N / 512$ é $O(N)$ em número de chaves, embora na prática seja irrisório (~566 KB para 10.000 chaves). Se questionados pela banca, explicar essa distinção mostra domínio profundo do código!
- **Observação 2 (Desempenho da compactação):** Em `StorageEngine.compact()`, o loop chama `tmp_log.append_raw_put()` (que faz `flush()` a cada chave) e `tmp_idx.upsert()` (que regrava os `4 KB` do superbloco + `CRC32` + `flush()` a **cada chave copiada**). Para datasets moderados o desempenho ainda é muito rápido (nosso teste de compactação real de `16,57 MiB` levou apenas `0,34 s`), mas caso houvesse centenas de milhares de chaves ativas simultâneas durante uma compactação, adiar o `flush` para o `fsync()` final aceleraria `compact()` em mais de 10x.

---

### F-12 [Severidade Baixa / Preventiva] — Conferência da especificação formal de `DELETE` no Moodle e pequenos detalhes textuais
1. **`DELETE` em chave inexistente:** O motor retorna `{"id": ..., "status": "ok"}` quando a chave não existe (semântica idempotente documentada com transparência no `README.md` e no `report.pdf`). Em `descrição_tarefas.txt` (linhas 20–21), `not_found` é citado apenas para `GET(key)`, o que corrobora a escolha do grupo. Ainda assim, como a linha 75 menciona *"Protocolo JSONL: a especificação formal de PUT, GET, DELETE e VERIFY foi disponibilizada"*, recomenda-se conferir rapidamente no PDF/página do protocolo no Moodle se `DELETE` em chave ausente realmente espera `"ok"` (e não `"not_found"`).
2. **Unidades em `GUIA_ESTUDO_TRABALHO_ED2.md` (linha 231):** O guia de estudo diz `6.919,93 KB (~6,9 MB)`. Como `benchmark_workloads.py` divide bytes por `1024.0`, `6.919,93 KiB` equivalem a **`6,76 MiB`** (como está correto na tabela do `report.pdf`!) ou **`7,09 MB`** decimais — vale apenas ter atenção para não falar `6,9 MB` na apresentação.
3. **Referência aos testes públicos no `README.md` (Seção 3.2):** Os comandos usam `workloads/public/...` e `scripts/check_results.py`, exatamente como no Guia de Submissão. Como essas pastas não vão dentro do `.zip` (corretamente!), é útil ter em mente na apresentação que essa etapa pressupõe executar na pasta do kit `workload-publico-ed2` do professor.

---

## 4. Relatório Completo da Bateria de Testes Executados

Durante a auditoria, executamos **6 suítes de validação** totalizando **38 cenários distintos** e mais de **25.000 operações em disco**:

### 4.1 Suíte Unitária e de Integração do Grupo (`tests/`)
- **Comando:** `python tests/run_all_tests.py` e `python -m unittest discover -s tests -v`
- **Resultado:** **13/13 testes unitários `OK`** + **3/3 workloads JSONL autorais `PASS`** (`group-edge-cases`: 12/12, `group-persistence-part1`: 6/6, `group-persistence-part2`: 6/6).

### 4.2 Validação Oficial do Contrato `./run.sh` via Bash (`Git Bash` / POSIX)
- **Cenário 1 (`persistence-setup.jsonl`):** `./run.sh` criou o diretório de dados do zero e processou as 8 operações -> `check_results.py`: **`PASS: 8 respostas conferidas.`**
- **Cenário 2 (`persistence-restart.jsonl` em novo processo):** Reabriu o mesmo `--data-dir`, confirmou atualização de `key=10`, persistência da remoção de `key=20`, reinserção de `key=20` e `VERIFY` -> `check_results.py`: **`PASS: 5 respostas conferidas.`**
- **Cenário 3 (Execução fora da raiz do projeto + caminhos com espaços):** Invocado a partir de um diretório temporário externo com espaços em `--data-dir`, `--input` e `--output` -> **`PASS: 8 respostas conferidas.`**
- **Paridade de arquivos públicos:** Confirmado byte a byte (`SHA/bytes == True`) que `workloads/public/*` e `scripts/check_results.py` são idênticos aos arquivos originais de `workload-publico-ed2/`.

### 4.3 Fuzzing Diferencial Intensivo (15.000 Operações + Colisões + Compactações + 10 Reinicializações)
- **Configuração:** `num_buckets=2` (forçando cadeias longas de páginas de *overflow* e reciclagem constante na `free_page_head`), `compaction_min_dead_bytes=64 KB` (forçando diversas compactações automáticas durante o teste), chaves extremas (`0`, `1`, `2^32`, `2^63`, `2^64 - 1` e aleatórias), payloads contendo string vazia `""`, byte nulo `\x00`, aspas, barras, emojis UTF-8 (`🚀`), JSON aninhado e strings de `70.000 bytes` (múltiplos *chunks* de 64 KB), com **10 fechamentos e reaberturas completas** do motor e **309 execuções de `VERIFY`**.
- **Resultado:** **`PASS` (100% de igualdade com dicionário oráculo em todas as 15.000 operações; tempo total: `8,99 s`)**.

### 4.4 Testes de Escala, Valores Grandes e Gatilho Padrão de Compactação (`16 MiB`)
| Cenário de Estresse | Volume em Disco | Pico de RAM (`tracemalloc`) | Tempo | Resultado `VERIFY` |
| :--- | :--- | :--- | :--- | :---: |
| Valor único gigante (`~4,5 MB` UTF-8) + Restart + `VERIFY` | `~4,50 MiB` (`data.log`) | **`384,76 KB`** (durante `VERIFY`) | `< 0,2 s` | **PASS** |
| Escala JSONL: `10.000` chaves (`2 KB` cada) + `VERIFY` | `19,72 MiB` (`data.log`) + `2,00 MiB` (`index.db`) | **`566,14 KB`** (`< 0,56 MiB`) | `4,40 s` | **PASS** |
| Gatilho padrão de compactação automática (`16 MiB` `dead_bytes`) | Cresceu até `16,57 MiB` e compactou na iteração `256` para **`1,44 MiB`** | **`712,81 KB`** (`< 0,70 MiB`) | `0,34 s` | **PASS** |

### 4.5 Testes de Corrupção Adversarial (com `CRC32` Forjado!)
Testamos se a camada estrutural do `VERIFY` captura corrupções lógicas mesmo quando um atacante/bug recalcula um `CRC32` válido para a página ou registro adulterado:
- Payload com bytes UTF-8 inválidos (`\xff\xfe\xfd\xfc`) e `record_crc32` recalculado válido -> **Detectado (`PASS`)**;
- Chave gravada no bucket primário errado com `page_crc32` válido -> **Detectado (`PASS`)**;
- Página de *overflow* órfã adicionada ao `index.db` com `superblock` `CRC32` válido -> **Detectado (`PASS`)**;
- Ciclo infinito em `next_page_id` (`página 2 -> página 2`) com `page_crc32` válido -> **Detectado sem travar em loop infinito tanto no `GET` quanto no `VERIFY` (`PASS`)**.

### 4.6 Testes Adversariais de Protocolo, CLI e Queda Simulada
| Teste | Resultado Atual | Referência |
| :--- | :---: | :--- |
| *Lone surrogate* `\ud800` em `value` do `PUT` | **PASS** (erro JSON estruturado) | — |
| `NaN` e `Infinity` em `id`/`key`, além de `id: 0` e `id: ""` | **PASS** (`NaN`/`Inf` rejeitados; `0` e `""` aceitos) | — |
| *Lone surrogate* `\ud800` em `id` ou `op` | **FALHOU** (crash `UnicodeEncodeError`) | **F-03** |
| Inteiro JSON com `5.000` dígitos em `key` | **FALHOU** (crash `ValueError`) | **F-02** |
| Separadores `U+2028` / `U+2029` / `U+0085` validados com `check_results.py` | **FALHOU** (`splitlines()` quebra linha JSON) | **F-04** |
| Bytes não-UTF-8 brutos (`0xFF`) e UTF-8 BOM (`EF BB BF`) em `--input` | **FALHOU** (traceback bruto / erro na linha 1) | **F-06** |
| `--input` igual a `--output` | **FALHOU** (trunca entrada para `0 B`) | **F-07** |
| Simulação das 3 janelas de queda entre `data.log` e `index.db` no `VERIFY` | **FALHOU** (`VERIFY` retornou `"ok"`) | **F-05** |

---

## 5. Plano de Ação Recomendado Antes da Entrega (Hoje)

Se desejarem deixar o projeto **100% blindado** antes de enviar no Moodle hoje às 23h59, a ordem recomendada de ajustes rápidos (todos cirúrgicos e de baixo risco) é:

1. **Corrigir `F-02`, `F-03`, `F-04` em `src/protocol.py` e `F-06`, `F-07` em `src/cli.py`:** garante que nenhuma entrada malformada ou caractere Unicode exótico derrube o processo ou falhe no `check_results.py`.
2. **Adicionar a checagem de `expected_file_size == actual_file_size` em `StorageEngine.verify()` (`F-05`):** apenas 6 linhas em `src/engine.py` que tornam o `VERIFY` capaz de detectar quedas no meio da escrita exatamente como prometido no `report.pdf`.
3. **Ajustar `font_size=7.8` na Tabela 2.1 em `scripts/generate_report.py` (`F-09`) e o regex do `README.md` em `scripts/package_submission.py` (`F-08`).**
4. **(Opcional) Adicionar `sys.path.insert(0, ...)` no topo dos 4 arquivos `tests/test_*.py` (`F-10`).**
5. **Regerar e validar o pacote final com o número real do grupo (`F-01`):**
   ```bash
   python tests/run_all_tests.py
   python scripts/package_submission.py --grupo SEU_NUMERO
   ```
   > **Atenção:** Sempre gere o `.zip` usando `scripts/package_submission.py` (nunca compactando a pasta inteira manualmente pelo Explorer/WinRAR), pois o script garante permissões Unix `0755` no `run.sh`, quebras de linha `LF` e exclui arquivos extras da raiz (como este relatório e o guia de estudo).
