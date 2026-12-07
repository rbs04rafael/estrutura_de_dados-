# Guia Completo de Estudo — Persistent Storage Engine (Estrutura de Dados II)

Este documento foi escrito especialmente para você (Rafael e Kayke) entender **100% do trabalho, do enunciado até cada decisão da nossa implementação**, sem precisar decorar linhas de código. Ao terminar esta leitura, você saberá explicar com naturalidade e segurança qualquer ponto do projeto na apresentação em sala.

---

## Parte 1 — O Que o Trabalho Está Pedindo? (Entendendo do Zero)

### 1.1 A grande diferença entre Estrutura de Dados I e Estrutura de Dados II

Para entender o objetivo do professor, pense na diferença entre as duas disciplinas:

* **Em Estrutura de Dados I (Memória Principal / RAM):** Você cria listas, árvores e tabelas hash em variáveis na memória RAM. A RAM é muito rápida, mas sofre de **dois problemas graves** no mundo real:
  1. **Ela apaga tudo quando o programa termina** (é volátil).
  2. **Ela é pequena e limitada** (você não consegue carregar um banco de dados de 50 GB dentro de 4 GB de RAM).
* **Em Estrutura de Dados II (Memória Secundária / Disco e SSD):** Os dados precisam viver **gravados diretamente em arquivos no disco**. O desafio deixa de ser apenas *"organizar variáveis na memória"* e passa a ser:
  1. **Persistência:** Se o programa fechar agora e for aberto amanhã em outro processo, todos os dados inseridos ou atualizados precisam continuar lá, intactos, e os dados removidos precisam continuar removidos.
  2. **Economia rigorosa de RAM:** O programa **não pode** simplesmente ler o arquivo inteiro do disco para um dicionário na RAM quando abre, porque o conjunto de dados (*dataset*) pode ser **maior do que a memória RAM disponível**. Ele precisa saber ir direto ao ponto certo do arquivo no disco lendo apenas pequenos pedaços por vez.

### 1.2 O que é um *Storage Engine* (Motor de Armazenamento)?

Quando alguém usa um banco de dados famoso (como PostgreSQL, MySQL, Redis ou RocksDB), existe uma peça interna fundamental chamada **Storage Engine**. Ela é o "motor" que recebe pedidos simples de leitura/gravação e resolve o trabalho pesado no disco: *em qual byte do arquivo gravar, como achar esse byte rápido depois sem ler o arquivo inteiro, como lidar com textos que aumentam de tamanho e como detectar se o arquivo corrompeu*.

**O que o trabalho pede é exatamente isso:** que a dupla construa um **Storage Engine Chave-Valor Persistente** próprio, feito do zero.
* É por isso que a especificação **proíbe** usar SQLite, RocksDB, LevelDB ou `dbm`/`shelve`: usar uma dessas ferramentas seria terceirizar justamente o motor que é o objeto da avaliação.

---

### 1.3 Os Dados e as 4 Operações Obrigatórias

O nosso motor guarda pares no formato **`(chave, valor)`**:

* **Chave (`key`):** Sempre um número inteiro positivo de 64 bits sem sinal (**`uint64`**), que vai de `0` até `18.446.744.073.709.551.615` ($2^{64} - 1$). Exemplo: `10`, `91`, `0`.
* **Valor (`value`):** Um texto (`string` em UTF-8) de **tamanho variável**. Pode ser vazio (`""`), curto (`"alfa"`) ou um texto enorme com milhares de caracteres, acentos e quebras de linha.

O motor precisa executar **4 operações**:

| Operação | O que ela faz na prática | O que ela responde |
| :--- | :--- | :--- |
| **`PUT(key, value)`** | Guarda o par `(key, value)` no disco. **Regra crucial:** se a chave já existia antes, o valor antigo é **substituído** pelo novo. Se a chave tinha sido apagada no passado, ela volta a existir normalmente. | `status: "ok"` |
| **`GET(key)`** | Procura a chave no disco. Se existir, devolve o valor mais recente dela. Se nunca foi inserida (ou se já foi apagada por um `DELETE`), informa que não existe. | `status: "ok", value: "..."` **ou** `status: "not_found"` |
| **`DELETE(key)`** | Remove a chave e invalida seu valor no banco, de modo que futuros `GET(key)` respondam `not_found`. | `status: "ok"` |
| **`VERIFY`** | Faz uma vistoria completa nos arquivos do disco para confirmar que nenhum byte foi corrompido, cortado ou desorganizado. | `status: "ok"` (ou `"error"` se detectar arquivo corrompido) |

---

### 1.4 Como o Professor Avalia o Programa? (O Contrato `run.sh` e JSONL)

Além de olhar o relatório e a apresentação, a correção roda um teste automatizado no **Linux**. Para que o corretor do professor consiga conversar com o programa de qualquer grupo (seja feito em C, C++, Python ou Rust), o Guia de Submissão definiu um **contrato único**:

```bash
./run.sh --data-dir CAMINHO_DA_PASTA --input ENTRADA.jsonl --output SAIDA.jsonl
```

1. **`--data-dir`:** É a pasta onde o nosso motor cria e guarda os arquivos binários dele no disco. Se a pasta ainda não existir, o motor deve criá-la sozinho.
2. **`--input` (Arquivo JSONL de entrada):** *JSON Lines* significa apenas **"um objeto JSON por linha"**. Cada linha é uma ordem numerada com um `id`:
   ```json
   {"id": 1, "op": "put", "key": 10, "value": "alfa"}
   {"id": 2, "op": "get", "key": 10}
   ```
3. **`--output` (Arquivo JSONL de saída):** Para cada linha da entrada, o nosso motor processa a ordem e escreve **uma linha correspondente** na saída repetindo o mesmo `id`:
   ```json
   {"id": 1, "status": "ok"}
   {"id": 2, "status": "ok", "value": "alfa"}
   ```
4. **Regra contra falhas silenciosas:** Se o arquivo de entrada mandar algo absurdo (uma chave negativa `-5`, um texto no lugar do número da chave, uma operação que não existe, ou se o disco estiver corrompido), o programa **jamais pode travar ou fechar em silêncio**. Ele deve responder educadamente na linha daquele `id`:
   ```json
   {"id": 7, "status": "error", "message": "Explicação clara do motivo do erro"}
   ```

#### Por que o teste público (`workload-publico-ed2`) tem DOIS arquivos executados em sequência?
Repare no que o teste público oficial faz:
1. **1ª Execução (`persistence-setup.jsonl`):** Chama o `run.sh` apontando para `--data-dir ./data-publica`. Ele insere `10 -> "alfa"`, insere `20 -> "beta"`, atualiza `10 -> "alfa-v2"`, deleta `20` e roda `verify`. **Aqui o programa termina e fecha completamente (toda a memória RAM dele deixa de existir!).**
2. **2ª Execução (`persistence-restart.jsonl`):** Abre um **novo processo do zero** apontando para a **mesma pasta `./data-publica`** e pergunta: *"Quem é a chave 10? E quem é a chave 20?"*.
   * O motor precisa responder que a `10` vale `"alfa-v2"` (o valor atualizado sobreviveu!) e que a `20` é `"not_found"` (a remoção também sobreviveu!), e depois reinserir `20 -> "beta-reinserido"` com sucesso.
   * Por fim, o script `check_results.py` do professor compara linha por linha a nossa saída com o gabarito `.expected.jsonl` e imprime **`PASS`**.

### 1.5 O que a especificação deixou claro que NÃO é exigido?
Para você saber responder caso alguém pergunte o escopo do trabalho:
* **Não é exigido `SCAN`** (buscar um intervalo em ordem crescente, ex.: *"me dê todas as chaves entre 100 e 500 em ordem"*).
* **Não é exigido *Crash Recovery*** (recuperar uma gravação se o cabo de força do computador for puxado exatamente no milissegundo em que um byte estava sendo escrito). A persistência exigida é após o encerramento normal do processo.
* **Não há competição de velocidade (*ranking*):** O foco da nota é **correção, persistência real em memória secundária, integridade e clareza arquitetural**.

---

## Parte 2 — Nossas Tomadas de Decisão (Por Que Construímos Assim?)

Esta é a parte mais valiosa para a sua apresentação. Em engenharia de software, toda escolha tem um motivo. Veja as **6 grandes decisões** que tomamos:

### Decisão 1: Escolha do Python 3 (Apenas Biblioteca Padrão)
* **Por que escolhemos?** Como não há ranking de velocidade em microssegundos e o próprio corretor do professor (`check_results.py`) já roda em Python 3 no Linux, usar Python 3 puro elimina 100% dos riscos de o código não compilar na máquina do professor por diferença de versão de compilador C/C++.
* **E isso não "esconde" os conceitos de Estrutura de Dados II?** **Não!** Não usamos nenhum banco embutido nem dicionários em RAM para guardar os dados. Usamos os módulos nativos de baixo nível do Python (`struct`, `os`, `io`, `zlib`) para manipular **bytes binários, páginas fixas de 4 KB, ponteiros de posição em arquivo (`seek`) e checksums `CRC32` diretamente no disco**, exatamente como faríamos em C, mas sem risco de *buffer overflow* ao ler JSON com textos gigantes.

---

### Decisão 2: Por que dividir os dados em DOIS arquivos (`data.log` + `index.db`)?

Imagine que você tentasse guardar tudo em **um único arquivo** com espaços fixos.
Surge um problema clássico de memória secundária: **os valores têm tamanho variável!**
* Hoje a chave `10` guarda `"oi"` (2 bytes).
* Amanhã alguém faz `PUT(10, "um texto gigante de 5.000 bytes")`.
* O texto de 5.000 bytes **não cabe** no buraco antigo de 2 bytes onde `"oi"` estava! Para enfiar lá no meio, você teria que empurrar todo o resto do arquivo para frente (o que é absurdamente lento em disco).

**Como bancos de dados profissionais resolvem isso? Separando o CADERNO do FICHÁRIO:**

```mermaid
flowchart LR
    M["Motor (StorageEngine)"] --> IDX["index.db (O Fichário: tamanho fixo)"]
    M --> LOG["data.log (O Caderno: valores variáveis)"]
    IDX -- "Aponta: está no byte 32, mede 4 bytes" --> LOG
```

1. **`data.log` (O Caderno Contínuo / *Append-Only*):**
   * Toda vez que chega um `PUT(key, value)`, nunca esprememos dados no meio do arquivo. Nós simplesmente vamos até o **final do arquivo** e escrevemos o registro novo lá!
   * Como escrevemos sempre no final, um valor de 2 bytes e um valor de 50.000 bytes ficam perfeitamente acomodados um atrás do outro, sem desperdiçar espaço.
   * Ao gravar no final, anotamos duas informações simples: **"Em qual byte do arquivo começou (`offset`)"** e **"Quantos bytes o valor ocupa (`value_len`)"**.
2. **`index.db` (O Fichário de Gavetas Fixas):**
   * Para não precisarmos ler o `data.log` inteiro procurando onde está a chave `10`, criamos o arquivo `index.db`.
   * Repare na mágica: mesmo que o texto lá no `data.log` tenha 50.000 bytes, a "ficha" dele no `index.db` só precisa guardar **três números de tamanho fixo**:
     `[ Chave (8 bytes) | Posição no data.log (8 bytes) | Tamanho do valor (4 bytes) ]` = **sempre exatos 20 bytes!**
   * Como toda ficha tem exatos 20 bytes, conseguimos organizar o `index.db` em blocos matemáticos perfeitos no disco!

---

### Decisão 3: Qual estrutura usar no `index.db`? (Por que Hash Paginado em Disco?)

A especificação nos deu liberdade para escolher a estrutura e justificá-la. Analisamos as 4 alternativas possíveis:

| Alternativa | Como funciona | Por que aceitamos ou descartamos? |
| :--- | :--- | :--- |
| **1. Busca Sequencial sem Índice** | Lê o `data.log` do começo ao fim em todo `GET`. | **Descartada:** Muito lenta ($O(N)$) quando o arquivo cresce. |
| **2. Índice Hash todo na RAM (Bitcask)** | Guarda os textos no disco, mas mantém todas as chaves num `dict` na RAM. | **Descartada:** Viola a regra de *"datasets maiores que a RAM"* caso existam milhões de chaves sob pouca memória! |
| **3. Árvore B+ em Disco** | Árvore balanceada de páginas em disco mantendo as chaves ordenadas. | **Descartada para este escopo:** Sua grande vantagem é fazer busca por intervalo (`SCAN`), que **não é requisito** deste trabalho. Em troca, exige algoritmos complexos de divisão e fusão de nós no `DELETE`, aumentando risco de bugs. |
| **4. Tabela Hash Paginada em Disco (Nossa Escolha!)** | Divide o `index.db` em "gavetas" (*buckets*) fixas de **4 KB** no disco acessadas por função hash. | **Escolhida!** Acha qualquer chave em **$O(1)$ médio** (lendo só 1 página de 4 KB do disco), **gasta RAM constante** (nunca carrega o índice todo na memória) e é limpa, rápida e segura. |

---

### Decisão 4: Por que páginas de exatos `4096 bytes` (4 KB)?

O arquivo `index.db` é fatiado em páginas de **4096 bytes (4 KB)**:
* **Página 0:** É o "Superbloco" (cabeçalho geral do índice, guardando quantas gavetas existem, quantas chaves estão ativas e onde começa a lista de páginas recicláveis).
* **Páginas 1 até 512:** São as **512 gavetas (*buckets*) primárias**.

**Por que 4 KB?** Porque sistemas operacionais (Linux/Windows) e SSDs modernos conversam com o disco em blocos físicos de **4 KB**. Quando o nosso motor pede para ler uma página de 4096 bytes, o disco entrega aquele bloco inteiro em uma única operação física!
Dentro de cada página de 4096 bytes:
* `24 bytes` ficam para o cabeçalho da página (assinatura, checksum `CRC32`, contador de fichas e ponteiro para página extra).
* Sobram `4072 bytes`, onde cabem **exatamente 203 fichas de 20 bytes** (`203 × 20 = 4060 bytes`, mais `12 bytes` zerados de alinhamento).
* Só nas 512 gavetas primárias (que ocupam apenas **2 MB** no disco), cabem **`512 × 203 = 103.936` chaves diferentes** sem precisar de nenhuma página extra!

---

### Decisão 5: A "Pegadinha" do Hash no Python — Por que criamos o `SplitMix64`?

Para saber em qual das 512 gavetas guardar a chave `91`, usamos uma **função de espalhamento (Hash)**: transformamos `91` em um número bem misturado e pegamos o resto da divisão por 512 (`hash(91) % 512 + 1`).

**Aqui havia uma armadinha perigosa:** A função `hash()` padrão do Python muda sua semente aleatória toda vez que um novo processo inicia (por segurança contra ataques web) e trata números grandes de 64 bits de forma dependente da plataforma. Se dependêssemos de um hash que muda ao reiniciar, o programa salvaria a chave na Gaveta 40 na primeira execução e, ao reiniciar, procuraria na Gaveta 312 — perdendo todos os dados!

**Nossa decisão:** Implementamos nossa própria função matemática pura de 64 bits (**`SplitMix64`**). Ela usa apenas operações de bits e multiplicações fixas de 64 bits:
* É **100% determinística**: a chave `91` sempre dará o exato mesmo resultado hoje, daqui a um ano, no Windows ou no Linux.
* Espalha até chaves sequenciais (`1, 2, 3, 4...`) uniformemente pelas 512 gavetas, evitando que uma gaveta encha enquanto as outras ficam vazias.

---

### Decisão 6: Integridade com `CRC32` (O "Dígito Verificador" contra Corrupção)

Sabe os dois últimos dígitos do CPF, que servem para detectar se alguém digitou um número errado? Em sistemas de armazenamento, usamos o **`CRC32`** (um código matemático de 4 bytes calculado sobre todos os bytes daquele registro ou página).

Nós colocamos `CRC32` em **quatro lugares**:
1. No cabeçalho do `data.log`;
2. Em **cada registro individual** gravado no `data.log`;
3. No superbloco (Página 0) do `index.db`;
4. Em **cada página de 4 KB** do `index.db`.

Se um único bit do arquivo for corrompido no disco, ou se o arquivo for cortado pela metade, a conta do `CRC32` não bate com o valor gravado e o nosso motor detecta a corrupção na hora!

---

## Parte 3 — Como Tudo Funciona na Prática? (Passo a Passo das Operações)

Veja a história do que acontece dentro do motor em cada comando, sem precisar olhar código:

### 3.1 Quando chega um `PUT(10, "alfa")` (Nova Inserção)
1. O leitor JSONL lê apenas essa linha da entrada e confere se `10` é mesmo um `uint64` válido e se `"alfa"` é texto.
2. O motor vai até o **fim do `data.log`** (digamos, no byte `32`), calcula o `CRC32` e grava o pacote `[CRC32 | Tipo=PUT | Chave=10 | Tamanho=4 | "alfa"]`.
3. O motor calcula a gaveta da chave `10` usando `SplitMix64(10) % 512 + 1` (digamos que dê **Página 87**).
4. Ele vai no `index.db`, pula direto (`seek`) para a **Página 87**, lê apenas aqueles **4 KB** para a RAM e procura se a chave `10` já está entre as fichas ativas daquela página.
5. Como não está, ele adiciona a ficha `(chave=10, posição=32, tamanho=4)` na página, recalcula o `CRC32` da Página 87, grava esses 4 KB de volta no disco, atualiza o contador de chaves ativas e responde `{"id": ..., "status": "ok"}`.

### 3.2 E se chegar um `PUT(10, "alfa-versao-2")` (Sobrescrita)?
1. O motor **não** mexe no `"alfa"` antigo lá no byte 32 do `data.log`. Ele vai no **final atual do `data.log`** (digamos, byte `90`) e grava o novo registro `"alfa-versao-2"` (13 bytes).
2. Depois, vai na **Página 87** do `index.db`, encontra a ficha da chave `10` que apontava para o byte `32` e **atualiza a ficha no lugar**: agora ela aponta para `(chave=10, posição=90, tamanho=13)`!
3. Os bytes antigos lá na posição 32 viraram "rascunho velho" (*espaço morto*). O motor soma esse tamanho no contador `dead_bytes` do cabeçalho para saber quanto lixo já acumulou.

### 3.3 E se uma gaveta de 203 fichas lotar? (Páginas de *Overflow*)
* Se uma página primária atingir 203 chaves e chegar a 204ª chave para aquela mesma gaveta, o motor cria uma **Página de Overflow** de 4 KB no final do `index.db` (ou pega uma página reciclada da lista livre) e liga um ponteiro `next_page_id` da gaveta primária para essa página extra — formando uma pequena corrente de páginas no disco!

### 3.4 Quando chega um `GET(10)`
1. O motor calcula `SplitMix64(10) % 512 + 1` -> **Página 87**.
2. Dá um único pulo (`seek`) na Página 87 do `index.db`, confere o `CRC32` da página e procura a chave `10` nas fichas (seguindo para a página de *overflow* apenas se houver).
   * Se não achar em lugar nenhum da gaveta: já responde `{"status": "not_found"}` na hora!
3. Achando a ficha `(posição=90, tamanho=13)`, ele dá um único pulo para o byte `90` do `data.log`, lê o registro, confere o `CRC32` para ter certeza de que o texto está íntegro e devolve `{"status": "ok", "value": "alfa-versao-2"}`.

### 3.5 Quando chega um `DELETE(10)` (Sem Acumular "Lápides" no Índice!)
Em muitas tabelas hash simples, quando você apaga um item, precisa deixar uma "lápide" (*tombstone*) ocupando espaço para sempre, o que deixa as buscas lentas com o tempo. **Nós fizemos melhor:**
1. Na **Página 87** do `index.db`, se a chave `10` estava na posição 2 de 5 fichas ativas, nós simplesmente pegamos a **última ficha ativa (posição 5) e movemos para cima da posição 2**, diminuindo o contador `entry_count` de 5 para 4! O vetor de fichas continua 100% compacto, sem buracos!
2. **Reciclagem inteligente (*Free-List*):** Se essa remoção aconteceu numa página extra de *overflow* e ela ficou com **0 fichas**, nós tiramos essa página da corrente da gaveta e a penduramos na **`free_page_head`** (uma lista de páginas livres guardada no Superbloco). Quando qualquer outra gaveta precisar de página extra no futuro, ela **reaproveita essa página vazia** sem fazer o arquivo `index.db` crescer à toa!
3. No `data.log`, gravamos um pequeno registro de remoção (`Tipo=DELETE`) para histórico e somamos o espaço antigo em `dead_bytes`.

### 3.6 Compactação Automática (*Garbage Collection*)
*"Mas se o `data.log` sempre escreve no final, e se alguém atualizar a mesma chave 100.000 vezes? O arquivo vai crescer para sempre?"*
**Não!** Nós criamos uma rotina de **Compactação (`compact`)**:
* Quando o espaço morto (`dead_bytes`) passa de **16 MB** e já é maior do que os dados vivos, o motor faz uma faxina automática:
* Ele percorre o `index.db` lendo **1 página de 4 KB por vez** (sem gastar RAM!), copia **apenas os valores vivos atuais** para um `data.log.compact` novinho em folha, atualiza os endereços num `index.db.compact`, força a gravação física no disco (`fsync`) e troca os arquivos antigos pelos novos de uma só vez (`os.replace`). Todo o lixo desaparece!

### 3.7 O que o `VERIFY` confere? (Auditoria em 3 Estágios com RAM Constante)
Quando o workload envia `{"op": "verify"}`, o nosso motor faz uma inspeção rigorosa em 3 etapas:
1. **Inspeção completa do `data.log`:** Percorre o arquivo do byte 0 até o fim (lendo em pedaços pequenos de 64 KB para nunca estourar a RAM, mesmo num valor gigante). Confere assinatura mágica, se algum registro ficou cortado na metade, se todos os bytes são texto UTF-8 válido e se o `CRC32` de cada registro bate.
2. **Inspeção completa do `index.db`:** Verifica o Superbloco e todas as páginas de 4 KB: confere `CRC32` de cada página, garante que não existe nenhum loop infinito (*ciclo*) nos ponteiros `next_page_id`, garante que nenhuma página ficou "órfã" perdida no arquivo, que não há chaves duplicadas e que toda chave está na gaveta matemática certa do `SplitMix64`.
3. **Cruzamento Índice ↔ Dados:** Para cada ficha ativa no `index.db`, vai até o `offset` apontado no `data.log` e confirma: *"Lá nesse endereço existe mesmo um registro `PUT` válido, com a mesma chave e o mesmo tamanho que o índice diz?"*. Se qualquer detalhe falhar, o `VERIFY` reporta `"status": "error"` explicando a corrupção encontrada!

---

## Parte 4 — A Prova Real do Uso de Memória RAM (Os Resultados do Relatório)

No `report.pdf` (Página 3), apresentamos os números reais medidos com `tracemalloc` em dois cenários (`scripts/benchmark_workloads.py`):

* **Workload 1 (1.000 operações em 2 processos com reinicialização):**
  * Tamanho do `data.log`: **`36,06 KB`**
  * Pico de memória RAM gasta pelo motor: **`561,86 KB`** (~0,55 MB)
* **Workload 2 (4.000 operações com textos grandes de até 8 KB):**
  * Tamanho do `data.log`: **`6.919,93 KB`** (~6,9 MB — **192 vezes maior** que no Workload 1! Somando com os 2 MB do `index.db`, são quase **9 MB em disco**).
  * Pico de memória RAM gasta pelo motor: **`575,01 KB`** (~0,56 MB)!

**O que esse resultado prova para o professor?**
Mesmo quando os dados no disco cresceram **192 vezes** (chegando a quase 9 MB), a memória RAM usada pelo programa continuou **congelada em ~0,56 MB** (menos de 7% do tamanho dos dados em disco!). Isso comprova na prática que o nosso motor **não mantém o dataset na RAM** e funciona perfeitamente em memória secundária real.

---

## Parte 5 — Mapa Rápido das Pastas e Arquivos do Projeto

Para você saber exatamente onde mora cada peça quando abrir o projeto:

```text
Estrutura_de_Dados_2/
├── run.sh                         # Porta de entrada oficial exigida pelo professor no Linux
├── README.md                      # Manual técnico (pré-requisitos, comandos, arquitetura e formato)
├── report.pdf                     # Relatório oficial de 3 páginas pronto para entrega
│
├── src/                           # CÓDIGO-FONTE DO NOSSO STORAGE ENGINE
│   ├── constants.py               # Tamanhos de páginas (4096 B), cabeçalhos e formatos binários
│   ├── errors.py                  # Tipos de erro organizados (Validação, Corrupção, Disco)
│   ├── hash_utils.py              # Validador estrito de uint64 e função hash SplitMix64
│   ├── data_log.py                # Cuida apenas do arquivo data.log (escrita no fim, leitura e CRC32)
│   ├── hash_index.py              # Cuida apenas do arquivo index.db (páginas de 4 KB, overflow, free-list)
│   ├── engine.py                  # Maestro: coordena data_log + hash_index no PUT, GET, DELETE, VERIFY e compact()
│   ├── protocol.py                # Traduz cada linha JSONL para chamadas no engine e formata respostas/erros
│   └── cli.py                     # Recebe --data-dir, --input e --output do run.sh em modo streaming
│
├── tests/                         # TESTES CRIADOS PELO GRUPO (vão junto no .zip)
│   ├── run_all_tests.py           # Roda TODOS os testes unitários + workloads do grupo de uma vez
│   ├── test_data_log.py           # Testa o data.log isolado e simula corrupção de bits nele
│   ├── test_hash_index.py         # Testa páginas de 4 KB, lotação (overflow) e reciclagem (free-list)
│   ├── test_engine_persistence.py # Testa fechar/reabrir o banco várias vezes, compactação e VERIFY
│   ├── test_protocol_and_memory.py# Testa JSONs inválidos, chaves fora de uint64 e limite de RAM < 1 MB
│   └── workloads/                 # Testes JSONL autorais do grupo (chaves 0 e máx, UTF-8, restart)
│
└── scripts/                       # FERRAMENTAS AUXILIARES DE VALIDAÇÃO E ENTREGA
    ├── check_results.py           # Verificador oficial da disciplina (compara saída com gabarito)
    ├── benchmark_workloads.py     # Roda os 2 experimentos de desempenho/RAM usados no relatório
    ├── generate_report.py         # Gera o report.pdf de 3 páginas automaticamente
    └── package_submission.py      # Monta e audita o arquivo final ED2_2026_2_grupo-XX.zip
```

---

## Parte 6 — Perguntas Prováveis do Professor na Apresentação (e Como Responder!)

Treine estas 7 respostas curtas com o Kayke — elas cobrem praticamente tudo o que costuma ser perguntado em bancas de Estrutura de Dados II:

1. **"Qual estrutura de dados em memória secundária vocês escolheram e por quê?"**
   > *"Escolhemos uma arquitetura com dois arquivos binários: uma **Tabela Hash Paginada em Disco (`index.db`)** com páginas fixas de 4 KB, combinada com um **Log de Dados Append-Only (`data.log`)**. Escolhemos Hash Paginado em vez de Árvore B+ porque o trabalho não exigia busca ordenada por intervalo (`SCAN`), e o Hash nos entrega `PUT`, `GET` e `DELETE` com complexidade média $O(1)$ em acessos a disco e código muito menos sujeito a falhas estruturais."*

2. **"Como vocês garantem que o motor funciona se o dataset for maior que a memória RAM?"**
   > *"Em três níveis: primeiro, a CLI processa o arquivo JSONL em **streaming** (lendo e respondendo uma linha por vez, sem carregar a entrada inteira). Segundo, os valores ficam só no `data.log` em disco. Terceiro, o índice **não** é carregado num dicionário em RAM: cada operação calcula a página pelo hash e lê apenas **uma página de 4 KB** do `index.db`. Nos nossos testes com `tracemalloc`, o arquivo em disco passou de quase 9 MB enquanto o pico de RAM do motor ficou estável em cerca de 575 KB."*

3. **"Como vocês tratam valores de tamanho variável e sobrescritas?"**
   > *"Todo `PUT` grava o novo valor sempre no final do `data.log` e obtém o `offset` (posição em bytes) e o `value_len`. No `index.db`, todas as entradas têm tamanho fixo de 20 bytes `(key, offset, value_len)`. Se uma chave sofre sobrescrita com um valor maior ou menor, basta anexar o novo valor no fim do `data.log` e atualizar o ponteiro de 20 bytes na página de 4 KB do `index.db`. O espaço antigo vira `dead_bytes` e é limpo pela compactação quando acumula."*

4. **"O que acontece quando há muitas colisões no mesmo bucket do Hash?"**
   > *"Cada página primária de 4 KB comporta até 203 chaves (nos 512 buckets cabem mais de 103 mil chaves sem colisão de página). Se um bucket passar de 203 chaves, alocamos uma **página de overflow** de 4 KB encadeada pelo campo `next_page_id`. E quando chaves são removidas no `DELETE` e uma página de overflow esvazia, ela não é desperdiçada: vai para uma **free-list** no superbloco para ser reutilizada."*

5. **"Como funciona a persistência entre execuções? Por que não usaram o `hash()` nativo do Python?"**
   > *"Todos os metadados e dados são gravados imediatamente em formato binário Little-Endian com `struct` e `flush` nos arquivos `data.log` e `index.db`. Não usamos o `hash()` nativo do Python porque ele usa uma semente aleatória diferente a cada execução (`PYTHONHASHSEED`), o que faria o motor procurar a chave no bucket errado após reiniciar. Por isso implementamos o hash determinístico de 64 bits `SplitMix64`."*

6. **"O que a operação `VERIFY` de vocês realmente verifica?"**
   > *"Ela faz uma auditoria em 3 etapas usando RAM constante: (1) varre todo o `data.log` em blocos de 64 KB checando truncamento, UTF-8 válido e o checksum `CRC32` de cada registro; (2) varre todas as páginas do `index.db` validando o `CRC32` de cada página, ausência de ciclos ou páginas órfãs e se cada chave está no bucket certo; e (3) cruza os dois arquivos, conferindo se todo ponteiro ativo no `index.db` bate com um registro `PUT` válido daquela mesma chave no `data.log`."*

7. **"Quais são as limitações conhecidas da arquitetura de vocês?"**
   > *"Duas limitações conscientes de projeto: primeiro, como usamos índice Hash e não Árvore B+, não suportamos `SCAN` ordenado por faixa de chaves (que não era requisito). Segundo, não implementamos *Write-Ahead Log* para recuperação de queda brusca de energia no meio de uma escrita (*crash recovery*, também fora do escopo), embora o nosso `VERIFY` detecte qualquer corrupção ou truncamento caso isso ocorra."*
