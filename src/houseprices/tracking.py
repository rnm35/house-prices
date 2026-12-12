"""Keep a record of each training run with MLflow, in ./mlruns. See them with `mlflow ui`."""

import re
from pathlib import Path
from typing import Any

EXPERIMENT = "house-prices"


def record(
    name: str,
    params: dict[str, Any],
    results: dict[str, dict[str, float]],
    files: list[Path] | None = None,
    store: str = "mlruns",
) -> str:
    """Save one run's settings, scores and files. Returns the run's id."""
    import mlflow

    folder = Path(store).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri(f"sqlite:///{(folder / 'runs.db').as_posix()}")
    if mlflow.get_experiment_by_name(EXPERIMENT) is None:
        mlflow.create_experiment(EXPERIMENT, (folder / "files").as_uri())
    mlflow.set_experiment(EXPERIMENT)
    with mlflow.start_run(run_name=name) as run:
        mlflow.log_params({k: str(v)[:500] for k, v in params.items()})
        mlflow.log_metrics(
            {
                f"{_clean(group)}.{measure}": value
                for group, scores in results.items()
                for measure, value in scores.items()
            }
        )
        for f in files or []:
            if f.is_dir():
                mlflow.log_artifacts(str(f), f.name)
            else:
                mlflow.log_artifact(str(f))
        return run.info.run_id


def _clean(name: str) -> str:
    """MLflow allows only some characters in names."""
    return re.sub(r"[^\w\-. /]", "", name).strip().replace(" ", "_")
