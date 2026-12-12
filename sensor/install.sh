#!/bin/sh
# Instala o hook pre-commit com o SHA do commit base (tag sensor-base) embutido.
# Rodar uma vez depois de clonar:  sh sensor/install.sh
set -e
ROOT=$(git rev-parse --show-toplevel)
BASE=$(git rev-parse sensor-base^{commit})
sed "s/__BASE__/$BASE/" "$ROOT/.githooks/pre-commit" > "$ROOT/.git/hooks/pre-commit"
chmod +x "$ROOT/.git/hooks/pre-commit"
git config --unset core.hooksPath 2>/dev/null || true
echo "hook instalado com base $BASE"
