"""Bootstrap the local MLflow model used by the monitoring tutorial."""

import os
import time
from pathlib import Path

import click


DEFAULT_INPUT_PATH = Path("evidently_service/green_taxi_data/reference.csv")
DEFAULT_MODEL_NAME = "green-taxi-ride-duration"
DEFAULT_ALIAS = "production"
DEFAULT_TRACKING_URI = os.getenv("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000")

FEATURES = [
    "PULocationID",
    "DOLocationID",
    "trip_distance",
    "passenger_count",
    "fare_amount",
    "total_amount",
]
TARGET = "duration"


def wait_for_model_version(client, model_name, version, timeout_seconds):
    """Wait until the registered model version is ready to serve."""
    # MLflow registration can finish asynchronously depending on the backend.
    # Polling here keeps the local workflow predictable before the API tries
    # to resolve the production alias.
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        model_version = client.get_model_version(model_name, version)
        status = model_version.status
        if status == "READY":
            return model_version
        if status == "FAILED_REGISTRATION":
            raise click.ClickException(
                f"Model version {model_name} v{version} failed registration."
            )
        time.sleep(1)

    raise click.ClickException(
        f"Timed out waiting for {model_name} v{version} to become READY."
    )


@click.command()
@click.option(
    "--input",
    "input_path",
    type=click.Path(path_type=Path, dir_okay=False),
    default=DEFAULT_INPUT_PATH,
    show_default=True,
    help="CSV file used to bootstrap the local model.",
)
@click.option(
    "--tracking-uri",
    default=DEFAULT_TRACKING_URI,
    show_default=True,
    help="MLflow tracking URI used for logging and registration.",
)
@click.option(
    "--model-name",
    default=DEFAULT_MODEL_NAME,
    show_default=True,
    help="Registered model name used by the monitoring API.",
)
@click.option(
    "--alias",
    default=DEFAULT_ALIAS,
    show_default=True,
    help="Model alias that the API resolves through MLflow.",
)
@click.option(
    "--test-size",
    type=float,
    default=0.2,
    show_default=True,
    help="Fraction of rows reserved for the holdout evaluation split.",
)
@click.option(
    "--random-state",
    type=int,
    default=42,
    show_default=True,
    help="Random seed used for the train/test split.",
)
@click.option(
    "--timeout-seconds",
    type=int,
    default=60,
    show_default=True,
    help="Maximum time to wait for MLflow model registration to finish.",
)
def main(
    input_path,
    tracking_uri,
    model_name,
    alias,
    test_size,
    random_state,
    timeout_seconds,
):
    """Train and register the local demo model used by the monitoring stack."""
    import mlflow
    import pandas as pd
    from mlflow.models import infer_signature
    from mlflow.tracking import MlflowClient
    from sklearn.linear_model import LinearRegression
    from sklearn.metrics import mean_squared_error
    from sklearn.model_selection import train_test_split

    if not input_path.exists():
        raise click.ClickException(
            f"{input_path} does not exist. This repo expects the bundled reference CSV "
            "to be available before bootstrapping the local model."
        )

    mlflow.set_tracking_uri(tracking_uri)
    click.echo(f"Using MLflow tracking URI: {tracking_uri}")

    df = pd.read_csv(input_path)
    required_columns = FEATURES + [TARGET]
    missing_columns = sorted(set(required_columns) - set(df.columns))
    if missing_columns:
        raise click.ClickException(
            f"Input file is missing required columns: {', '.join(missing_columns)}"
        )

    X = df[FEATURES]
    y = df[TARGET]

    # Use a simple holdout split so the bootstrap remains easy to explain and
    # quick to rerun locally.
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=test_size, random_state=random_state
    )

    # LinearRegression is intentionally lightweight here. The goal of this step
    # is not to maximize accuracy; it is to create a clean, runnable model
    # registry entry that the monitoring stack can consume.
    model = LinearRegression()
    model.fit(X_train, y_train)

    train_predictions = model.predict(X_train)
    test_predictions = model.predict(X_test)
    train_rmse = mean_squared_error(y_train, train_predictions) ** 0.5
    test_rmse = mean_squared_error(y_test, test_predictions) ** 0.5
    input_example = X_train.head(5).astype(float)
    signature = infer_signature(input_example, model.predict(input_example))

    click.echo(
        f"Trained LinearRegression on {len(X_train)} rows, holdout size {len(X_test)}."
    )
    click.echo(f"Train RMSE: {train_rmse:.4f}")
    click.echo(f"Test RMSE: {test_rmse:.4f}")

    client = MlflowClient()
    with mlflow.start_run(run_name="bootstrap_real_time_monitoring_model") as run:
        # Log a few training details so the bootstrap run is easy to inspect
        # in MLflow and understand where the registered model came from.
        mlflow.log_param("training_rows", len(X_train))
        mlflow.log_param("holdout_rows", len(X_test))
        mlflow.log_param("input_path", str(input_path))
        mlflow.log_param("model_name", model_name)
        mlflow.log_param("alias", alias)
        mlflow.log_metric("train_rmse", train_rmse)
        mlflow.log_metric("test_rmse", test_rmse)

        # Store a signature and example payload so the registered model is
        # easier to inspect and safer to reuse from the API later.
        mlflow.sklearn.log_model(
            model,
            name="model",
            serialization_format="skops",
            signature=signature,
            input_example=input_example,
        )
        model_uri = f"runs:/{run.info.run_id}/model"

    click.echo(f"Logged run {run.info.run_id}")
    click.echo(f"Registering {model_uri} as {model_name}")

    # Register the run artifact as a named model, then point the alias used by
    # the API at the new version.
    registration = mlflow.register_model(model_uri=model_uri, name=model_name)
    model_version = wait_for_model_version(
        client=client,
        model_name=model_name,
        version=registration.version,
        timeout_seconds=timeout_seconds,
    )
    client.set_registered_model_alias(
        name=model_name, alias=alias, version=model_version.version
    )

    click.echo(
        f"Registered {model_name} version {model_version.version} "
        f"and assigned alias '{alias}'."
    )
    click.echo(
        "The FastAPI service can now resolve models:/"
        f"{model_name}@{alias} from your local MLflow server."
    )


if __name__ == "__main__":
    main()
