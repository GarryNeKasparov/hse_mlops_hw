# ДЗ1 — MNIST inference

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
docker build --build-arg APP_VERSION=hw1 -t inference:hw1 .
docker run --rm -p 8000:8000 inference:hw1
```

Модель включена в самостоятельный образ; её SHA256 проверяется при сборке. Workflow `.github/workflows/publish.yml` публикует образы в GHCR при push в `hw1` или ручном запуске. Публичный образ первой работы имеет тег `hw1`.

Опубликованные версии можно запустить без сборки: `docker run --rm -p 8000:8000 ghcr.io/garrynekasparov/hse_mlops_hw:hw1`.

NumPy используется как численный backend ONNX ReferenceEvaluator. SBOM публикуется вместе с образом. Согласование NumPy с преподавателем остаётся внешним требованием курса.

## Тестирование

```sh
pip install -r requirements-test.txt
python -m unittest discover -s tests -v
python load_test.py --clients 8 --requests 400 --expect-version hw1
```

[Нагрузочный отчёт](reports/load-test.md) и исходные измерения приложены. CI выполняет HTTP-проверку публичного образа и сохраняет измерения в артефакте `hw1-verification`. Комплект автоматической проверки — `check.yaml` и `request.json`. Решение ДЗ2 находится в ветке `hw2`.
