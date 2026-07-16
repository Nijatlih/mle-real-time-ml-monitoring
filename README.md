# Real-time ML Monitoring

This repository shows a local-first monitoring workflow for a taxi ride duration model. You will register a local MLflow model, run a FastAPI prediction service, forward live prediction payloads into an Evidently monitoring service, scrape the exported metrics with Prometheus, and inspect the results in Grafana.

The goal is to understand how data moves through a real monitoring loop and how to debug the first broken link when the dashboard looks empty.

## Learning Path

- [00 - Train and register the local model](00-train-and-register-local-model.md): Bootstrap the MLflow model that the monitoring API expects.
- [01 - API set up](01-API-set-up.md): Inspect the prediction API and the payload sent to monitoring.
- [02 - Evidently set up](02-evidently-set-up.md): Configure the Evidently service, reference data and live window.
- [03 - Prometheus, Grafana and Docker Compose](03-prometheus-grafana-docker-compose.md): Wire the stack together with Docker Compose, Prometheus and Grafana.
- [04 - Run and interpret the monitoring loop](04-run-and-interpret-monitoring.md): Drive traffic through the stack and interpret the outputs.
- [05 - Operate and extend the monitoring stack](05-operate-and-extend-monitoring.md): Operate the monitoring loop, tune it, and plan realistic extensions.

## Monitoring Flow

```mermaid
flowchart LR
    client["Traffic generator<br>or curl"] --> api["FastAPI model service<br/>:8080"]
    api --> model["MLflow model registry<br/>green-taxi-ride-duration"]
    api --> evidently["Evidently service<br/>:8085"]
    evidently --> report["Latest HTML report<br/>/report"]
    evidently --> metrics["Prometheus metrics<br/>/metrics"]
    metrics --> prometheus["Prometheus<br/>:9090"]
    prometheus --> grafana["Grafana dashboards<br/>:3000"]
```

## Local Data Services

The full stack runs through Docker Compose:

- `model-service` on `http://localhost:8080`
- `evidently_service` on `http://localhost:8085`
- `prometheus` on `http://localhost:9090`
- `grafana` on `http://localhost:3000`

## Environment

Please make sure you **use this repository as a template** and set up a new virtual environment. You can use the following commands:

### **`macOS`** / **`Linux`**

```bash
pyenv local 3.11.3
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### **`Windows`**

For `Git Bash` CLI:

```bash
pyenv local 3.11.3
python -m venv .venv
source .venv/Scripts/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

For `PowerShell` CLI:

```powershell
pyenv local 3.11.3
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## Setup

You will need **Docker Desktop** installed and running on your machine. If you do not have it installed, please follow the [installation instructions](https://docs.docker.com/get-docker/).

## Repository Workflow

This is the sequence you will use when you first walk through the repository, after creating the virtual environment and installing the dependencies:

1. Copy the default local environment file:

```bash
cp .env.example .env
```

Keep the default local values in `.env` unless you intentionally change ports or service names:

```text
MLFLOW_TRACKING_URI=http://host.docker.internal:5000
MONITORING_URL=http://evidently_service:8085/iterate/green_taxi_data
```

2. Start or reuse the local MLflow tracking server:

```bash
# macOS / Linux / Git Bash
mkdir -p mlflow-data/mlruns

# PowerShell
mkdir mlflow-data/mlruns -Force

# Start server
mlflow server \
  --host 0.0.0.0 \
  --port 5000 \
  --backend-store-uri sqlite:///mlflow.db \
  --artifacts-destination ./mlflow-data/mlruns \
  --allowed-hosts localhost:5000,127.0.0.1:5000,host.docker.internal:5000
```

3. Bootstrap the registered model expected by the API:

```bash
python train_and_register_model.py
```

4. Download the traffic data used by `send_data.py`:

```bash
curl -L https://d37ci6vzurychx.cloudfront.net/trip-data/green_tripdata_2024-01.parquet \
  -o data/green_tripdata_2024-01.parquet
```

5. Start the monitoring stack:

```bash
docker compose up --build
```

6. Send enough rows to fill the default Evidently window:

```bash
python send_data.py --limit 300 --sleep 1
```

7. Inspect the services:

- FastAPI: `http://localhost:8080`
- Evidently report: `http://localhost:8085/report`
- Prometheus targets: `http://localhost:9090/targets`
- Grafana dashboards: `http://localhost:3000`

## Learning Objectives

By the end of this repository, you should be able to:

- Bootstrap a local model registry entry and alias.
- Configure an Evidently reference dataset and sliding current-data window.
- Expose model monitoring metrics for Prometheus to scrape.
- Use Grafana and the Evidently HTML report together when interpreting drift.
- Debug the monitoring loop from the API outward instead of starting at the dashboard.
- Explain how prediction requests become monitoring events.
- Identify practical next steps for making this demo pattern production-ready.
