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
| `REDIS_HOST` | Хост Redis, опционально |
| `REDIS_PASSWORD` | Пароль Redis из Secret |

## Kubernetes

Манифесты в `k8s/` предназначены для HW2. Deployment (2–3 реплики), ClusterIP Service, HPA по CPU, Job для загрузки ONNX-модели на общий PVC и Redis с отдельным PVC. Требуется динамический provisioner ReadWriteOnce и metrics-server. Проверка рассчитана на размещение реплик с общим томом на одном узле. Secret содержит учебный пароль Redis, который при самостоятельном развёртывании следует заменить.

Образы `v4` и `v5` нужны для проверки обновления и отката. Для локального прогона в существующем kind-кластере их можно собрать и загрузить без публикации:

```sh
for version in v4 v5; do
  image=ghcr.io/garrynekasparov/hse_mlops_hw:$version
  docker build --build-arg APP_VERSION=$version -t "$image" .
  .local/bin/kind load docker-image "$image" --name mlops
done
install -m 700 docs/hw2-linux-amd64 /tmp/mlops-hw2-checker
/tmp/mlops-hw2-checker -manifests -no-upload
```

### kind

Для воспроизведения ранее выполненных проверок PostgreSQL используется отдельный overlay в `deploy/local/`.

```sh
scripts/local-k8s.sh up
scripts/local-k8s.sh status
kubectl --context kind-mlops port-forward service/inference 8000:8000
```

Удаление кластера и локальных томов — `scripts/local-k8s.sh down`.

## CI/CD

GitHub Actions публикует контейнеры в [GHCR](https://github.com/GarryNeKasparov/hse_mlops_hw/pkgs/container/hse_mlops_hw) для `linux/amd64` и `linux/arm64`. Сборка включает проверку SHA256 модели и SBOM. Инференс проверяется на нативных раннерах обеих архитектур.

На каждом пуше в `main` и на тегах `v*` задача `verify-redis` разворачивает [манифест HW2](k8s/inference.yaml) в отдельном kind-кластере с образом текущей сборки. Тест берёт запрос, команду Redis и ожидаемые векторы из [check.yaml](check.yaml), проверяет ссылки на Secret и сравнивает выход модели до и после изменения яркости. Для повторной проверки опубликованной версии выполните `gh workflow run publish.yml --ref main -f verify_version=v5`. Проверки PostgreSQL выполняются отдельно в `verify-release`.

## Тесты

```sh
pip install -r requirements-test.txt
RELEASE_VERSION=v4 python -m unittest discover -s tests -v
```

- [Нагрузочное тестирование](reports/load-test.md)
- [Проверка Kubernetes](reports/kubernetes.md)
- [Пример работы с PostgreSQL](examples/feature-database.md)
