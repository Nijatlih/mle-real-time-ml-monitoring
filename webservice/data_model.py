"""Pydantic request and response models for the prediction API."""

from pydantic import BaseModel


# This model describes the JSON body accepted by POST /predict.
# Each field is one feature used by the registered MLflow model.
class TaxiRide(BaseModel):
    # These fields mirror the training features used by the demo model.
    # Keeping the schema small makes it easier to inspect payloads in curl,
    # send_data.py, and the Evidently report.
    PULocationID: int
    DOLocationID: int
    trip_distance: float
    passenger_count: int
    fare_amount: float
    total_amount: float


# The response reuses every request feature and appends the model output.
# The same shape is also forwarded to Evidently for monitoring.
class TaxiRidePrediction(TaxiRide):
    prediction: float
