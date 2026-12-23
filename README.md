# MNIST inference

HTTP-сервис на FastAPI для модели [onnxmodelzoo/mnist-8](https://huggingface.co/onnxmodelzoo/mnist-8). Инференс выполняется через ONNX ReferenceEvaluator, API реализует Open Inference Protocol v2.

| Тензор | Имя | Тип | Форма |
|---|---|---|---|
| Вход | `Input3` | FP32 | `[1, 1, 28, 28]` |
| Выход | `Plus214_Output_0` | FP32 | `[1, 10]` |

## Запуск

### Docker

```sh
docker run --rm -p 8000:8000 ghcr.io/garrynekasparov/hse_mlops_hw:v3
```

Сборка из исходников:

```sh
docker build --build-arg APP_VERSION=local -t inference:local .
docker run --rm -p 8000:8000 inference:local
```

### Python

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --host 127.0.0.1 --port 8000
```

## API

```sh
curl -s http://127.0.0.1:8000/v2/models/mnist-8/infer \
  -H 'Content-Type: application/json' --data @request.json
```

| Метод | Путь |
|---|---|
| GET | `/v2` |
| GET | `/v2/health/live` |
| GET | `/v2/health/ready` |
| GET | `/v2/models/{model_name}` |
| GET | `/v2/models/{model_name}/ready` |
| POST | `/v2/models/{model_name}/infer` |

Эндпоинты модели также доступны с сегментом `/versions/{model_version}`. Инференс поддерживает плоские и вложенные тензоры, идентификатор запроса и выбор выходов. Максимальный размер POST-запроса — 64 КиБ.

## Конфигурация

| Переменная | Значение по умолчанию |
|---|---|
| `MODEL_NAME` | `mnist-8` |
| `MODEL_PATH` | `model.onnx` |
| `MODEL_VERSION` | `1` (в образе задаётся через `APP_VERSION`) |
| `DATABASE_URL` | PostgreSQL DSN, опционально |

## Kubernetes

Deployment (2–3 реплики), ClusterIP Service, HPA по CPU, Job для загрузки ONNX-модели на общий PVC и PostgreSQL с отдельным PVC. Требуется хранилище с поддержкой ReadWriteMany и ReadWriteOnce, а также metrics-server.

Secret `inference-db` содержит `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` и `DATABASE_URL`.

```sh
kubectl -n <namespace> create secret generic inference-db --from-env-file=inference-db.env
kubectl apply -k k8s/ -n <namespace>
kubectl -n <namespace> wait --for=condition=complete job/model-download --timeout=180s
kubectl -n <namespace> rollout status deployment/inference --timeout=180s
kubectl -n <namespace> port-forward service/inference 8000:8000
```

### kind

```sh
scripts/local-k8s.sh up
scripts/local-k8s.sh status
kubectl --context kind-mlops port-forward service/inference 8000:8000
```

Удаление кластера и локальных томов — `scripts/local-k8s.sh down`.

## CI/CD

GitHub Actions публикует контейнеры в [GHCR](https://github.com/GarryNeKasparov/hse_mlops_hw/pkgs/container/hse_mlops_hw) для `linux/amd64` и `linux/arm64`. Сборка включает проверку SHA256 модели и SBOM. Инференс проверяется на нативных раннерах обеих архитектур.

## Тесты

```sh
pip install -r requirements-test.txt
RELEASE_VERSION=v3 python -m unittest discover -s tests -v
```

- [Нагрузочное тестирование](reports/load-test.md)
- [Проверка Kubernetes](reports/kubernetes.md)
- [Пример работы с PostgreSQL](examples/feature-database.md)
