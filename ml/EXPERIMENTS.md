# Как воспроизвести эксперименты ML

Всё запускается из папки `ml/`. Данные (≈ 12 ГБ) и веса в Git не входят: папка `ml/data/` в `.gitignore`.
В Git лежат только код, конфигурация, списки разбиения (`ml/splits/`, публичные ID наборов) и отчёты.

## 0. Окружение

Проверено: Linux, Python 3.13, 4 CPU, 15 ГБ памяти, без GPU (3 декабря 2026).

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-ml.txt           # numpy, scipy, pandas, scikit-learn 1.6.1, soundfile, pyreadstat, joblib
.venv/bin/pip install torch --index-url https://download.pytorch.org/whl/cpu   # только для PANNs
.venv/bin/pip install panns_inference torchlibrosa      # только для PANNs
# системные: ffmpeg; для распаковки Cough-COPD — 7z с RAR-плагином (apt: 7zip 7zip-rar)
```

## 1. Данные (версии зафиксированы в `data_manifest.json`)

```bash
bash scripts/download_nhanes.sh                                                       # NHANES 2007–2012, 21 файл CDC
python3 scripts/download_parallel.py "https://zenodo.org/api/records/7024894/files/public_dataset_v3.zip/content" data/raw/coughvid/public_dataset_v3.zip 16
md5sum data/raw/coughvid/public_dataset_v3.zip                                       # 7c6cdf184748a2600538c331ba0ba718
python3 scripts/download_coswara.py                                                   # 6 партий Coswara (802 участника, ~5 ГБ)
python3 scripts/download_parallel.py "https://zenodo.org/api/records/7562332/files/public_dataset.zip/content" data/raw/epfl_cough/public_dataset.zip 8
(cd data/raw/epfl_cough && unzip -q public_dataset.zip)
python3 scripts/download_parallel.py "https://zenodo.org/api/records/14881818/files/Cough-COPD(CC).rar/content" "data/raw/cough_copd/Cough-COPD(CC).rar" 8
(cd data/raw/cough_copd && 7z x -oextracted "Cough-COPD(CC).rar")                     # md5 архива 63094082465da311b478951fdf882853
python3 scripts/download_esc50_subset.py                                              # 18 классов ESC-50 (CC BY-NC: только проверка)
python3 scripts/download_parallel.py "https://zenodo.org/api/records/3987831/files/Cnn14_16k_mAP=0.438.pth/content" "data/models/Cnn14_16k_mAP=0.438.pth" 8   # md5 362fc5ff18f1d6ad2f6d464b45893f2c
```

## 2. Модель риска по анкете (задача C)

```bash
.venv/bin/python src/nhanes_prepare.py
.venv/bin/python -W ignore src/train_risk.py      # пересоздаёт models/risk_model.json и reports/risk_model_report.md
.venv/bin/python -W ignore src/risk_audit.py      # reports/risk_audit.md: калибровка, подгруппы, варианты (≈ 6 мин)
```

Повтор 3 декабря: коэффициенты совпали с файлом в репозитории до 1e-15, AUC 0,790 тот же.
Пороги зон сдвигаются в 3-м знаке (0,0644 → 0,0634) из-за неустойчивой сортировки при равных значениях в `wquant`;
файл модели в приложении не меняли.

## 3. Детектор кашля (задачи A и B)

```bash
.venv/bin/python src/cough_prepare.py        # COUGHVID → события и признаки v1 и v2 (≈ 60 мин на 3 процессах)
.venv/bin/python src/cough_external.py       # Coswara, Cough-COPD, ESC-50, EPFL (≈ 45 мин)
.venv/bin/python src/cough_panns.py          # эмбеддинги PANNs CNN14 (долго на CPU)
.venv/bin/python -W ignore src/cough_experiments.py   # reports/cough_experiments.md и .json, splits/*.csv
OMP_NUM_THREADS=1 ROBUST_N=100 .venv/bin/python src/cough_robustness.py ../app/server/cough_detector.joblib data/processed/models/lr_feats.joblib data/processed/models/hgb_v2_proxy_cos.joblib panns_zero
```

`OMP_NUM_THREADS=1` обязателен для проверки устойчивости: без него бустинг sklearn делит ядра с другими процессами и замедляется в сотни раз (проверено).

Seed, доли разбиения, параметры моделей и правило порога: `configs/cough_experiments.json`.
Неизменяемый test: `splits/coughvid_gold.csv` (split = test) и `splits/coswara_participants.csv` (split = test);
Cough-COPD, ESC-50 и EPFL целиком — только test. Скрипт проверяет, что ни один участник Coswara не попал в две части.

`train_cough.py` (старая схема) оставлен для истории: в нём половина золота выбиралась в порядке завершения
процессов, поэтому разбиение не воспроизводилось от запуска к запуску (исправлено сортировкой в `cough_prepare.py`).

## 4. Выпуск модели в приложение (только после проверки)

Сервер закрепляет numpy 1.26.4, поэтому файл модели собирается в таком же окружении:

```bash
/tmp/venv_app/bin/python src/export_cough_model.py lr_feats      # см. описание в начале скрипта
cp data/processed/models/release_<кандидат>.joblib ../app/server/cough_detector.joblib
cd .. && ml/.venv/bin/python -m pytest app/tests -q
```
Откат: `git checkout <коммит> -- app/server/cough_detector.joblib` (старый файл без `feature_version` работает как раньше).
