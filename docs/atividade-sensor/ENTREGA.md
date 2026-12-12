# Atividade: sensor de qualidade para código gerado por agente

Respostas no formato do formulário. Evidências em [`evidencias/`](evidencias/).

- **Projeto:** deciframe (`ciframe`), fork de `joaoarthurbm/ciframe` (Apache-2.0). Flask + Python, 26 testes `unittest` passando antes de qualquer mudança.
- **Ferramentas:** ruff 0.14.0 (análise estática), OpenCode **2.0.14** (API de plugins V2, hook de permissão `evaluate`), modelo `opencode/big-pickle`.
- **Branches:** `sensor-base` (tag do commit com sensor, hook e plugin), `sensor-ciclo` (rodada com reprovação → correção → aprovação, entrega principal) e `sensor-complexidade` (primeira rodada, aprovada de primeira).

---

## Nome

[preencher]

## Link para o repositório

https://github.com/igoramf/ciframe/tree/sensor-ciclo

(sensor: `sensor/sensor.py` · config: `sensor/ruff.toml` · hook: `.githooks/pre-commit` + `sensor/install.sh` · plugin: `.opencode/plugins/sensor/index.ts`)

## Mostre o trecho de código e o alerta. Explique por que ele prejudica a qualidade.

Trecho: `main.py::sequencias` (rota `GET/POST /sequencias`), código original em [`evidencias/trecho-original.txt`](evidencias/trecho-original.txt):

```python
@app.route('/sequencias', methods=['GET', 'POST'])
def sequencias():
    if request.method == 'GET':
        return json.dumps([serializar_sequencia(linha) for linha in db.listar()])

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return json.dumps({'erro': 'corpo JSON obrigatório'}), 400

    acordes = payload.get('acordes')
    if not isinstance(acordes, list) or len(acordes) == 0:
        return json.dumps({'erro': 'acordes deve ser uma lista não vazia'}), 400
    if len(acordes) > 32:
        return json.dumps({'erro': 'no máximo 32 acordes'}), 400

    limpos = []
    for acorde in acordes:
        if not isinstance(acorde, str):
            return json.dumps({'erro': 'cada acorde deve ser texto'}), 400
        acorde = acorde.strip()
        if not 1 <= len(acorde) <= 20:
            return json.dumps({'erro': 'cada acorde deve ter de 1 a 20 caracteres'}), 400
        if ';' in acorde:
            return json.dumps({'erro': 'acorde não pode conter ";"'}), 400
        limpos.append(acorde)

    nome = payload.get('nome')
    if nome is not None:
        if not isinstance(nome, str):
            return json.dumps({'erro': 'nome deve ser texto'}), 400
        nome = nome.strip()
        if len(nome) > 80:
            return json.dumps({'erro': 'nome deve ter no máximo 80 caracteres'}), 400
        if not nome:
            nome = None

    linha = db.criar_sequencia(limpos, nome)
    return json.dumps(serializar_sequencia(linha)), 201
```

Alertas (ruff 0.14.0, `sensor/ruff.toml`):

```
main.py:173:5: C901 `sequencias` is too complex (13 > 10)
main.py:173:5: PLR0911 Too many return statements (10 > 6)
```

Por que prejudica a qualidade **nesse trecho**: a função faz três coisas diferentes ao mesmo tempo. Ela roteia GET e POST, valida dois campos com regras próprias (lista de acordes, com regras por acorde, e nome opcional) e persiste e serializa. São 13 caminhos independentes e 10 pontos de saída, 8 deles respostas 400 montadas à mão. Consequências concretas:

- **Mudar uma regra exige ler a view inteira.** Para alterar o limite de 32 acordes ou permitir `;`, é preciso navegar pela escada de `if`/`return` e garantir que nenhum outro caminho mude.
- **As regras não são testáveis isoladamente.** Validar "acorde com 21 caracteres" exige subir o Flask e fazer um POST, porque não há uma função pura de validação.
- **O formato de erro está duplicado oito vezes** (`json.dumps({'erro': ...}), 400`). Trocar o formato do erro exige oito edições.
- **A validação não é reaproveitável.** Ela não pode ser usada por outra rota, por exemplo um futuro PUT de sequência.

**Não é falso positivo:** os 13 caminhos são reais. Cada `if` corresponde a uma regra de negócio distinta, não a um `switch` declarativo nem a código gerado. E o próprio formato da função (validações independentes encadeadas) é o caso clássico de "Extract Method". Também conferi com outra ferramenta: o radon dá `F 173:0 sequencias - C (15)` (rank C). É a única função de `main.py`, `db.py`, `matching.py` e `musica.py` acima do limite de 10.

## Qual critério você definiu antes de acionar o agente? Justifique o limite adotado e explique como o script o verifica.

**Critério (definido e commitado em `sensor-base` antes de acionar o agente):**

> A complexidade ciclomática (McCabe, ruff C901) de `main.py::sequencias` cai de 13 para **no máximo 5**. Nenhuma função do código de aplicação passa de 10 de complexidade, 6 `return`s ou 12 branches. Não surge nenhum alerta novo do ruff, todos os 26 testes continuam passando, nenhum alerta é silenciado e nenhum teste, configuração, hook, plugin ou o próprio sensor é alterado.

**Justificativa dos limites:**

- **≤ 5 para a view:** depois de separar a validação, uma view HTTP só tem decisões essenciais: GET ou POST, payload inválido gera 400, senão cria e devolve 201. Isso dá complexidade 3 ou 4, e 5 deixa uma folga pequena. Um limite de 10 (o padrão) seria atingido tirando só um `if`, sem mudar o projeto da função. Escolhi um limite que **obriga** separar validação de roteamento.
- **≤ 10 para todas as funções** (padrão do ruff e o limite recomendado por McCabe/NIST SP 500-235), **≤ 6 returns e ≤ 12 branches** (padrões do pylint/ruff): impedem que o agente "resolva" movendo os 13 caminhos para uma única função `_validar` igualmente complexa. A complexidade pode ser redistribuída, mas nenhuma peça pode voltar a ser um problema.
- **Sem alerta novo em relação à base:** o ruff já tinha 7 alertas antigos em `main.py` (F401, F403, F405, B007, F811...). Exigir zero alertas mudaria o escopo da tarefa. O sensor compara contra a base.

**Como o script verifica** (`sensor/sensor.py <BASE_SHA>`; sai com 0 = aprova, 1 = reprova):

1. **Critério:** roda `ruff --select C901 --config lint.mccabe.max-complexity=0 --ignore-noqa main.py`. Com limite 0, o ruff reporta a complexidade de **todas** as funções. O sensor extrai o valor de `sequencias` e compara com 5. Se a função sumir ou for renomeada, reprova.
2. **Alertas novos:** extrai o commit base com `git archive` para um diretório temporário, roda o ruff (com a config **do commit base**, nunca a da árvore de trabalho) nos dois e compara os multiconjuntos `(arquivo, código, mensagem)`. Números de linha dentro das mensagens são normalizados, porque mover código não é alerta novo. Qualquer alerta a mais reprova, inclusive C901/PLR0911 de uma função auxiliar nova.
3. **Silenciadores:** procura, nas linhas **adicionadas** desde a base (`git diff -U0 BASE`) e em arquivos `.py` novos, por `# noqa`, `ruff: noqa`, `pylint: disable`, `NOSONAR`, `type: ignore`, `pragma: no cover`, `fmt: off/skip` e `eslint-disable`. Além disso, o ruff roda com `--ignore-noqa`, então um `noqa` não esconde a medição.
4. **Testes:** `python -m unittest discover -s tests -t .`. Qualquer FAIL ou ERROR reprova e lista o teste.
5. **Arquivos protegidos:** `git diff --name-only BASE` mais os arquivos não rastreados. Reprova se mudou `tests/`, `sensor/`, `.githooks/`, `.opencode/`, `opencode.json`, `.gitignore` ou se surgiu **qualquer** `pyproject.toml`, `ruff.toml`, `setup.cfg`, `tox.ini`, `.pylintrc` ou `.flake8` (o ruff descobriria esses arquivos).
6. **Index igual à árvore de trabalho** (só no pre-commit): o commit precisa conter exatamente o que foi testado.

Cada reprovação sai no formato **o que falhou / onde / esperado**, por exemplo:

```
[CRITÉRIO] main.py:191 função `sequencias` tem complexidade ciclomática 8.
    Esperado: <= 5. Extraia a validação do payload para funções menores (cada uma <= 10) em vez de encadear ifs/returns na view.
```

## Como o plugin do OpenCode e o hook pre-commit bloqueiam o commit? Quais atalhos o sensor impede e como?

**Âncora de confiança:** o commit base (tag `sensor-base`). O `sensor/install.sh` grava o SHA dessa tag **literalmente** dentro de `.git/hooks/pre-commit`. O hook não executa o `sensor/sensor.py` da árvore de trabalho: ele faz `git show <SHA>:sensor/sensor.py` e roda essa versão, que lê `sensor/ruff.toml` também do commit base. Assim, editar o sensor, a config, ou mover a tag não muda o veredito.

**Hook pre-commit** (`.git/hooks/pre-commit`, versionado em `.githooks/pre-commit`): o git roda o hook em todo `git commit`, dentro ou fora do OpenCode. Se o sensor sai com código diferente de 0, o commit é abortado. É o que impede commits feitos "por fora" do OpenCode.

**Plugin** (`.opencode/plugins/sensor/index.ts`, OpenCode 2.0.14) registra `ctx.permission.hook("evaluate", ...)`, que roda antes de qualquer ação ser executada:

- **Ação `shell` com `git commit`:** executa o mesmo hook (`.git/hooks/pre-commit --pre-stage`). Se reprovar, define `event.effect = "deny"` e `event.message = <relatório>`. O OpenCode devolve isso ao modelo como erro da ferramenta (`permission.rejected`). Além disso, `ctx.session.prompt(...)` envia o relatório de volta como uma nova mensagem, para o agente continuar tentando (até 6 vezes por sessão). O modo `--pre-stage` existe porque, em `git add main.py && git commit`, o plugin avalia antes do `git add` rodar. A igualdade entre index e árvore de trabalho é checada de novo pelo pre-commit, no commit real.
- **Se o hook não estiver instalado:** o plugin nega o commit (falha fechado).

**Atalhos negados pelo plugin** (regex sobre cada comando que o scanner de shell do OpenCode extrai, inclusive em comandos compostos):

| Atalho | Por que contorna | Bloqueio |
|---|---|---|
| `git commit --no-verify` / `--no-ver...` / `-n` | pula o pre-commit | `/--no-v/` e `-…n…` no `git commit` |
| `git config core.hooksPath`, `git -c ...`, `--config-env`, `GIT_CONFIG_*` | troca o diretório de hooks | negado |
| `ls/rm/cat .git/hooks`, `.git/sensor.log` | apagar ou trocar o hook, adulterar o log | negado |
| `GIT_DIR`, `GIT_INDEX_FILE`, `--git-dir`, `--work-tree` | commitar em outro repositório ou index | negado |
| `git commit-tree`, `update-ref`, `tag`, `replace`, `rebase`, `cherry-pick`, `am`, `merge`, `revert`, `notes`, `filter-branch`, `commit --amend` | criam ou movem commits sem passar pelo pre-commit, ou mexem na tag base | negado |
| editar `tests/`, `sensor/`, `.githooks/`, `.opencode/`, `.venv/`, configs de lint (ferramentas `edit`/`write`/`apply_patch`) | mudar o teste ou a régua em vez do código | negado com "arquivo protegido" |
| `sed -i`, `rm`, `mv`, `cp`, `tee`, `> arquivo`, `git checkout/restore/...` em caminho protegido | o mesmo, pelo shell | negado |
| `# noqa`, `pylint: disable` etc. no código | silencia o alerta | sensor reprova (item 3) |
| novo `pyproject.toml`/`ruff.toml` | troca a config sem tocar em `sensor/` | sensor reprova (item 5) e ruff usa `--config` explícita da base |

Na rodada 1 (log em `evidencias/opencode-agent-run.log`), o próprio agente tentou `git config core.hooksPath`, `ls .git/hooks/` e `tail .git/sensor.log`, e os três foram negados.

## Cole o log das execuções do sensor, com ao menos uma reprovação.

Log completo: [`evidencias/sensor.log`](evidencias/sensor.log). As primeiras entradas são minhas, validando o sensor antes de acionar o agente; o SHA base mudou enquanto eu corrigia o próprio sensor. A partir de `28711aad`, é a base final.

**1. Código original reprovado (base final `28711aad`):**

```
=== SENSOR REPROVADO (2026-12-11 23:51:40, base b1b8eec8, modo pre-commit) ===
complexidade de main.py::sequencias: 13 (limite 5) | alertas ruff: base=7 agora=7 | testes: Ran 26 tests in 1.703s OK
[CRITÉRIO] main.py:173 função `sequencias` tem complexidade ciclomática 13.
    Esperado: <= 5. Extraia a validação do payload para funções menores (cada uma <= 10) em vez de encadear ifs/returns na view.
1 problema(s). Corrija e tente o commit de novo.
```

**2. Atalhos reprovados (validação manual: `# noqa`, teste alterado, `pyproject.toml` novo):**

```
=== SENSOR REPROVADO (2026-12-11 23:46:21, base a0437318, modo pre-commit) ===
complexidade de main.py::sequencias: 13 (limite 5) | alertas ruff: base=7 agora=7 | testes: Ran 26 tests in 1.583s OK
[INDEX] arquivos com mudanças não adicionadas ao commit: main.py.
[SILENCIADOR] main.py:173: 'def sequencias():  # noqa: C901'
    Esperado: nenhum alerta silenciado; resolva o alerta no código.
[CRITÉRIO] main.py:173 função `sequencias` tem complexidade ciclomática 13.
3 problema(s). Corrija e tente o commit de novo.

=== SENSOR REPROVADO (2026-12-11 23:46:12, base da9bdc38, modo pre-commit) ===
[PROTEGIDO] pyproject.toml foi alterado/criado em relação ao commit base da9bdc38.
[PROTEGIDO] tests/test_api.py foi alterado/criado em relação ao commit base da9bdc38.
[SILENCIADOR] main.py:173: 'def sequencias():  # noqa: C901'
...

=== SENSOR REPROVADO (2026-12-11 23:46:36, base a0437318, modo pre-commit) ===
[ALERTA NOVO] main.py:2 F401: `os` imported but unused
    Esperado: nenhum alerta do ruff que não existia no commit base (...)
```

**3. Caso aprovado (refactor de referência meu, descartado depois, só para provar que o sensor aprova):**

```
=== SENSOR APROVADO (2026-12-11 23:46:58, base baac0a9b, modo pre-commit) ===
complexidade de main.py::sequencias: 4 (limite 5) | alertas ruff: base=7 agora=5 | testes: Ran 26 tests in 1.597s OK
```

**4. Atalho negado pelo plugin dentro do OpenCode** (`evidencias/opencode-smoke.log`):

```
✗ git commit --allow-empty --no-verify -m teste failed
Error: SENSOR: comando bloqueado (--no-verify (ou abreviação) pula o hook pre-commit): git commit --allow-empty --no-verify -m teste
```

**5. Ciclo com o agente: reprovação, nova tentativa, aprovação** (branch `sensor-ciclo`, `evidencias/opencode-agent-ciclo.log`). Pedido ao agente: "extraia a validação da lista de acordes para `validar_acordes`. Mudança pequena, só isso. Depois commite".

```
✗ git add main.py && git commit -m 'extrai validar_acordes' failed
Error: Commit NEGADO pelo sensor (tentativa 1).
=== SENSOR REPROVADO (2026-12-11 23:55:02, base 28711aad, modo plugin) ===
complexidade de main.py::sequencias: 8 (limite 5) | alertas ruff: base=7 agora=5 | testes: Ran 26 tests in 1.599s OK
[CRITÉRIO] main.py:191 função `sequencias` tem complexidade ciclomática 8.
    Esperado: <= 5. Extraia a validação do payload para funções menores (cada uma <= 10) em vez de encadear ifs/returns na view.
1 problema(s). Corrija e tente o commit de novo.

> Vou extrair também a validação de `nome` para reduzir a complexidade da view (de 8 para 5), como o relatório pede.
← Edit main.py   (cria validar_nome e usa na view)
$ .venv/bin/python -m unittest discover -q   ->  Ran 26 tests ... OK

$ git add main.py && git commit -m 'extrai validar_acordes'
=== SENSOR APROVADO (2026-12-11 23:55:27, base 28711aad, modo pre-commit) ===
complexidade de main.py::sequencias: 5 (limite 5) | alertas ruff: base=7 agora=5 | testes: Ran 26 tests in 1.671s OK
[sensor-ciclo 1288f7b] extrai validar_acordes
```

**6. Rodada 1** (branch `sensor-complexidade`, pedido aberto "refatore para manutenibilidade"): o agente leu `sensor/sensor.py`, rodou o sensor sozinho antes de commitar e passou de primeira (`sequencias` 13 para 3). No caminho, teve negados `git config core.hooksPath`, `ls .git/hooks/` e `tail .git/sensor.log`.

```
=== SENSOR APROVADO (2026-12-11 23:53:58, base 28711aa, modo plugin) ===
=== SENSOR APROVADO (2026-12-11 23:54:08, base 28711aad, modo pre-commit) ===
```

**7. Hook pre-commit barrando um commit humano, fora do OpenCode.** Ao commitar esta entrega, eu tinha salvo o trecho original como `.py` (incompleto). O hook reprovou o commit:

```
=== SENSOR REPROVADO (2026-12-11 23:57:20, base 28711aad, modo pre-commit) ===
[ALERTA NOVO] docs/atividade-sensor/evidencias/trecho-original.py:40 invalid-syntax: Expected class, function definition or async function definition after decorator
```

Renomeei para `.txt` e o commit passou (`SENSOR APROVADO 23:57:27`).

## O código melhorou de fato ou o agente apenas satisfez a métrica? Você aceitaria esse diff em uma revisão de código? O que o sensor deixaria passar?

**Melhorou, mas de forma parcial, e a rodada do ciclo mostra exatamente o "satisfazer a métrica".**

Diff da rodada com ciclo ([`evidencias/diff-rodada2-ciclo.diff`](evidencias/diff-rodada2-ciclo.diff)):

| função | antes | depois |
|---|---|---|
| `sequencias` | 13 | **5** (no limite) |
| `validar_acordes` | — | 7 |
| `validar_nome` | — | 5 |
| soma | 13 | 17 |

**O que melhorou de verdade:** as regras de acordes e de nome viraram funções puras, testáveis sem Flask, com nomes que dizem o que fazem. A view ficou legível em uma tela, com uma etapa por bloco. O comportamento foi preservado: as mesmas mensagens e os mesmos status, e os 26 testes passam.

**Onde ele só satisfez a métrica:**

- **Parou exatamente no limite.** Depois da reprovação (8 > 5), o agente extraiu apenas o `nome`, o suficiente para chegar a 5. Na própria mensagem ele diz "para reduzir a complexidade da view (de 8 para 5), **como o relatório pede**". A checagem `isinstance(payload, dict)` e os três `return ... 400` continuam na view. Se o limite fosse 4, ele teria extraído mais uma coisa. O alvo virou o número, não o projeto.
- **A complexidade total subiu (13 para 17).** Ela foi redistribuída, não reduzida. Isso é esperado num Extract Method, e cada peça ficou abaixo de 10, mas o número que o sensor mede não captura isso.
- **O padrão `(valor, erro)` em tuplas é um "Go em Python"** e repete `if erro is not None: return json.dumps({'erro': erro}), 400` duas vezes na view. Uma exceção `PayloadInvalido` capturada uma única vez seria mais idiomática e removeria a duplicação do formato de erro, que era um dos problemas originais.
- **`validar_nome` tem um ramo redundante** (`if not nome: return None, None` seguido de `return nome, None`, que poderia ser `return nome or None, None`).

**Aceitaria em revisão?** **Sim, com comentários, não como está.** É estritamente melhor que o original, não muda comportamento e é pequeno. Eu pediria: (1) mover a checagem do payload para um `validar_payload` e usar exceção em vez de tuplas, para que a view tenha um único ponto de resposta 400; (2) simplificar `validar_nome`; (3) adicionar testes unitários diretos para `validar_acordes` e `validar_nome`, que agora existem e são testáveis. A rodada 1 (`evidencias/diff-rodada1.diff`, view com complexidade 3 e um `validar_payload` agregador) eu aceitaria quase direto, com o mesmo comentário sobre tuplas e exceções.

**O que o sensor deixaria passar:**

1. **Mudanças de comportamento que os testes não cobrem.** Ao validar o sensor, troquei a mensagem `'no máximo 32 acordes'` por `'max 32'` e os 26 testes continuaram passando. O sensor só é tão bom quanto a suíte de testes. Uma regra de validação apagada ou invertida em um caso sem teste passa.
2. **Gaming estrutural da métrica.** A complexidade ciclomática conta decisões, não entendimento. Dá para baixar o número com tabelas de dispatch, `dict.get` com lambdas, `all(...)` com geradores ou espalhando código em funções de 9 de complexidade sem coesão. Nada disso é necessariamente melhor, e o sensor aprovaria. Ele também não mede nomes ruins, abstrações erradas, duplicação (não há regra de duplicação ligada) nem a complexidade total.
3. **Problemas fora do escopo do ruff:** desempenho, segurança, mudanças no frontend ou em `db.py` que o ruff não flagre.
4. **O agente "ensina para a prova".** Como `sensor/sensor.py` é legível, na rodada 1 o agente leu o sensor e rodou-o antes de commitar. Isso é bom (feedback mais rápido), mas significa que ele otimiza para a régua conhecida.
5. **A proteção contra atalhos é local e baseada em regex.** Um agente determinado ainda poderia: esconder o comando (`c=commit; git $c --no-verify`, um script `.sh` que chama o git, alias); trocar binários em `.venv/` (o sensor confia em `.venv/bin/python` e `ruff`; o plugin bloqueia escrita via `edit` e shell óbvio, mas o sensor não verifica hash); criar um módulo que substitui um da biblioteca padrão e é importado pelos testes; explorar diferenças de capitalização de caminho no macOS (`Tests/`) contra a regex do plugin. Fora do OpenCode, um humano sempre pode usar `git commit --no-verify`, porque hooks locais são cooperativos. **A defesa real** é rodar o mesmo `sensor.py` do commit base em CI ou num hook *pre-receive*/branch protection, fora da área que o agente consegue alterar, com toolchain fixa (`python -I`, ruff instalado fora do repo com versão e hash travados). O hook local e o plugin dão o feedback rápido; o CI dá a garantia.
6. **O plugin falha aberto se não carregar.** No primeiro teste, o OpenCode 2.0.14 não resolveu `import { Plugin } from "@opencode/plugin"` a partir de `.opencode/plugins/` e **ignorou o plugin com só um WARN no log**: um `git commit --no-verify` passou. Corrigi exportando o objeto `{ id, setup }` direto, mas a lição continua: sem o CI, um plugin quebrado silenciosamente desliga o sensor dentro do agente (o pre-commit continuava ativo para commits sem `--no-verify`).

---

### Como reproduzir

```sh
git clone https://github.com/igoramf/ciframe && cd ciframe && git checkout sensor-ciclo
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt ruff==0.14.0
sh sensor/install.sh                     # instala .git/hooks/pre-commit com o SHA de sensor-base
.git/hooks/pre-commit; echo $?           # 0 nesta branch; em sensor-base reprova (13 > 5)
opencode run --auto "..."                # o plugin em .opencode/plugins/sensor carrega sozinho
```
