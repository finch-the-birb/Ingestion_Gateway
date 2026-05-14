"""Quick smoke check for the local MLflow Tracking Server."""

import mlflow
from mlflow.tracking import MlflowClient

mlflow.set_tracking_uri("http://127.0.0.1:5000")
client = MlflowClient()

exp = client.get_experiment_by_name("CEREBRO_Whisper")
runs = client.search_runs([exp.experiment_id], order_by=["attributes.start_time DESC"])
print(f"experiment_id={exp.experiment_id} total_runs={len(runs)}")
for r in runs:
    ms = r.data.params.get("model_size")
    it = r.data.metrics.get("inference_time")
    wer = r.data.metrics.get("wer")
    print(
        f"  {r.info.run_name:20s} model_size={ms!s:6s} "
        f"inference_time={it:.3f}s wer={wer}"
    )

versions = client.search_model_versions("name='CEREBRO_Whisper'")
print(f"registered versions: {sorted(int(v.version) for v in versions)}")
