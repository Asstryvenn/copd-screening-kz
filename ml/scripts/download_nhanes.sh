#!/usr/bin/env bash
# Скачивает файлы NHANES 2007-2012 (CDC, общедоступные данные) в ml/data/raw/nhanes
set -euo pipefail
cd "$(dirname "$0")/../data/raw/nhanes"
BASE="https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public"
declare -a CYCLES=("2007:E" "2009:F" "2011:G")
for c in "${CYCLES[@]}"; do
  year="${c%%:*}"; sfx="${c##*:}"
  for name in DEMO SPX SMQ RDQ CDQ BMX MCQ; do
    f="${name}_${sfx}.xpt"
    if [ ! -s "$f" ]; then
      echo "Скачиваю $f"
      curl -fsSL --retry 3 -o "$f" "$BASE/$year/DataFiles/$f"
    fi
  done
done
ls -la
