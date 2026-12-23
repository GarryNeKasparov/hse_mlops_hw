# Проверка релиза v2, 22 декабря 2026

## Поставка

Релиз v2 соответствует коммиту `1872952b83b2e9d15069b0adad77be37620748de`.

| Tag | Linux/amd64, compressed layer bytes | OCI index digest | Model version |
|---|---:|---|---|
| v1 | 83,888,038 | `sha256:35030852276d40d483e936085badc92ab0dc58d8aec749a5973b56b07f5ed132` | v1 |
| v2 | 83,949,888 | `sha256:33f9a04e7616bdc46ab779b7365e7076d10e8e8e6da80eed2bd7bd8163f064b1` | v2 |

В обоих OCI-index доступны SPDX SBOM (120 записей пакетов) и provenance attestation. В SBOM v2 подтверждены NumPy 2.5.5, psycopg 3.2.10 и psycopg-binary 3.2.10. Размер слоёв меньше 1 ГБ.

Релизные ссылки: [check.yaml v2](https://github.com/GarryNeKasparov/hse_mlops_hw/blob/v2/check.yaml), [GHCR](https://github.com/GarryNeKasparov/hse_mlops_hw/pkgs/container/hse_mlops_hw), [публикация v2](https://github.com/GarryNeKasparov/hse_mlops_hw/actions/runs/51095703788), [успешная сборка main](https://github.com/GarryNeKasparov/hse_mlops_hw/actions/runs/51098258061), [успешная повторная проверка v2](https://github.com/GarryNeKasparov/hse_mlops_hw/actions/runs/51098257298), [артефакт проверки](https://github.com/GarryNeKasparov/hse_mlops_hw/actions/runs/51098257298/artifacts/17562949175).

## Тесты

Локальные тесты:

```sh
RELEASE_VERSION=v2 python -m unittest discover -s tests -v
```

31 локальный тест и два интеграционных теста в kind прошли. HTTP fuzzing охватил 120 некорректных запросов по восьми категориям (идентификатор, параметры, выходы, shape, элементы тензора, имя, корень JSON, длина данных). Все 120 вернули 400 с полем `error`, следующий валидный запрос вернул 200 с десятью logits. Регрессионные тесты включают генератор из 105 некорректных запросов и проверку изменения logits при двух значениях признака.

Нагрузочное измерение локального Uvicorn, 100/100 и 400/400 успешных запросов без ошибок, приведено с сырыми данными в [нагрузочном отчёте](load-test.md). Численные результаты признаков находятся в [примере БД](../examples/feature-database.md).

## Проверка опубликованной версии

Успешный CI-прогон от 22 декабря проверил автономный контейнер v2, ограниченный 1 CPU и 2 GiB, и kind с 2 CPU / 4 GiB.

| Сценарий | Результат |
|---|---|
| Standalone, 100 последовательных HTTP-запросов | 100/100, P95 4.78 мс |
| Standalone, 400 запросов / 8 клиентов | 400/400, P95 44.62 мс |
| Две Ready реплики, Job, общая модель на PVC | Успех |
| ConfigMap, метаданные и inference из отдельного Pod | Успех |
| Удаление Pod и повторное использование модели | Успех, хеш совпал, Job UID сохранился |
| Port-forward, восстановление и сохранность PostgreSQL | 3 теста DB suite прошли, включая 2 интеграционных |
| Rollout и rollback | v1 → v2 → v1, затем v2 восстановлен |
| HPA, 16 клиентов, 90 секунд | 21,672/21,672 запросов, P95 127.95 мс, 240.67 запросов/с |
| Масштабирование | 2 → 3 → 2 Ready реплики, 210% CPU при росте |
| Изменение реального признака | max absolute logit difference = 10.255628 |

Полные наблюдения и ссылки на доказательства доступны в [отчёте Kubernetes](kubernetes.md). Выбранные исходные данные сохранены в [evidence-v2](evidence-v2/).
