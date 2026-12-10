# Feature database check

Send the non-zero MNIST image from `request.json` to `POST /v2/models/mnist-8/infer`. The response contains ten FP32 logits.

Change the feature in the PostgreSQL service, then repeat the exact same request:

```sql
UPDATE image_features SET value = 1 WHERE name = 'brightness';
UPDATE image_features SET value = 2 WHERE name = 'brightness';
```

The inference service reads the current value for each request and multiplies the input image by it before running the model. The checked example changed the logits (maximum absolute difference: 10.2556).
