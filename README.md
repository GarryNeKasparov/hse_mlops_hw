# MNIST inference

HTTP-сервис на FastAPI исполняет ONNX-модель `onnxmodelzoo/mnist-8` через ONNX ReferenceEvaluator и предоставляет Open Inference Protocol API. Внешний вход: `Input3`, FP32 `[1, 1, 28, 28]`; выход: `Plus214_Output_0`, FP32 `[1, 10]`.

## Локальный запуск

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --host 127.0.0.1 --port 8000
```

Запрос из `request.json` можно отправить так:

```sh
curl -s http://127.0.0.1:8000/v2/models/mnist-8/infer \
  -H 'Content-Type: application/json' --data @request.json
```

Метаданные доступны по `/v2` и `/v2/models/{model_name}`. Инференс принимает запросы на `/v2/models/{model_name}/infer` и `/v2/models/{model_name}/versions/{model_version}/infer`. Версия образа задаётся при сборке аргументом `APP_VERSION` и возвращается в метаданных.

API проверяет типы и форму входа, поддерживает плоское и вложенное представление тензора, идентификатор запроса и выбор выходов. Ошибки возвращаются в формате OIP с полем `error`. Для слишком большого тела запроса возвращается HTTP 413.

## Docker

```sh
docker build --build-arg APP_VERSION=v1 -t inference:v1 .
docker run --rm -p 8000:8000 inference:v1
```

Модель включена в самостоятельный образ; её SHA256 проверяется при сборке. Workflow `.github/workflows/publish.yml` публикует образы в GHCR при push в `main`, теге `v*` или ручном запуске. Для Kubernetes используется фиксированный образ `ghcr.io/garrynekasparov/hse_mlops_hw:v3`.

Новые сборки публикуются единым OCI-индексом для `linux/amd64` и `linux/arm64`. CI запускает образ по digest на обеих архитектурах (ARM64 через QEMU) и проверяет готовность, метаданные и реальный инференс. Ранее опубликованные v1 и v2 доступны для AMD64.

Опубликованные версии можно запустить без сборки: `docker run --rm -p 8000:8000 ghcr.io/garrynekasparov/hse_mlops_hw:v3`.

NumPy используется как численный backend ONNX ReferenceEvaluator, а psycopg — для бонусной интеграции с PostgreSQL. SBOM публикуется вместе с образом. Согласование этих зависимостей с преподавателем является внешним требованием курса, подтверждение в репозитории отсутствует.

## Kubernetes

Манифесты создают PostgreSQL для настройки преобразования входных изображений, отдельные PVC для базы и модели, Job, Deployment из двух реплик, ClusterIP Service и HPA от 2 до 3 реплик. До применения production-манифестов создайте в целевом namespace Secret `inference-db` с ключами `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` и `DATABASE_URL`. Используйте значения из внешнего менеджера секретов; не храните Secret или файл с credentials в Git. Например, его можно создать из защищённого env-файла с этими четырьмя ключами:

```sh
kubectl -n <namespace> create secret generic inference-db --from-env-file=/secure/path/inference-db.env
kubectl apply -k k8s/ -n <namespace>
kubectl -n <namespace> wait --for=condition=complete job/model-download --timeout=180s
kubectl -n <namespace> rollout status deployment/inference --timeout=180s
kubectl -n <namespace> port-forward service/inference 8000:8000
```

PostgreSQL сохраняет данные в отдельном `ReadWriteOnce` PVC. Модель использует `ReadWriteMany`, поэтому production-кластер должен поддерживать этот режим и иметь metrics-server для HPA.

Job копирует проверенную модель во временный файл на PVC и атомарно переименовывает его после успешного копирования; контейнеры сервиса монтируют PVC только для чтения. При обновлении модели пересоздайте Job, дождитесь её завершения и перезапустите Deployment, чтобы процессы перечитали файл:

```sh
kubectl delete job model-download
kubectl apply -k k8s/
kubectl wait --for=condition=complete job/model-download
kubectl rollout restart deployment/inference
kubectl rollout status deployment/inference
```

Пример запроса находится в `request.json`. Измерения нагрузки и пример изменения входных признаков описаны в `reports/load-test.md` и `examples/feature-database.md`.

## Локальный Kubernetes

Для локального прогона используется одноузловый kind-кластер. Скрипт собирает образ с лимитом BuildKit 0.5 CPU / 2 ГБ, ограничивает node-контейнер 2 CPU / 4 ГБ, загружает образ, один раз генерирует случайный пароль для локальной БД (повторные запуски сохраняют Secret) и применяет локальный overlay с отдельными статическими hostPath PV для модели и БД. PVC явно привязаны к этим PV:

```sh
scripts/local-k8s.sh up
scripts/local-k8s.sh status
kubectl --context kind-mlops port-forward service/inference 8000:8000
```

Кластер можно удалить вместе с локальным PV командой `scripts/local-k8s.sh down`. Для постоянного окружения применяйте production-манифесты `kubectl apply -k k8s/`, а не локальный overlay.

## Проверки и отчёты

```sh
pip install -r requirements-test.txt
RELEASE_VERSION=v3 python -m unittest discover -s tests -v
```

Для проверки именно публичных образов в одноразовом kind-кластере используйте [сценарий Kubernetes](reports/kubernetes.md). При выпуске versioned-тега CI выполняет сценарий автоматически и сохраняет артефакт `release-verification` с полной диагностикой. [Нагрузочный отчёт](reports/load-test.md) содержит сырые измерения и команды повторения, а [пример БД](examples/feature-database.md) содержит значения logits. Итоговые результаты проверки v2 собраны в [повторном аудите](reports/audit-v2.md).

Файл `check.yaml` и `request.json` включены в комплект сдачи. Схема `check.yaml` взята из локальной спецификации, официальная схема проверяющей системы в предоставленных материалах отсутствует.
