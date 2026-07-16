# Evidently Set-up

The second step is the monitoring service. It receives prediction events from the API, stores a recent live window in memory, compares that window with reference data, and publishes metrics for Prometheus.

This service is deliberately small so you can inspect every moving part.

## Monitoring Service Flow

```mermaid
flowchart TD
    request["POST /iterate/green_taxi_data"] --> validate["Validate JSON row"]
    validate --> buffer["Append row to current_data"]
    buffer --> enough{"Rows >= window_size?"}
    enough -- "No" --> wait["Return buffering progress"]
    enough -- "Yes" --> report["Run Evidently report"]
    report --> html["Save latest_report.html"]
    report --> gauges["Update Prometheus gauges"]
    gauges --> metrics["Expose /metrics"]
```

## Configure the monitoring window

The main settings live in [`evidently_service/config.yaml`](evidently_service/config.yaml):

```yaml
column_mapping:
  categorical_features:
  - PULocationID
  - DOLocationID
  numerical_features:
  - trip_distance
  - passenger_count
  - fare_amount
  - total_amount
  target: duration
  prediction: prediction

service:
  calculation_period_sec: 10
  min_reference_size: 20000
  moving_reference: false
  reference_path: ./green_taxi_data/reference.csv
  use_reference: true
  window_size: 250
  monitors:
  - data_drift
```

The most important fields are:

- `categorical_features`: Pickup and dropoff location IDs.
- `numerical_features`: Ride and fare values sent by the API.
- `target`: Historical duration column in the reference data.
- `prediction`: Model output included in live monitoring events.
- `reference_path`: Baseline dataset used for comparison.
- `window_size`: How many live rows Evidently waits for before running analysis.

The reference dataset lives at [`evidently_service/green_taxi_data/reference.csv`](evidently_service/green_taxi_data/reference.csv). It represents the distribution that live traffic is compared against.

## Initialize Evidently

The service is implemented in [`evidently_service/app.py`](evidently_service/app.py). Startup loads configuration, reads the reference data, creates the Evidently report object, and stores shared objects in `app.config`:

```python
def init_evidently():
    """Load config, reference data and initialize Evidently report."""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    config_path = os.path.join(base_dir, "config.yaml")
    config = load_config(config_path)
    data_definition = build_data_definition(config)

    reference_path = config["service"]["reference_path"]
    if not os.path.isabs(reference_path):
        reference_path = os.path.join(base_dir, reference_path)
    reference_df = pd.read_csv(reference_path)
    reference_data = Dataset.from_pandas(
        data=reference_df, data_definition=data_definition
    )

    window_size = config["service"].get("window_size", 250)
    report = create_report(config)

    app.config.update(
        {
            "EVIDENTLY_CONFIG": config,
            "DATA_DEFINITION": data_definition,
            "REFERENCE_DATA": reference_data,
            "REPORT": report,
            "WINDOW_SIZE": window_size,
        }
    )
```

The helper functions live in [`evidently_service/utils.py`](evidently_service/utils.py). They keep the Flask app focused on request handling while the utility module owns configuration, report creation, metric extraction, and Prometheus gauge updates.

## Define the data schema

Evidently needs to know which columns are numerical and categorical:

```python
def build_data_definition(config: Mapping[str, Any]) -> DataDefinition:
    colmap = config["column_mapping"]

    num_features = colmap["numerical_features"]
    cat_features = colmap["categorical_features"]
    prediction = colmap["prediction"]

    data_definition = DataDefinition(
        numerical_columns=num_features + [prediction], categorical_columns=cat_features
    )

    return data_definition
```

The prediction column is treated as numerical because it is a continuous ride duration estimate.

## Choose the report metrics

This project uses a small set of metrics so the Grafana output stays readable:

```python
def create_report(config: Mapping[str, Any]) -> Report:
    report = Report(
        metrics=[
            cast(Any, ValueDrift)(column="prediction"),
            cast(Any, DriftedColumnsCount)(),
            cast(Any, MissingValueCount)(column="prediction"),
        ]
    )
    return report
```

These metrics answer three practical questions:

- Is the prediction distribution drifting?
- How many columns are currently marked as drifted?
- Are prediction values missing?

You can add more Evidently metrics later, but this minimal set is enough to practice the monitoring loop without overwhelming the dashboard.

## Buffer live events

The `/iterate/<dataset>` route receives one JSON row at a time:

```python
@app.route("/iterate/<dataset>", methods=["POST"])
def iterate(dataset):
    global current_data
    global gauge_store

    new_row = request.json
    if not isinstance(new_row, dict):
        return "Invalid payload. Expected a JSON object.", 400
    incoming_df = pd.DataFrame([new_row])

    current_data = pd.concat([current_data, incoming_df], ignore_index=True)

    window_size = app.config["WINDOW_SIZE"]
    if len(current_data) > window_size:
        current_data = current_data.tail(window_size).reset_index(drop=True)

    if len(current_data) < window_size:
        return f"Buffering data... {len(current_data)}/{window_size}", 200

    run_evidently(
        reference_data=app.config["REFERENCE_DATA"],
        current_data=current_data,
        data_definition=app.config["DATA_DEFINITION"],
        report=app.config["REPORT"],
        gauge_store=gauge_store,
        dataset_name=dataset,
    )

    return "ok"
```

The service does not run a report after every request. It waits until the live window contains enough rows to make the comparison meaningful, then keeps only the most recent `window_size` rows.

## Export metrics

Prometheus scrapes the monitoring service from `/metrics`. The Flask app mounts the Prometheus WSGI app beside the normal routes:

```python
prometheus_metrics_app = prometheus_client.make_wsgi_app()
setattr(
    app,
    "wsgi_app",
    DispatcherMiddleware(app.wsgi_app, {"/metrics": prometheus_metrics_app}),
)
```

After each report run, the utility layer flattens Evidently results and updates Prometheus gauges with names prefixed by `evidently_`.

## View the latest HTML report

The service also exposes the latest generated Evidently report:

```python
@app.route("/report", methods=["GET"])
def view_report():
    if not os.path.exists("latest_report.html"):
        return "Report not generated yet", 404
    return send_file("latest_report.html")
```

Before the buffer fills, `http://localhost:8085/report` returns `Report not generated yet`. After the first report run, it serves the latest HTML report.

## Container entrypoint

The Evidently Dockerfile runs one Gunicorn worker:

```dockerfile
FROM python:3.11.13-slim-bookworm

WORKDIR /app

COPY . /app

RUN pip install --upgrade pip
RUN pip install -r requirements.txt

EXPOSE 8085

CMD ["gunicorn", "-w", "1", "-b", "0.0.0.0:8085", "app:app"]
```

One worker is intentional here. The demo keeps `current_data` and `gauge_store` in process memory; multiple workers would each have their own buffer, so incoming rows could be split across workers and reports might appear inconsistently. A production version should move this state into a shared store or stream processor before scaling out workers.

At this point, the monitoring service is ready to receive prediction traffic from the API.
