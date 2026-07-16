"""FastAPI entrypoint for the local prediction service.

This module owns the public API surface used in the monitoring tutorial:
- GET / for a simple health message
- POST /predict for model inference plus monitoring side effects
- /metrics through prometheus-fastapi-instrumentator for service telemetry
"""

import os

import requests
from data_model import TaxiRide, TaxiRidePrediction
from fastapi import FastAPI
from prometheus_fastapi_instrumentator import Instrumentator
from predict import predict

# Inside Docker Compose this points to the Evidently service name.
# It is configurable so you can run the API against another monitoring
# endpoint without changing application code.
MONITORING_URL = os.getenv(
    "MONITORING_URL", "http://evidently_service:8085/iterate/green_taxi_data"
)

app = FastAPI()

# Expose default FastAPI request metrics on /metrics for Prometheus.
Instrumentator().instrument(app).expose(app)


@app.get("/")
def index():
    # Keep the root route simple so users can tell the container is alive
    # before testing the full prediction path.
    return {"message": "NYC Taxi Ride Duration Prediction"}


@app.post("/predict", response_model=TaxiRidePrediction)
def predict_duration(data: TaxiRide):
    # First serve the model prediction. Monitoring should observe this request,
    # but it should not change the prediction result returned to the client.
    prediction = predict("green-taxi-ride-duration", data)
    try:
        print(f"Sending data to metrics application: {data}")

        # Evidently needs both the input features and the model output so it can
        # compare live predictions against the reference distribution.
        monitoring_payload = TaxiRidePrediction(
            **data.model_dump(), prediction=prediction
        ).model_dump()

        # This POST is intentionally fire-and-forget from the API's point of
        # view. If monitoring is slow or unavailable, the client should still
        # receive the prediction response from the model service.
        requests.post(
            MONITORING_URL,
            json=monitoring_payload,
            timeout=5,
        )
    except requests.exceptions.ConnectionError as error:
        print(f"Cannot reach a metrics application, error: {error}, data: {data}")
    except requests.exceptions.Timeout as error:
        print(f"Metrics application timed out, error: {error}, data: {data}")

    # Return the same payload shape used for monitoring so users can
    # compare what the client sees with what Evidently receives.
    return TaxiRidePrediction(**data.model_dump(), prediction=prediction)
