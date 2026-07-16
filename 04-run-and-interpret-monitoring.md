# Run and Interpret the Monitoring Loop

At this point, the stack is assembled. This step shows how to drive traffic through the services, confirm that each layer is working, and interpret what the monitoring outputs are telling you.

This turns the project from "a set of configured services" into a real monitoring workflow you can inspect and debug.

## What you should already have

Before starting, make sure you have:

- created `.env` from `.env.example`,
- started a local MLflow server that can serve `green-taxi-ride-duration@production`,
- launched the stack with `docker compose up --build`,
- completed [00-train-and-register-local-model.md](00-train-and-register-local-model.md),
- completed [01-API-set-up.md](01-API-set-up.md),
- completed [02-evidently-set-up.md](02-evidently-set-up.md),
- completed [03-prometheus-grafana-docker-compose.md](03-prometheus-grafana-docker-compose.md).


## End-to-end verification flow

```mermaid
flowchart LR
    start["Start<br>containers"] --> health["Check service<br>health"]
    health --> one["Send one<br>prediction request"]
    one --> bulk["Run<br>send_data.py"]
    bulk --> logs["Watch Evidently<br>buffer logs"]
    logs --> report["Open Evidently<br>report"]
    report --> prom["Check Prometheus<br>targets and metrics"]
    prom --> grafana["Interpret Grafana<br>dashboards"]
```

The stack monitors live requests in this order:

1. A request reaches the FastAPI model service.
2. The model service returns a prediction.
3. The same payload is forwarded to the Evidently service.
4. Evidently buffers rows until the configured window is full.
5. Evidently exports monitoring metrics.
6. Prometheus scrapes those metrics.
7. Grafana visualizes the results.

If one part of the chain breaks, the later parts usually look empty rather than explicitly failing. Use this step to locate the first broken link.

## Start with health checks

Once the containers are up, confirm that each service responds locally.

### Model API

```bash
curl http://localhost:8080/
```

Expected result:

- HTTP `200`
- a JSON payload with the service message

### Evidently service

```bash
curl http://localhost:8085/report
```

Early in the run, this endpoint may return:

```text
Report not generated yet
```

That is normal before the Evidently buffer has reached its configured `window_size`.

### Prometheus

Open: <http://localhost:9090>

The Prometheus UI should load even before useful monitoring values appear.

### Grafana

Open: <http://localhost:3000>

Grafana should load with dashboards provisioned from the repository.

## Send one request first

Before generating a lot of traffic, send a single request by hand:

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

This confirms three things at once:

- the FastAPI route is reachable,
- the model can be loaded from MLflow,
- the request schema matches the deployed service.

If this request fails, fix it before checking Prometheus or Grafana. Those dashboards depend on the prediction service sending usable traffic downstream.

## Generate monitoring traffic

The monitoring stack becomes interesting only after repeated requests flow through it.

If you do not already have the Parquet file used by the traffic generator, download it:

```bash
curl -L https://d37ci6vzurychx.cloudfront.net/trip-data/green_tripdata_2024-01.parquet \
  -o data/green_tripdata_2024-01.parquet
```

Then send enough rows to fill the default Evidently window:

```bash
python send_data.py --limit 300 --sleep 1
```

The script samples rows from the taxi dataset and sends them one by one to the model API. Each successful request becomes input for the Evidently buffer.

Useful options:

- `--limit 300`: Stop after 300 sampled rows.
- `--sleep 1`: Wait one second between requests.
- `--input path/to/file.parquet`: Use a different Parquet file.
- `--url http://localhost:8080/predict`: Send to a different API endpoint.

## Watch the buffer fill up

The Evidently service does not generate a report after every request. It waits until the live buffer reaches `window_size`.

Watch this happen in the logs:

```bash
docker compose logs -f evidently_service
```

Look for messages like:

- `Buffered 37/250 rows`
- `Waiting for 213 more rows before running analysis.`
- `Window filled - starting drift analysis.`
- `Report updated and 3 metrics exported to Prometheus.`

These logs tell you whether the monitoring loop is receiving traffic. If the counter never moves, the problem is upstream of Evidently.

## Inspect the latest HTML report

Once the buffer is full, Evidently saves a fresh HTML report.

Open:

- `http://localhost:8085/report`

This report is the easiest place to verify that the comparison between reference data and live data is happening. It is also useful when you want richer explanations than the Grafana dashboard alone provides.

Use the report to answer:

- Which columns are drifting?
- Is the prediction distribution changing?
- Are missing values appearing?
- Does the live window look similar to the reference data?

## Check raw metrics in Prometheus

Prometheus is the bridge between Evidently and Grafana, so it is the best place to inspect whether metrics are being scraped correctly.

Open: <http://localhost:9090/targets>

Make sure these targets are marked healthy:

- `prometheus:9090`
- `model-service:8080`
- `evidently_service:8085`

Then go to the Prometheus query UI and search for metrics beginning with:

```text
evidently_
```

If you see metrics in Prometheus but not in Grafana, the issue is probably dashboard configuration rather than the monitoring service.

## Inspect Grafana dashboards

Grafana should now have enough information to show:

- service-level metrics from the FastAPI application,
- drift metrics exported by Evidently through Prometheus.

The most relevant dashboard for this project is the drift dashboard. Use it to answer:

- Are live requests still close to the reference distribution?
- Is the prediction column drifting?
- How many columns are currently flagged as drifted?
- Do service metrics show request failures or slow responses?

Grafana is helpful for watching changes over time. The Evidently HTML report is better when you need detailed context for a specific report run.

## Try a simple drift experiment

After you confirm the baseline flow works, create an intentionally unrealistic request pattern to see how the dashboards respond.

For example, send repeated requests with unusually large fares and distances:

```bash
for _ in {1..300}; do
  curl -X POST http://localhost:8080/predict \
    -H "Content-Type: application/json" \
    -d '{
      "PULocationID": 1,
      "DOLocationID": 2,
      "trip_distance": 25.0,
      "passenger_count": 1,
      "fare_amount": 90.0,
      "total_amount": 110.0
    }'
done
```

This is not realistic production traffic. It is a controlled way to make the live distribution diverge from the reference data so you can observe how the monitoring outputs react.

The drift may not appear instantly. Prometheus scrapes every 30 seconds, and Evidently only refreshes after the live window is full.

## Interpret the outputs together

When the stack is working correctly, expect this pattern:

- The model API continues returning predictions.
- The Evidently buffer fills and refreshes the report.
- Prometheus exposes `evidently_*` metrics.
- Grafana begins showing movement in drift-related panels.

Each tool answers a different question:

- FastAPI response: Can the model serve predictions?
- Evidently logs: Is monitoring receiving rows?
- Evidently HTML report: What does the current comparison mean?
- Prometheus: Are metrics available to be scraped and queried?
- Grafana: How are metrics moving over time?

If one view is empty, compare it to the others before concluding that the whole stack is broken.

## Common troubleshooting path

If you do not see useful monitoring results yet, check the stack in this order:

1. Verify the model API with one `curl` request.
2. Inspect `docker compose logs -f model-service`.
3. Inspect `docker compose logs -f evidently_service`.
4. Check `http://localhost:9090/targets`.
5. Confirm the report is available at `http://localhost:8085/report`.
6. Refresh the Grafana dashboards.

This order debugs from the data source outward instead of starting at the UI and guessing.

## What this step does

By the end of this chapter, you are validating the full monitoring loop:

- Request
- Prediction
- Buffering
- Drift analysis
- Metric export
- Dashboard interpretation

That is the practical goal of the repository. The next step, [05-operate-and-extend-monitoring.md](05-operate-and-extend-monitoring.md), covers how to operate this loop more deliberately and how to extend it beyond the demo.
