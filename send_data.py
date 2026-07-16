"""Host-side traffic generator for the local monitoring tutorial."""

import time
from pathlib import Path

import click


# The tutorial uses one public NYC green taxi Parquet file by default.
# You can override this path with --input when experimenting with another month.
DEFAULT_DATA_PATH = Path("data/green_tripdata_2024-01.parquet")

# The traffic generator talks to the public host port exposed by Docker Compose.
# Inside Docker, services use Compose names; from this host script, localhost is correct.
DEFAULT_URL = "http://localhost:8080/predict"

# Keep only the columns accepted by the FastAPI request schema.
# The raw taxi file contains many extra operational fields that the model service
# does not expect.
FEATURES = [
    "PULocationID",
    "DOLocationID",
    "trip_distance",
    "passenger_count",
    "fare_amount",
    "total_amount",
]


def prepare_features(df):
    """Clean the raw taxi data and return rows that match the API schema."""
    # Duration is used only as a filter here. The live API payload intentionally
    # excludes ground truth because real monitoring traffic often receives labels
    # later than predictions.
    df["duration"] = (
        df["lpep_dropoff_datetime"] - df["lpep_pickup_datetime"]
    ).dt.total_seconds() / 60

    # Keep trips in a reasonable training-like range so the baseline traffic is
    # useful before you run an intentional drift experiment.
    df = df[(df["duration"] >= 1) & (df["duration"] <= 60)]
    df = df[(df["passenger_count"] > 0) & (df["passenger_count"] < 8)]

    # Return only the model features expected by webservice/data_model.py.
    return df[FEATURES]


def send_rows(df, url, sleep_seconds, limit):
    """Send sampled rows to the prediction API one request at a time."""
    # Import requests only when traffic is actually sent. This keeps
    # `python send_data.py --help` lightweight while checking the CLI.
    import requests

    headers = {"accept": "application/json", "Content-Type": "application/json"}

    # Fixed sampling keeps examples reproducible across runs.
    sample = df.sample(frac=1, random_state=42)
    if limit is not None:
        sample = sample.head(limit)

    for row_number, (_, row) in enumerate(sample.iterrows(), start=1):
        # Convert each sampled row into plain JSON-ready values before posting
        # to the FastAPI schema.
        payload = row.to_dict()
        click.echo(f"Sending row {row_number}: {payload}")

        # response.raise_for_status() stops the script on the first bad response,
        # which makes API or model-loading problems visible immediately.
        response = requests.post(url, headers=headers, json=payload, timeout=10)
        response.raise_for_status()
        click.echo(f"Response {response.status_code}: {response.text}")

        # The pause makes the stream easier to watch in Docker, Prometheus and
        # Grafana. Lower --sleep when you want to fill the Evidently window faster.
        time.sleep(sleep_seconds)


@click.command()
@click.option(
    "--input",
    "input_path",
    type=click.Path(path_type=Path, dir_okay=False),
    default=DEFAULT_DATA_PATH,
    show_default=True,
    help="Path to the green taxi Parquet file used as live traffic.",
)
@click.option(
    "--url",
    default=DEFAULT_URL,
    show_default=True,
    help="Prediction API endpoint that receives each sampled row.",
)
@click.option(
    "--sleep",
    "sleep_seconds",
    type=float,
    default=1.0,
    show_default=True,
    help="Seconds to wait between requests.",
)
@click.option(
    "--limit",
    type=int,
    default=None,
    help="Maximum number of rows to send. Omit to stream all sampled rows.",
)
def main(input_path, url, sleep_seconds, limit):
    """Send sampled taxi rows through the local monitoring stack."""
    # Import pandas inside the command so Click can render --help even before
    # you have installed every data processing dependency.
    import pandas as pd

    if not input_path.exists():
        raise click.ClickException(
            f"{input_path} does not exist. Download it with the command in "
            "03-prometheus-grafana-docker-compose.md or 04-run-and-interpret-monitoring.md."
        )

    # Read the raw public data, clean it to match the API schema, then skip the
    # early rows so current traffic is separate from the reference slice.
    df = pd.read_parquet(input_path)

    # The reference CSV bundled with Evidently comes from earlier rows of the
    # same source dataset. Skipping ahead keeps the live stream distinct enough
    # to make the monitoring comparison more meaningful.
    current_df = prepare_features(df).iloc[29000:]
    send_rows(current_df, url, sleep_seconds, limit)


if __name__ == "__main__":
    main()
