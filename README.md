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

## Docker

```sh
docker build --build-arg APP_VERSION=v1 -t inference:v1 .
docker run --rm -p 8000:8000 inference:v1
```

Модель включена в самостоятельный образ; её SHA256 проверяется при сборке. Workflow `.github/workflows/publish.yml` публикует образы в GHCR при push в `main`, теге `v*` или ручном запуске. Для Kubernetes используется фиксированный образ `ghcr.io/garrynekasparov/hse_mlops_hw:v1`.

## Kubernetes

```sh
kubectl apply -k k8s/
kubectl -n <namespace> port-forward service/inference 8000:8000
```

Манифесты создают PostgreSQL для настройки преобразования входных изображений, PVC, Job, Deployment из двух реплик, ClusterIP Service и HPA от 2 до 3 реплик. Кластер должен поддерживать PVC `ReadWriteMany` и иметь metrics-server для HPA. `inference-db` использует пример credentials из Secret; замените их для собственного окружения.

Job копирует проверенную модель из образа на PVC, а контейнеры сервиса монтируют PVC только для чтения. При повторном применении после смены тега завершённую Job нужно удалить, чтобы Kubernetes создал её заново:

```sh
kubectl delete job model-download
kubectl apply -k k8s/
```

Пример запроса находится в `request.json`. Измерения нагрузки и пример изменения входных признаков описаны в `reports/load-test.md` и `examples/feature-database.md`.

## Локальный Kubernetes

Для локального прогона используется одноузловый kind-кластер. Скрипт собирает образ с лимитом BuildKit 0.5 CPU / 2 ГБ, ограничивает node-контейнер 2 CPU / 4 ГБ, загружает образ и применяет локальный overlay с hostPath PV и metrics-server:

```sh
scripts/local-k8s.sh up
scripts/local-k8s.sh status
kubectl --context kind-mlops port-forward service/inference 8000:8000
```

Кластер можно удалить вместе с локальным PV командой `scripts/local-k8s.sh down`. Для постоянного окружения применяйте production-манифесты `kubectl apply -k k8s/`, а не локальный overlay.
