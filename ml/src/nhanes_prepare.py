"""Подготовка данных NHANES 2007-2012: люди 40-79 лет, анкета и спирометрия.

Целевая метка (обструкция по критерию GOLD): FEV1/FVC < 0,70 после бронхолитика.
- Если пройден приемлемый тест после бронхолитика: метка по нему.
- Если бронхолитик не давали, а исходное отношение FEV1/FVC >= 0,70: метка 0 (после бронхолитика оно бы только выросло).
- Если исходное отношение < 0,70, а приемлемого теста после бронхолитика нет: метка неясна («ambiguous»). Таких людей
  не выбрасываем (среди них много больных), а при обучении берём с вероятностной меткой: доля, у которой обструкция сохраняется
  после бронхолитика, считается по людям, у которых были оба теста.
Приемлемым считается качество A, B или C по FEV1 и FVC (критерии ATS).

Запуск: .venv/bin/python src/nhanes_prepare.py
"""
import os
import numpy as np
import pandas as pd
import pyreadstat

ROOT = os.path.join(os.path.dirname(__file__), '..')
RAW = os.path.join(ROOT, 'data', 'raw', 'nhanes')
OUT = os.path.join(ROOT, 'data', 'processed')
CYCLES = {'E': '2007-2008', 'F': '2009-2010', 'G': '2011-2012'}
GOOD = {'A', 'B', 'C'}


def read(name, suf):
    df, _ = pyreadstat.read_xport(os.path.join(RAW, f'{name}_{suf}.xpt'))
    return df


def prepare_cycle(suf):
    demo = read('DEMO', suf)[['SEQN', 'RIAGENDR', 'RIDAGEYR']]
    spx = read('SPX', suf)
    smq = read('SMQ', suf)[['SEQN', 'SMQ020', 'SMD030', 'SMQ040', 'SMD055', 'SMD057', 'SMD650']]
    rdq = read('RDQ', suf)[['SEQN', 'RDQ031', 'RDQ050', 'RDQ070']]
    cdq = read('CDQ', suf)[['SEQN', 'CDQ010']]
    bmx = read('BMX', suf)[['SEQN', 'BMXBMI']]
    mcq = read('MCQ', suf)[['SEQN', 'MCQ010']]

    df = demo.merge(spx[['SEQN', 'SPXNFEV1', 'SPXNFVC', 'SPXNQFV1', 'SPXNQFVC', 'SPXBFEV1', 'SPXBFVC', 'SPXBQFV1', 'SPXBQFVC', 'SPDBRONC']], on='SEQN', how='inner')
    for other in (smq, rdq, cdq, bmx, mcq):
        df = df.merge(other, on='SEQN', how='left')
    df['cycle'] = CYCLES[suf]
    df = df[(df.RIDAGEYR >= 40) & (df.RIDAGEYR <= 79)].copy()

    # ---- метка по спирометрии ----
    pre_ok = df.SPXNQFV1.isin(GOOD) & df.SPXNQFVC.isin(GOOD)
    post_ok = df.SPXBQFV1.isin(GOOD) & df.SPXBQFVC.isin(GOOD)
    pre_ratio = df.SPXNFEV1 / df.SPXNFVC
    post_ratio = df.SPXBFEV1 / df.SPXBFVC
    y = pd.Series(np.nan, index=df.index)
    y[post_ok & (post_ratio < 0.70)] = 1
    y[post_ok & (post_ratio >= 0.70)] = 0
    y[~post_ok & pre_ok & (pre_ratio >= 0.70)] = 0
    df['obstruction'] = y
    df['ambiguous'] = ((~post_ok) & pre_ok & (pre_ratio < 0.70)).astype(int)
    df['post_ratio'] = post_ratio.where(post_ok)
    df['pre_ratio'] = pre_ratio.where(pre_ok)

    # ---- признаки анкеты ----
    df['age'] = df.RIDAGEYR
    df['male'] = (df.RIAGENDR == 1).astype(int)
    ever = df.SMQ020 == 1
    now = df.SMQ040.isin([1, 2])
    df['smoke_current'] = (ever & now).astype(int)
    df['smoke_former'] = (ever & ~now & (df.SMQ040 == 3)).astype(int)
    never = df.SMQ020 == 2
    df['smoke_known'] = (never | ever).astype(int)

    start = df.SMD030.where(df.SMD030 < 90)
    cpd_cur = df.SMD650.where(df.SMD650 < 200).fillna(df.SMD057.where(df.SMD057 < 200))
    cpd_for = df.SMD057.where(df.SMD057 < 200)
    last = df.SMD055.where(df.SMD055 < 90)
    years_cur = df.age - start
    years_for = last - start
    cpd = cpd_cur.where(df.smoke_current == 1, cpd_for)
    years = years_cur.where(df.smoke_current == 1, years_for)
    py = (years.clip(lower=0) * cpd / 20.0).clip(0, 100)
    df['pack_years'] = np.where(ever, py, 0.0)
    df['pack_years_imputed'] = ((df.smoke_current + df.smoke_former) > 0) & df.pack_years.isna()

    def yn(col):
        return df[col].map({1: 1, 2: 0})

    df['cough'] = yn('RDQ031')
    df['phlegm'] = yn('RDQ050')
    df['wheeze'] = yn('RDQ070')
    df['dyspnea'] = yn('CDQ010')
    df['asthma'] = yn('MCQ010')
    df['bmi'] = df.BMXBMI.clip(15, 50)
    keep = ['SEQN', 'cycle', 'age', 'male', 'smoke_current', 'smoke_former', 'smoke_known', 'pack_years', 'pack_years_imputed',
            'cough', 'phlegm', 'wheeze', 'dyspnea', 'asthma', 'bmi', 'obstruction', 'ambiguous', 'pre_ratio', 'post_ratio']
    return df[keep]


def main():
    os.makedirs(OUT, exist_ok=True)
    frames = [prepare_cycle(s) for s in CYCLES]
    raw = pd.concat(frames, ignore_index=True)
    n0 = len(raw)
    log = [f'Людей 40-79 лет с данными спирометрии: {n0}']
    df = raw[raw.obstruction.notna() | (raw.ambiguous == 1)].copy()
    log.append(f'С определённой или вероятностной меткой: {len(df)} (из них вероятностных: {int(df.ambiguous.sum())})')
    both = raw.dropna(subset=['pre_ratio', 'post_ratio'])
    both = both[both.pre_ratio < 0.70]
    p_keep = float((both.post_ratio < 0.70).mean())
    log.append(f'Среди людей с исходным отношением < 0,70 и тестом после бронхолитика обструкция сохранилась у {p_keep * 100:.1f}% (n={len(both)})')
    df = df[df.smoke_known == 1]
    log.append(f'С известным статусом курения: {len(df)}')
    sym = ['cough', 'phlegm', 'wheeze', 'dyspnea', 'asthma']
    df = df.dropna(subset=sym)
    log.append(f'С ответами на все вопросы о симптомах: {len(df)}')
    # стаж курения: у курящих без данных заполняем медианой по группе (курит сейчас / бросил)
    for col in ('smoke_current', 'smoke_former'):
        sel = (df[col] == 1)
        med = df.loc[sel & df.pack_years.notna(), 'pack_years'].median()
        df.loc[sel & df.pack_years.isna(), 'pack_years'] = med
    # оставшиеся пропуски (курили, но статус «сейчас/раньше» неизвестен): медиана среди курящих
    smokers_med = df.loc[(df.smoke_current + df.smoke_former) > 0, 'pack_years'].median()
    df['pack_years'] = df.pack_years.fillna(smokers_med)
    df['bmi'] = df.bmi.fillna(df.bmi.median())
    log.append(f'Пропущен стаж курения у {int(df.pack_years_imputed.sum())} курящих: заполнено медианой группы')
    df['y_soft'] = np.where(df.ambiguous == 1, p_keep, df.obstruction)
    log.append(f'Обструкция (с учётом вероятностных меток): {df.y_soft.mean() * 100:.1f}%; только по определённым меткам: {df.obstruction.mean() * 100:.1f}%')
    for c, g in df.groupby('cycle'):
        log.append(f'  {c}: n={len(g)}, обструкция {g.y_soft.mean() * 100:.1f}%')
    df.to_csv(os.path.join(OUT, 'nhanes_40_79.csv'), index=False)
    with open(os.path.join(OUT, 'nhanes_prepare_log.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(log) + '\n')
    print('\n'.join(log))


if __name__ == '__main__':
    main()
