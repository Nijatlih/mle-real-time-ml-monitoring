# Train and Register the Local Model

We start by bootstrapping a local MLflow model from the files bundled in this repository, so the FastAPI service can resolve th MLflow model URI:

```text
models:/green-taxi-ride-duration@production
```

If this registered model does not exist, the monitoring stack cannot produce predictions and the later monitoring steps stay empty.

This step avoids that by:

1. reading the bundled reference dataset,
2. training a lightweight regression model locally,
3. logging the run to your local MLflow server,
4. registering the model as `green-taxi-ride-duration`,
5. assigning the `production` alias expected by the API.

## What data this step uses

The training script uses `evidently_service/green_taxi_data/reference.csv` as the training data, with these six columns as features:

- `PULocationID`
- `DOLocationID`
- `trip_distance`
- `passenger_count`
- `fare_amount`
- `total_amount`

The target column is:

- `duration`

## Start the local MLflow server

Before registering the model, start the local MLflow server:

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

Keep this terminal open while you run the training script.

## Run the bootstrap script

In a second terminal, activate the repository environment and run:

```bash
python train_and_register_model.py
```

By default, the script will:

- read the bundled reference CSV,
- connect to `http://127.0.0.1:5000`,
- train a `LinearRegression` model,
- evaluate it on a holdout split,
- log the run to MLflow,
- register the model as `green-taxi-ride-duration`,
- assign the `production` alias.

## Expected result

The script prints a short summary, including:

- the MLflow tracking URI it is using,
- the train and test RMSE,
- the registered model version,
- confirmation that the `production` alias was assigned.

Once this succeeds, the FastAPI service can load `models:/green-taxi-ride-duration@production` successfully.

## Useful options

You can inspect the available options with:

```bash
python train_and_register_model.py --help
```

The most useful overrides are:

- `--tracking-uri`: Use another MLflow server.
- `--input`: Train from another CSV.
- `--model-name`: Register under another model name.
- `--alias`: Assign a different alias.
- `--test-size`: Change the holdout fraction.

Example:

```bash
python train_and_register_model.py \
  --tracking-uri http://127.0.0.1:5000 \
  --model-name yellow-taxi-ride-duration \
  --alias dev
```

## Verify the registration

After the script finishes, open the MLflow UI and confirm:

- The experiment run exists.
- The registered model `green-taxi-ride-duration` exists.
- The latest version has the `production` alias.

If you prefer a quick CLI-level check, the next repo steps will do it indirectly: the prediction API will fail immediately if the alias is missing.

## Common failure modes

### MLflow server is not running

Symptoms:

- connection errors,
- tracking URI errors,
- model registration never starts.

Fix:

- start the local MLflow server first,
- make sure the script points to the same port.

### Required packages are missing

Symptoms:

- import errors for `mlflow`, `pandas` or `sklearn`.

Fix:

- activate the repository environment,
- rerun `python -m pip install -r requirements.txt`.

### The alias is missing later in the API

Symptoms:

- the script logged a run, but `/predict` still fails to resolve the model.

Fix:

- rerun the script,
- confirm the `production` alias was assigned in MLflow,
- make sure the API container points to the same MLflow server.

## Next steps

Once the model is registered locally, the rest of the project becomes self-contained:

- [01-API-set-up.md](01-API-set-up.md) can load the model.
- [02-evidently-set-up.md](02-evidently-set-up.md) can receive live prediction payloads.
- [03-prometheus-grafana-docker-compose.md](03-prometheus-grafana-docker-compose.md) can expose real metrics.
- [04-run-and-interpret-monitoring.md](04-run-and-interpret-monitoring.md) can drive traffic through the stack.
- [05-operate-and-extend-monitoring.md](05-operate-and-extend-monitoring.md) can focus on operations.
