# API Set-up

This first step focuses on the prediction API. The service returns taxi ride duration predictions and forwards the same request, plus the prediction, to the monitoring service.

The important design idea is separation of concerns:

- The API owns request validation and prediction.
- MLflow owns model loading.
- Evidently owns monitoring calculations.
- Prometheus and Grafana consume the exported metrics later.

## Request flow

```mermaid
sequenceDiagram
    participant Client
    participant API as FastAPI model service
    participant MLflow
    participant Evidently

    Client->>API: POST /predict
    API->>MLflow: Load green-taxi-ride-duration@production
    MLflow-->>API: Model object
    API-->>Client: Prediction response
    API->>Evidently: Payload + prediction
    Evidently-->>API: Buffered or ok
```

## Request schema

The API expects one taxi ride per request:

```python
class TaxiRide(BaseModel):
    PULocationID: int
    DOLocationID: int
    trip_distance: float
    passenger_count: int
    fare_amount: float
    total_amount: float
```

The response uses the same fields and adds `prediction`:

```python
class TaxiRidePrediction(TaxiRide):
    prediction: float
```

The live monitoring row contains the input features and the model output, while the reference dataset also includes the historical `duration` target.

## Model loading

The model-loading code lives in [`webservice/predict.py`](webservice/predict.py). It expects `MLFLOW_TRACKING_URI` and loads a registered model named `green-taxi-ride-duration` with the `production` alias:

```python
@lru_cache(maxsize=1)
def load_model(model_name):
    alias = "production"
    model_uri = f"models:/{model_name}@{alias}"
    model = mlflow.pyfunc.load_model(model_uri)
    return model


def predict(model_name, data):
    load_dotenv()
    MLFLOW_TRACKING_URI = os.getenv("MLFLOW_TRACKING_URI")
    if not MLFLOW_TRACKING_URI:
        raise RuntimeError("MLFLOW_TRACKING_URI is not set.")

    mlflow.set_tracking_uri(MLFLOW_TRACKING_URI)
    model_input = pd.DataFrame([data.model_dump()])
    model = load_model(model_name)
    prediction = model.predict(model_input)
    return float(prediction[0])
```

The `lru_cache` keeps the service from loading the model from MLflow on every request. That makes repeated monitoring traffic much faster while keeping the code easy to read.

If you are starting from a fresh local MLflow server, run [00-train-and-register-local-model.md](00-train-and-register-local-model.md) first so the expected model and alias exist before the API starts.

## Forward predictions to monitoring

The key monitoring addition is inside the `/predict` route in [`webservice/app.py`](webservice/app.py):

```python
MONITORING_URL = os.getenv(
    "MONITORING_URL", "http://evidently_service:8085/iterate/green_taxi_data"
)


@app.post("/predict", response_model=TaxiRidePrediction)
def predict_duration(data: TaxiRide):
    prediction = predict("green-taxi-ride-duration", data)
    try:
        monitoring_payload = TaxiRidePrediction(
            **data.model_dump(), prediction=prediction
        ).model_dump()
        requests.post(
            MONITORING_URL,
            json=monitoring_payload,
            timeout=5,
        )
    except requests.exceptions.ConnectionError as error:
        print(f"Cannot reach a metrics application, error: {error}, data: {data}")
    except requests.exceptions.Timeout as error:
        print(f"Metrics application timed out, error: {error}, data: {data}")

    return TaxiRidePrediction(**data.model_dump(), prediction=prediction)
```

This route returns the prediction even if the monitoring service is temporarily unreachable. In a production system you would usually make that failure visible through structured logs, alerts, or a queue. For this learning repo, the route stays simple so you can focus on the monitoring path.

## Environment variables

The model service reads these values from `.env` through Docker Compose:

```text
MLFLOW_TRACKING_URI=http://host.docker.internal:5000
MONITORING_URL=http://evidently_service:8085/iterate/green_taxi_data
```

Use `host.docker.internal` for MLflow because the model service runs inside Docker while the example MLflow server runs on the host machine. Use the Compose service name `evidently_service` for monitoring because both containers share the same Docker network.

## Container entrypoint

The Docker image for the model service is intentionally small:

```dockerfile
FROM python:3.11.13-slim-bookworm

WORKDIR /app

COPY . /app

RUN pip install --no-cache-dir -r requirements.txt

EXPOSE 8080

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080"]
```

After this service starts, the quickest check is a single prediction request:

```bash
curl -X POST http://localhost:8080/predict \
  -H "Content-Type: application/json" \
  -d '{
    "PULocationID": 1,
    "DOLocationID": 2,
    "trip_distance": 1.5,
    "passenger_count": 1,
    "fare_amount": 10.0,
    "total_amount": 12.0
  }'
```

If this request fails, fix the API or MLflow model loading before moving to Prometheus or Grafana. The rest of the stack depends on successful prediction traffic.
