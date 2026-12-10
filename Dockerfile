FROM python:3.12-slim
LABEL org.opencontainers.image.source="https://github.com/GarryNeKasparov/hse_mlops_hw"
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OMP_NUM_THREADS=1
ARG APP_VERSION=dev
ENV MODEL_VERSION=$APP_VERSION
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py model.onnx model.sha256 ./
RUN sha256sum --check model.sha256
USER 10001
EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
