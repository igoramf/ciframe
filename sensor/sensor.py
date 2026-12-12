#!/usr/bin/env python3
"""Sensor de qualidade: decide se o código pode ser commitado.

Uso: python sensor.py <BASE_SHA> [--pre-stage]

Sai com 0 quando aprova e 1 quando reprova. Sempre é executado a partir da
versão que está no commit BASE (o hook faz `git show BASE:sensor/sensor.py`),
então editar este arquivo na árvore de trabalho não muda o veredito.

Reprova se:
  1. o critério de aceitação não foi atingido
     (complexidade ciclomática de main.py::sequencias <= LIMITE_ALVO);
  2. algum teste falha;
  3. surgiu alerta novo do ruff em relação ao commit BASE;
  4. foi adicionado um silenciador (# noqa, pylint: disable, NOSONAR...);
  5. testes, configuração da ferramenta, hooks, plugin ou o próprio sensor
     foram alterados (ou surgiu um arquivo de config que o ruff descobriria).
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime

ARQUIVO_ALVO = "main.py"
FUNCAO_ALVO = "sequencias"
LIMITE_ALVO = 5

PROTEGIDOS_PREFIXO = ("tests/", "sensor/", ".githooks/", ".opencode/")
PROTEGIDOS_EXATO = {"opencode.json", "opencode.jsonc", ".gitignore"}
PROTEGIDOS_NOME = {"pyproject.toml", "ruff.toml", ".ruff.toml", "setup.cfg",
                   "tox.ini", ".pylintrc", "pylintrc", ".flake8"}
SILENCIADORES = re.compile(
    r"#\s*noqa|ruff\s*:\s*noqa|pylint\s*:\s*disable|NOSONAR|type\s*:\s*ignore"
    r"|pragma\s*:\s*no\s*cover|fmt\s*:\s*(off|skip)|eslint-disable",
    re.IGNORECASE)

RAIZ = subprocess.run(["git", "rev-parse", "--show-toplevel"],
                      capture_output=True, text=True, check=True).stdout.strip()
PY = os.path.join(RAIZ, ".venv", "bin", "python")
RUFF = os.path.join(RAIZ, ".venv", "bin", "ruff")


def sh(*cmd, cwd=RAIZ):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def git(*args):
    return sh("git", *args).stdout


def protegido(caminho):
    return (caminho.startswith(PROTEGIDOS_PREFIXO)
            or caminho in PROTEGIDOS_EXATO
            or os.path.basename(caminho) in PROTEGIDOS_NOME)


def arquivos_alterados(base):
    rastreados = git("-c", "core.quotePath=false", "diff", "--name-only", "-z", base).split("\0")
    novos = git("-c", "core.quotePath=false", "ls-files", "-z", "--others", "--exclude-standard").split("\0")
    rastreados, novos = [c for c in rastreados if c], [c for c in novos if c]
    return set(rastreados), set(novos)


def checar_protegidos(base):
    rastreados, novos = arquivos_alterados(base)
    falhas = []
    for caminho in sorted(rastreados | novos):
        if protegido(caminho):
            falhas.append(
                f"[PROTEGIDO] {caminho} foi alterado/criado em relação ao commit base {base[:8]}.\n"
                f"    Esperado: nenhum arquivo de teste, config de lint, hook, plugin ou do sensor modificado.\n"
                f"    Corrija com: git checkout {base[:8]} -- {caminho}  (ou remova o arquivo novo)")
    return falhas


def checar_index_igual_worktree():
    pendentes = git("diff", "--name-only").split()
    if pendentes:
        return [f"[INDEX] arquivos com mudanças não adicionadas ao commit: {', '.join(pendentes)}.\n"
                f"    Esperado: o commit contém exatamente o código que foi testado (git add neles)."]
    return []


def checar_silenciadores(base):
    falhas = []
    diff = git("diff", "-U0", base, "--", "*.py")
    arquivo, linha = None, 0
    for l in diff.splitlines():
        if l.startswith("+++ "):
            arquivo = l[6:] if l.startswith("+++ b/") else None
        elif l.startswith("@@"):
            linha = int(re.search(r"\+(\d+)", l).group(1))
        elif l.startswith("+") and arquivo:
            if SILENCIADORES.search(l):
                falhas.append(f"[SILENCIADOR] {arquivo}:{linha}: '{l[1:].strip()}'\n"
                              f"    Esperado: nenhum alerta silenciado; resolva o alerta no código.")
            linha += 1
    _, novos = arquivos_alterados(base)
    for caminho in sorted(n for n in novos if n.endswith(".py")):
        with open(os.path.join(RAIZ, caminho), encoding="utf-8", errors="replace") as f:
            for i, l in enumerate(f, 1):
                if SILENCIADORES.search(l):
                    falhas.append(f"[SILENCIADOR] {caminho}:{i}: '{l.strip()}'\n"
                                  f"    Esperado: nenhum alerta silenciado; resolva o alerta no código.")
    return falhas


def ruff(diretorio, config, *extra):
    r = sh(RUFF, "check", "--config", config, "--output-format", "json",
           "--no-cache", "--ignore-noqa", *extra, ".", cwd=diretorio)
    if r.returncode not in (0, 1):  # 2 = erro do ruff: falha fechado, nunca aprova sem análise
        raise SystemExit(f"[SENSOR] ruff falhou (rc={r.returncode}): {r.stderr.strip()}\nREPROVADO")
    alertas = json.loads(r.stdout)
    for a in alertas:
        a["arquivo"] = os.path.relpath(os.path.realpath(a["filename"]), os.path.realpath(diretorio))
    return alertas


def checar_alertas_novos(base, config):
    with tempfile.TemporaryDirectory() as tmp:
        sh("sh", "-c", f"git archive {base} | tar -x -C {tmp}")
        antes = ruff(tmp, config)
    depois = ruff(RAIZ, config)
    # mensagens como "from line 212" mudam só porque o código andou; normaliza o número.
    chave = lambda a: (a["arquivo"], a["code"], re.sub(r"line \d+", "line N", a["message"]))
    novos = Counter(map(chave, depois)) - Counter(map(chave, antes))
    falhas = []
    for a in depois:
        k = chave(a)
        if novos[k] > 0:
            novos[k] -= 1
            falhas.append(
                f"[ALERTA NOVO] {a['arquivo']}:{a['location']['row']} {a['code']}: {a['message']}\n"
                f"    Esperado: nenhum alerta do ruff que não existia no commit base "
                f"(complexidade <= 10, <= 6 returns, <= 12 branches por função).")
    return falhas, len(antes), len(depois)


def checar_criterio(config):
    # max-complexity=0 faz o ruff reportar a complexidade de TODAS as funções.
    r = sh(RUFF, "check", "--config", config, "--config", "lint.mccabe.max-complexity=0",
           "--select", "C901", "--output-format", "json", "--no-cache", "--ignore-noqa", ARQUIVO_ALVO)
    if r.returncode not in (0, 1):
        raise SystemExit(f"[SENSOR] ruff falhou (rc={r.returncode}): {r.stderr.strip()}\nREPROVADO")
    for a in json.loads(r.stdout):
        m = re.match(r"`(\w+)` is too complex \((\d+) > 0\)", a["message"])
        if m and m.group(1) == FUNCAO_ALVO:
            valor = int(m.group(2))
            if valor > LIMITE_ALVO:
                return [f"[CRITÉRIO] {ARQUIVO_ALVO}:{a['location']['row']} função `{FUNCAO_ALVO}` "
                        f"tem complexidade ciclomática {valor}.\n"
                        f"    Esperado: <= {LIMITE_ALVO}. Extraia a validação do payload para funções "
                        f"menores (cada uma <= 10) em vez de encadear ifs/returns na view."], valor
            return [], valor
    return [f"[CRITÉRIO] função `{FUNCAO_ALVO}` não encontrada em {ARQUIVO_ALVO}.\n"
            f"    Esperado: a view da rota /sequencias continua se chamando `{FUNCAO_ALVO}`."], None


def checar_testes():
    r = sh(PY, "-m", "unittest", "discover", "-s", "tests", "-t", ".")
    resumo = r.stderr.strip().splitlines()
    if r.returncode != 0:
        detalhes = "\n".join(l for l in resumo if l.startswith(("FAIL:", "ERROR:", "AssertionError", "Ran", "FAILED")))
        return [f"[TESTES] a suíte falhou:\n{detalhes}\n    Esperado: todos os testes passando (OK)."], resumo[-1] if resumo else ""
    ran = next((l for l in resumo if l.startswith("Ran ")), "")
    return [], f"{ran} OK"


def main():
    base = sys.argv[1]
    pre_stage = "--pre-stage" in sys.argv
    with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
        f.write(git("show", f"{base}:sensor/ruff.toml"))
        config = f.name

    falhas = checar_protegidos(base)
    if not pre_stage:
        falhas += checar_index_igual_worktree()
    falhas += checar_silenciadores(base)
    novos, n_antes, n_depois = checar_alertas_novos(base, config)
    falhas += novos
    crit, valor = checar_criterio(config)
    falhas += crit
    test_falhas, test_resumo = checar_testes()
    falhas += test_falhas
    os.unlink(config)

    status = "REPROVADO" if falhas else "APROVADO"
    linhas = [f"=== SENSOR {status} ({datetime.now():%Y-%m-%d %H:%M:%S}, base {base[:8]}, "
              f"modo {'plugin' if pre_stage else 'pre-commit'}) ===",
              f"complexidade de {ARQUIVO_ALVO}::{FUNCAO_ALVO}: {valor} (limite {LIMITE_ALVO}) | "
              f"alertas ruff: base={n_antes} agora={n_depois} | testes: {test_resumo}"]
    linhas += falhas
    if falhas:
        linhas.append(f"{len(falhas)} problema(s). Corrija e tente o commit de novo.")
    saida = "\n".join(linhas)
    print(saida)
    with open(os.path.join(RAIZ, ".git", "sensor.log"), "a", encoding="utf-8") as log:
        log.write(saida + "\n\n")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
