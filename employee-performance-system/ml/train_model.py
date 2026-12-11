"""Trains a model that predicts NEXT month's score from this month's signals.
Run `python ml/train_model.py` any time; HR can also retrain from the dashboard."""
import os, sys, joblib, pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from sklearn.ensemble import RandomForestRegressor
from sklearn.model_selection import cross_val_score
import database as db

PATH = os.path.join(ROOT, "ml", "model.pkl")
FEATS = ["task_rate", "target_pct", "attendance_pct", "feedback_rating", "workload_hours", "score"]

def add_features(df):
    df["task_rate"] = (df.tasks_completed / df.tasks_assigned.clip(lower=1) * 100).round(1)
    return df

def dataset():
    c = db.conn(); df = pd.read_sql_query("SELECT * FROM metrics ORDER BY user_id, month", c); c.close()
    df = add_features(df); df["next_score"] = df.groupby("user_id").score.shift(-1)
    os.makedirs(os.path.join(ROOT, "data"), exist_ok=True)
    df.drop(columns=["next_score"]).to_csv(os.path.join(ROOT, "data", "employee_data.csv"), index=False)
    return df.dropna(subset=["next_score"])

def train():
    df = dataset(); X, y = df[FEATS], df.next_score
    m = RandomForestRegressor(n_estimators=200, min_samples_leaf=2, random_state=42)
    r2 = float(cross_val_score(m, X, y, cv=5, scoring="r2").mean()) if len(df) >= 25 else None
    m.fit(X, y)
    obj = dict(model=m, feats=FEATS, importance=dict(zip(FEATS, map(float, m.feature_importances_))), r2=r2, rows=len(df))
    joblib.dump(obj, PATH); return obj

def load():
    return joblib.load(PATH) if os.path.exists(PATH) else None

if __name__ == "__main__":
    db.init_db(); o = train(); print(f"Trained on {o['rows']} rows, cross-validated R2 = {o['r2']}")
