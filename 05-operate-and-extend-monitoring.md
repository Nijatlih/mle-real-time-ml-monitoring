# Operate and Extend the Monitoring Stack

The first steps get the monitoring loop running. This final step explains how to operate it deliberately: what to check after startup, how to reason about drift signals, how to tune the configuration, and which changes would make the demo closer to a production design.

This is the capstone for the repo. Use it after you have already generated traffic and seen at least one Evidently report.

## Operating mindset

A monitoring stack is useful only when you can trust the path from live data to the dashboard.

```mermaid
flowchart TD
    signal["Observed dashboard signal"] --> question{"Is the signal<br>trustworthy?"}
    question --> data["Check live request payloads"]
    data --> buffer["Check Evidently buffer<br>and report freshness"]
    buffer --> scrape["Check Prometheus<br>scrape health"]
    scrape --> dashboard["Check Grafana query and time range"]
    dashboard --> action["Decide whether to investigate model/data behavior"]
```

Do not start by asking "Why is Grafana empty?". Start by asking "Where is the first point where data stops moving?".

## Daily startup checklist

Use this checklist whenever you restart from a clean local state.

1. Activate the Python environment:

```bash
# macOS / Linux
source .venv/bin/activate

# Git Bash
source .venv/Scripts/activate

# PowerShell
.venv\Scripts\Activate.ps1
```

2. Confirm the local environment file exists:

```bash
ls .env
```

3. Confirm the traffic Parquet file exists:

```bash
ls data/green_tripdata_2024-01.parquet
```

4. Start or confirm the MLflow tracking server:

```bash
mlflow server \
  --host 0.0.0.0 \
  --port 5000 \
  --backend-store-uri sqlite:///mlflow.db \
  --artifacts-destination ./mlflow-data/mlruns \
  --allowed-hosts localhost:5000,127.0.0.1:5000,host.docker.internal:5000
```

5. Start the monitoring stack:

```bash
docker compose up --build
```

6. Send one prediction request before sending bulk traffic:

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

7. Fill the monitoring window:

```bash
python send_data.py --limit 300 --sleep 1
```

8. Open the inspection points:

- <http://localhost:8085/report>
- <http://localhost:9090/targets>
- <http://localhost:3000>

## Understand the main failure modes

Most empty-dashboard problems fall into one of these categories.

### The model service is not producing predictions

Symptoms:

- `curl http://localhost:8080/predict` fails,
- `docker compose logs -f model-service` shows MLflow or model-loading errors,
- FastAPI metrics exist but prediction requests return errors.

Likely causes:

- `MLFLOW_TRACKING_URI` is missing or points to the wrong host.
- The registered model does not exist.
- The `production` alias is not assigned.
- The request payload does not match the Pydantic schema.

If the model or alias is missing, rerun `python train_and_register_model.py` before inspecting Evidently, Prometheus or Grafana.

### Evidently is not receiving rows

Symptoms:

- the model API returns predictions,
- `docker compose logs -f evidently_service` does not show `Buffered ...` messages,
- `http://localhost:8085/report` keeps returning `Report not generated yet`.

Likely causes:

- `MONITORING_URL` is wrong.
- The services are not on the same Compose network.
- The monitoring service container failed to start.
- The model service cannot reach `evidently_service:8085`.

### Evidently receives rows but no metrics appear

Symptoms:

- logs show the buffer filling,
- the report endpoint may still be empty,
- Prometheus has no `evidently_` metrics yet.

Likely causes:

- The buffer has not reached `window_size`.
- The current data columns do not match the configured schema.
- The Evidently report raised an exception.

For the default `window_size: 250`, send at least 250 successful prediction requests.

### Prometheus cannot scrape metrics

Symptoms:

- Evidently logs show report updates,
- `http://localhost:8085/metrics` has metrics,
- `http://localhost:9090/targets` shows an unhealthy target.

Likely causes:

- The target name in `prometheus/prometheus.yaml` is wrong.
- The service is not reachable on the Compose network.
- Prometheus has not reloaded configuration after a change.

Restarting the stack is usually enough for this local repo:

```bash
docker compose up --build
```

### Grafana does not show data

Symptoms:

- Prometheus queries return `evidently_` metrics,
- Grafana panels are empty.

Likely causes:

- The Grafana time range does not include the latest samples.
- The panel query does not match the exported metric name.
- The dashboard was loaded before Prometheus had data.

Refresh the dashboard, widen the time range, and query the metric directly in Prometheus.

## Tune the monitoring window

The most important parameter is `window_size` in [`evidently_service/config.yaml`](evidently_service/config.yaml):

```yaml
service:
  window_size: 250
```

Use these rules of thumb:

- Smaller windows react faster but can be noisy.
- Larger windows are more stable but require more traffic before anything appears.
- The window should be large enough to represent normal variation in the live stream.

For local experiments, try:

```yaml
window_size: 50
```

Then rebuild:

```bash
docker compose up --build
```

Send at least 60 rows:

```bash
python send_data.py --limit 60 --sleep 0.2
```

This makes the feedback loop shorter while you are learning. Return to a larger window when you want a more stable comparison.

## Interpret drift signals carefully

Drift does not automatically mean the model is wrong. It means the live data distribution is different from the reference distribution according to the configured metric.

Useful questions:

- Is the drift in an input feature, the prediction, or both?
- Is the drift caused by a realistic traffic change or a synthetic experiment?
- Is the live sample large enough to trust?
- Are missing values or invalid payloads affecting the result?
- Does the model still make reasonable predictions for the shifted traffic?

The prediction drift metric is useful because it summarizes how the model output distribution changes. It does not replace model quality monitoring, because the live stream in this demo does not include delayed ground truth labels.

## Add a new metric

To extend monitoring, edit [`evidently_service/utils.py`](evidently_service/utils.py) and add another Evidently metric to `create_report`.

Example direction:

```python
report = Report(
    metrics=[
        cast(Any, ValueDrift)(column="prediction"),
        cast(Any, DriftedColumnsCount)(),
        cast(Any, MissingValueCount)(column="prediction"),
    ]
)
```

Choose metrics that answer a concrete question. For example:

- Add missing value checks for important input columns.
- Add value drift for `trip_distance` if ride length is a business-critical feature.
- Add drift checks for `fare_amount` or `total_amount` if pricing behavior changes matter.

After adding a metric:

1. rebuild the stack,
2. fill the Evidently window,
3. confirm the metric appears at `http://localhost:8085/metrics`,
4. query it in Prometheus,
5. add or update a Grafana panel only after the metric exists.

## Make the tutorial more production-like

This repo intentionally keeps state in memory and uses local services. That is useful for learning, but it creates limits you should recognize.

### Replace in-memory buffering

Current behavior:

- `current_data` lives inside the Evidently process,
- the Dockerfile runs one Gunicorn worker so every row reaches the same buffer,
- restarting the container resets the buffer.

Production direction:

- write events to a queue, database, object store, or stream,
- run monitoring jobs over durable batches,
- make report generation independent from API request handling.

### Decouple prediction from monitoring delivery

Current behavior:

- the prediction API posts directly to Evidently,
- a monitoring timeout is caught so prediction can still return.

Production direction:

- publish prediction events to a queue,
- retry failed deliveries outside the request path,
- alert when monitoring ingestion falls behind.

### Add ground-truth monitoring

Current behavior:

- the live stream contains features and predictions,
- the reference data contains historical `duration`,
- live ground truth is not available.

Production direction:

- join predictions with delayed actual outcomes,
- monitor prediction error over time,
- alert on quality degradation, not only data drift.

### Improve release safety

Current behavior:

- dashboards and configs load locally through mounted files,
- dependency versions are pinned for reproducibility.

Production direction:

- validate dashboard JSON in CI,
- run smoke tests for `/predict`, `/metrics`, and `/report`,
- version monitoring configuration with model releases.

## Clean up local state

Stop containers while preserving Grafana and Prometheus volumes:

```bash
docker compose down
```

Stop containers and remove volumes:

```bash
docker compose down -v
```

Remove downloaded traffic data:

```bash
rm -rf data
```

Remove generated Evidently reports if you created them outside containers:

```bash
rm -f latest_report.html evidently_service/latest_report.html
```

## Capstone questions

Use these questions to check that you understand the full workflow:

- Which request fields become monitoring features?
- Why does the Evidently service wait for `window_size` rows?
- Why does this repo run Evidently with one Gunicorn worker?
- How do you know whether Prometheus is scraping the service?
- When should you look at the Evidently report instead of Grafana?
- What would you change first before running this pattern in production?

If you can answer these questions and debug the stack from the API outward, you understand the core real-time monitoring workflow this repository is designed to show.
