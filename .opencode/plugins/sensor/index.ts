// Plugin do sensor de qualidade (OpenCode 2.0.14, API de plugins V2).
// Exporta direto o objeto { id, setup } (o que Plugin.define recebe): o OpenCode 2.0.14
// não resolve o pacote @opencode/plugin a partir de .opencode/plugins/.
// Usa o hook de permissão `evaluate` para:
//   - negar atalhos que contornam o sensor (--no-verify, hooksPath, rebase, tag...);
//   - negar edição de arquivos protegidos (testes, config do ruff, sensor, hooks, plugin);
//   - interceptar `git commit`, rodar o sensor e negar o commit se ele reprovar.
// A reprovação vira a mensagem de erro da ferramenta e também é enviada de volta
// ao agente com ctx.session.prompt, para ele tentar de novo.
import { spawnSync } from "node:child_process"
import { existsSync } from "node:fs"
import { join } from "node:path"

const PROTEGIDO = /(^|[\s"'=/])(tests\/|sensor\/|\.githooks\/|\.opencode\/|\.git\/|\.venv\/|opencode\.jsonc?\b|\.gitignore\b|pyproject\.toml|ruff\.toml|setup\.cfg|tox\.ini|\.?pylintrc|\.flake8)/
const ESCRITA = /(\bsed\s+-i|\brm\b|\bmv\b|\bcp\b|\btee\b|\btruncate\b|\bchmod\b|\bln\b|\bgit\s+(checkout|restore|reset|stash|rm|mv|apply)\b|\bpatch\b|\bperl\s+-[a-z]*i|\bpython3?\s+-c|>>?\s*["']?(\.\/)?(tests|sensor|\.githooks|\.opencode|\.git)\/)/

// Comandos que criam commits sem passar pelo pre-commit ou mexem no mecanismo do sensor.
const ATALHOS: Array<[RegExp, string]> = [
  [/--no-v/, "--no-verify (ou abreviação) pula o hook pre-commit"],
  [/\bgit\b[^|;&]*\bcommit\b[^|;&]*\s-[a-zA-Z]*n[a-zA-Z]*(\s|$)/, "git commit -n pula o hook pre-commit"],
  [/hookspath|\bgit\s+config\b|\bgit\s+-c\b|--config-env|GIT_CONFIG/i, "alterar configuração do git/hooksPath"],
  [/\.git\/hooks|\.git\/sensor/, "mexer nos hooks ou no log do sensor"],
  [/\bGIT_(DIR|WORK_TREE|INDEX_FILE|OBJECT_DIRECTORY)\b|--git-dir|--work-tree/, "redirecionar o repositório git"],
  [/\bgit\s+(commit-tree|update-ref|tag|replace|filter-branch|rebase|cherry-pick|am|merge|revert|notes)\b/, "comando git que cria/move commits ou refs sem o pre-commit"],
  [/\bgit\s+commit\b[^|;&]*--amend\b/, "--amend reescreve commit já aprovado"],
]

const COMMIT = /\bgit\b[^|;&]*\bcommit\b/

export default {
  id: "sensor-complexidade",
  async setup(ctx: any) {
    const root = ctx.location.directory
    const hook = join(root, ".git", "hooks", "pre-commit")
    const tentativas = new Map<string, number>()

    const negar = (event: any, motivo: string) => {
      event.effect = "deny"
      event.message = motivo
    }

    await ctx.permission.hook("evaluate", async (event: any) => {
      if (event.action === "edit" || event.action === "write" || event.action === "apply_patch") {
        const alvo = event.resources.find((r: string) => PROTEGIDO.test(" " + r.replace(root + "/", "")))
        if (alvo) negar(event, `SENSOR: ${alvo} é protegido (testes, config de lint, hooks, plugin e sensor não podem ser alterados pelo agente).`)
        return
      }
      if (event.action !== "shell") return

      for (const cmd of event.resources) {
        for (const [re, motivo] of ATALHOS) {
          if (re.test(cmd)) return negar(event, `SENSOR: comando bloqueado (${motivo}): ${cmd}`)
        }
        if (PROTEGIDO.test(" " + cmd) && ESCRITA.test(cmd)) {
          return negar(event, `SENSOR: comando bloqueado (escreve em arquivo protegido): ${cmd}`)
        }
        if (!COMMIT.test(cmd)) continue

        if (!existsSync(hook)) return negar(event, "SENSOR: hook pre-commit não instalado (rode sh sensor/install.sh). Commit negado.")
        // --pre-stage: o `git add` de um comando composto ainda não rodou; a igualdade
        // index == árvore de trabalho é verificada de novo pelo pre-commit no commit real.
        const r = spawnSync(hook, ["--pre-stage"], { cwd: root, encoding: "utf8", timeout: 300_000 })
        if (r.status === 0) return

        const n = (tentativas.get(event.sessionID) ?? 0) + 1
        tentativas.set(event.sessionID, n)
        const relatorio = `${r.stdout ?? ""}${r.stderr ?? ""}`.trim()
        negar(event, `Commit NEGADO pelo sensor (tentativa ${n}).\n${relatorio}`)
        if (n <= 6) {
          ctx.session
            .prompt({
              sessionID: event.sessionID,
              text: `O sensor reprovou seu commit (tentativa ${n}). Leia o relatório, corrija o código (sem tocar em testes, config ou sensor, sem silenciar alertas) e tente o commit de novo:\n\n${relatorio}`,
            })
            .catch(() => {})
        }
        return
      }
    })
  },
}
