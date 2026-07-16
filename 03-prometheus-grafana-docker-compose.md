# Prometheus, Grafana and Docker Compose

This step connects the services so monitoring values can move from Evidently into Prometheus and then into Grafana dashboards.

By the end of this step, you should be able to start the local stack, explain which service owns each port, and verify that Prometheus can scrape the monitoring endpoints.

## Compose topology

```mermaid
flowchart TD
    host["Host machine"] --> api_port["localhost:8080"]
    host --> evidently_port["localhost:8085"]
    host --> prometheus_port["localhost:9090"]
    host --> grafana_port["localhost:3000"]

    subgraph compose["Docker Compose network: ml-services-monitoring"]
        api["model-service"]
        evidently["evidently_service"]
        prometheus["prometheus"]
        grafana["grafana"]
    end

    api --> evidently
    prometheus --> api
    prometheus --> evidently
    grafana --> prometheus
```

## Prometheus

The Prometheus configuration lives in [`prometheus/prometheus.yaml`](prometheus/prometheus.yaml):

```yaml
global:
  scrape_interval: 30s
  scrape_timeout: 10s

rule_files:
  - alert.yml

scrape_configs:
  - job_name: services
    metrics_path: /metrics
    static_configs:
      - targets:
          - 'prometheus:9090'
          - 'model-service:8080'
          - 'evidently_service:8085'
```

Prometheus uses Compose service names rather than `localhost` because it runs inside the Docker network. From the Prometheus container, `evidently_service:8085` is the monitoring service and `model-service:8080` is the prediction API.

## Grafana

Grafana reads provisioning files from [`grafana/provisioning/`](grafana/provisioning/) and dashboards from [`grafana/dashboards/`](grafana/dashboards/).

The datasource configuration points Grafana at Prometheus:

```yaml
apiVersion: 1

datasources:
  - name: Prometheus
    access: proxy
    type: prometheus
    url: http://prometheus:9090
    isDefault: true
```

The dashboards are loaded from:

- [`grafana/dashboards/service-dashboard.json`](grafana/dashboards/service-dashboard.json): FastAPI service metrics
- [`grafana/dashboards/data_drift.json`](grafana/dashboards/data_drift.json): Evidently drift metrics

The dashboard provider file uses Grafana's provisioning format:

```yaml
apiVersion: 1

providers:
  - name: default
    orgId: 1
    folder: ''
    type: file
    options:
      path: /etc/grafana/dashboards
```

## Docker Compose

The full stack is orchestrated from [`docker-compose.yaml`](docker-compose.yaml):

```yaml
services:
  model-service:
    build:
      context: webservice
      dockerfile: Dockerfile
    ports:
      - "8080:8080"
    env_file:
      - .env
    networks:
      - ml-services-monitoring

  prometheus:
    image: prom/prometheus:v3.7.3
    ports:
      - "9090:9090"
    volumes:
      - ./prometheus:/etc/prometheus
      - prometheus-data:/prometheus
    command: --web.enable-lifecycle --config.file=/etc/prometheus/prometheus.yaml
    networks:
      - ml-services-monitoring

  grafana:
    image: grafana/grafana:13.0.1
    ports:
      - "3000:3000"
    restart: unless-stopped
    volumes:
      - ./grafana/provisioning:/etc/grafana/provisioning
      - ./grafana/dashboards:/etc/grafana/dashboards
      - grafana-data:/var/lib/grafana
    depends_on:
      - prometheus
    networks:
      - ml-services-monitoring

  evidently_service:
    build:
      context: evidently_service
      dockerfile: Dockerfile
    ports:
      - "8085:8085"
    networks:
      - ml-services-monitoring
```

The named volumes preserve Prometheus and Grafana state between container restarts:

```yaml
volumes:
  grafana-data:
  prometheus-data:
```

If you want to reset dashboards and Prometheus data during experimentation, stop the stack and remove volumes:

```bash
docker compose down -v
```

## Start the stack

Make sure `.env` exists before starting Compose:

```bash
cp .env.example .env
```

Then start the services:

```bash
docker compose up --build
```

Keep this terminal open so you can watch logs from all services. In a second terminal, use `curl`, Prometheus, Grafana and `send_data.py` to exercise the stack.

## Test one prediction

Before sending hundreds of rows, send a single request to the model API:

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

This verifies the API, MLflow model loading, and the request schema. If this fails, inspect `docker compose logs -f model-service` before checking Grafana.

## Download traffic data

The traffic generator uses a local Parquet file. Download it once:

```bash
curl -L https://d37ci6vzurychx.cloudfront.net/trip-data/green_tripdata_2024-01.parquet \
  -o data/green_tripdata_2024-01.parquet
```

The `data/` directory is ignored by Git because the file is large and reproducible from the public source.

## Generate repeated requests

Send enough rows to fill the default Evidently window:

```bash
python send_data.py --limit 300 --sleep 1
```

The default `window_size` is `250`, so `300` rows gives the service enough traffic to produce at least one report.

This step will take 5 minutes. You can use a smaller `--sleep` value if you want to fill the window faster.

## Verify scraping

Open:

- Prometheus UI: <http://localhost:9090>
- Prometheus targets: <http://localhost:9090/targets>
- Grafana UI: <http://localhost:3000>
- Evidently report: <http://localhost:8085/report>

In Prometheus, the targets for `model-service:8080` and `evidently_service:8085` should be healthy. After the Evidently window fills, metric names beginning with `evidently_` should be queryable.

## Adjust monitoring sensitivity

To experiment with sensitivity, change `window_size` in [`evidently_service/config.yaml`](evidently_service/config.yaml):

```yaml
service:
  window_size: 250
```

Smaller windows react faster but are noisier. Larger windows are more stable but slower to surface changes.

After changing configuration, rebuild the stack:

```bash
docker compose up --build
```
