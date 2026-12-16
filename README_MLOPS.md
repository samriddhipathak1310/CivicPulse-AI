# CivicPulse AI - MLOps layer

Scope: Impact Score + Random Forest recurrence-risk model (Type D: synthetic data, 2000 rows).

## Run (clone and go)
```bash
git clone https://github.com/samriddhipathak1310/CivicPulse-AI && cd CivicPulse-AI
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-mlops.txt
cp .env.example .env                                      # set SECRET_KEY, ADMIN_PASSWORD

python -m mlops.data_gen            # synthetic data -> data/risk_snapshots.csv (seeded)
python -m mlops.train               # 8 MLflow runs + model registry -> models/risk_model.joblib
mlflow ui --backend-store-uri sqlite:///mlflow.db        # http://localhost:5000
python -m mlops.serve               # risk API on http://localhost:8000
pytest -q                           # 19 tests

curl -X POST localhost:8000/predict-risk -H "Content-Type: application/json" -d @sample.json
```
Docker: `docker compose up --build` (API :8000, MLflow UI :5000).
Web app (YOLOv8): `pip install -r requirements.txt && SECRET_KEY=... ADMIN_PASSWORD=... python app.py`.

Logs: `logs/inference.log` (JSON: request_id, status, latency_ms, model_version).
