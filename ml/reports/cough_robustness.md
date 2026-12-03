# Устойчивость детектора кашля к условиям записи

*Создан `ml/src/cough_robustness.py`. Coswara, test-участники (100 человек, 298 записей). Доля записей, где найден хотя бы один кашель. Для кашля это чувствительность, для речи и дыхания — ложные срабатывания. Через тот же `audio.analyze()`, что и сервер.*

| Условие | Модель | Кашель найден (чувств.) | Речь: ложно | Дыхание: ложно |
|---|---|---|---|---|
| исходная запись | cough_detector.joblib | 96% | 61% | 26% |
| исходная запись | lr_feats.joblib | 94% | 10% | 10% |
| исходная запись | hgb_v2_proxy_cos.joblib | 94% | 8% | 7% |
| исходная запись | panns_zero | 92% | 0% | 5% |
| усиление ×0.05 | cough_detector.joblib | 20% | 0% | 0% |
| усиление ×0.05 | lr_feats.joblib | 19% | 1% | 1% |
| усиление ×0.05 | hgb_v2_proxy_cos.joblib | 94% | 7% | 4% |
| усиление ×0.05 | panns_zero | 88% | 0% | 1% |
| усиление ×0.2 | cough_detector.joblib | 79% | 6% | 4% |
| усиление ×0.2 | lr_feats.joblib | 73% | 1% | 4% |
| усиление ×0.2 | hgb_v2_proxy_cos.joblib | 94% | 8% | 4% |
| усиление ×0.2 | panns_zero | 90% | 0% | 1% |
| усиление ×3.0 | cough_detector.joblib | 96% | 81% | 46% |
| усиление ×3.0 | lr_feats.joblib | 97% | 41% | 22% |
| усиление ×3.0 | hgb_v2_proxy_cos.joblib | 96% | 26% | 11% |
| усиление ×3.0 | panns_zero | 90% | 0% | 9% |
| шум «белый», SNR 20 дБ | cough_detector.joblib | 74% | 14% | 15% |
| шум «белый», SNR 20 дБ | lr_feats.joblib | 77% | 1% | 4% |
| шум «белый», SNR 20 дБ | hgb_v2_proxy_cos.joblib | 20% | 0% | 0% |
| шум «белый», SNR 20 дБ | panns_zero | 93% | 0% | 10% |
| шум «белый», SNR 10 дБ | cough_detector.joblib | 53% | 2% | 8% |
| шум «белый», SNR 10 дБ | lr_feats.joblib | 59% | 2% | 1% |
| шум «белый», SNR 10 дБ | hgb_v2_proxy_cos.joblib | 0% | 0% | 0% |
| шум «белый», SNR 10 дБ | panns_zero | 85% | 0% | 5% |
| шум «белый», SNR 5 дБ | cough_detector.joblib | 31% | 1% | 3% |
| шум «белый», SNR 5 дБ | lr_feats.joblib | 31% | 2% | 1% |
| шум «белый», SNR 5 дБ | hgb_v2_proxy_cos.joblib | 0% | 0% | 0% |
| шум «белый», SNR 5 дБ | panns_zero | 74% | 0% | 3% |
| шум «дождь», SNR 20 дБ | cough_detector.joblib | 78% | 17% | 17% |
| шум «дождь», SNR 20 дБ | lr_feats.joblib | 76% | 1% | 6% |
| шум «дождь», SNR 20 дБ | hgb_v2_proxy_cos.joblib | 28% | 0% | 0% |
| шум «дождь», SNR 20 дБ | panns_zero | 93% | 0% | 5% |
| шум «дождь», SNR 10 дБ | cough_detector.joblib | 44% | 1% | 11% |
| шум «дождь», SNR 10 дБ | lr_feats.joblib | 52% | 3% | 2% |
| шум «дождь», SNR 10 дБ | hgb_v2_proxy_cos.joblib | 0% | 0% | 0% |
| шум «дождь», SNR 10 дБ | panns_zero | 80% | 0% | 2% |
| шум «дождь», SNR 5 дБ | cough_detector.joblib | 15% | 0% | 3% |
| шум «дождь», SNR 5 дБ | lr_feats.joblib | 29% | 3% | 2% |
| шум «дождь», SNR 5 дБ | hgb_v2_proxy_cos.joblib | 0% | 0% | 0% |
| шум «дождь», SNR 5 дБ | panns_zero | 63% | 0% | 1% |
| шум «пылесос», SNR 20 дБ | cough_detector.joblib | 75% | 14% | 17% |
| шум «пылесос», SNR 20 дБ | lr_feats.joblib | 89% | 1% | 6% |
| шум «пылесос», SNR 20 дБ | hgb_v2_proxy_cos.joblib | 40% | 0% | 0% |
| шум «пылесос», SNR 20 дБ | panns_zero | 93% | 0% | 7% |
| шум «пылесос», SNR 10 дБ | cough_detector.joblib | 51% | 9% | 15% |
| шум «пылесос», SNR 10 дБ | lr_feats.joblib | 83% | 6% | 6% |
| шум «пылесос», SNR 10 дБ | hgb_v2_proxy_cos.joblib | 2% | 0% | 0% |
| шум «пылесос», SNR 10 дБ | panns_zero | 82% | 0% | 4% |
| шум «пылесос», SNR 5 дБ | cough_detector.joblib | 31% | 5% | 7% |
| шум «пылесос», SNR 5 дБ | lr_feats.joblib | 74% | 5% | 7% |
| шум «пылесос», SNR 5 дБ | hgb_v2_proxy_cos.joblib | 0% | 0% | 0% |
| шум «пылесос», SNR 5 дБ | panns_zero | 72% | 0% | 4% |
| шум «клавиатура», SNR 20 дБ | cough_detector.joblib | 89% | 52% | 23% |
| шум «клавиатура», SNR 20 дБ | lr_feats.joblib | 86% | 3% | 6% |
| шум «клавиатура», SNR 20 дБ | hgb_v2_proxy_cos.joblib | 78% | 1% | 3% |
| шум «клавиатура», SNR 20 дБ | panns_zero | 87% | 0% | 2% |
| шум «клавиатура», SNR 10 дБ | cough_detector.joblib | 81% | 51% | 22% |
| шум «клавиатура», SNR 10 дБ | lr_feats.joblib | 80% | 18% | 10% |
| шум «клавиатура», SNR 10 дБ | hgb_v2_proxy_cos.joblib | 64% | 6% | 6% |
| шум «клавиатура», SNR 10 дБ | panns_zero | 71% | 0% | 1% |
| шум «клавиатура», SNR 5 дБ | cough_detector.joblib | 62% | 46% | 17% |
| шум «клавиатура», SNR 5 дБ | lr_feats.joblib | 65% | 35% | 17% |
| шум «клавиатура», SNR 5 дБ | hgb_v2_proxy_cos.joblib | 37% | 8% | 3% |
| шум «клавиатура», SNR 5 дБ | panns_zero | 49% | 0% | 1% |
| только первые 2 с | cough_detector.joblib | 81% | 28% | 17% |
| только первые 2 с | lr_feats.joblib | 81% | 6% | 4% |
| только первые 2 с | hgb_v2_proxy_cos.joblib | 79% | 1% | 2% |
| только первые 2 с | panns_zero | 63% | 0% | 2% |
| только первые 4 с | cough_detector.joblib | 94% | 39% | 19% |
| только первые 4 с | lr_feats.joblib | 92% | 8% | 6% |
| только первые 4 с | hgb_v2_proxy_cos.joblib | 92% | 1% | 3% |
| только первые 4 с | panns_zero | 87% | 0% | 4% |
