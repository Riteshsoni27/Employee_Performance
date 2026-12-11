# Performance Hub: Employee Performance Analysis System

Flask + SQLite (MySQL-ready) + Pandas + scikit-learn + Chart.js.

## Run it
```
pip install -r requirements.txt
python app.py          # open http://127.0.0.1:5000
```
First run creates `epas.db`, seeds 12 months of demo data for 12 employees, and trains the ML model.

| Role     | Email            | Password   |
|----------|------------------|------------|
| Employee | isha@epas.com    | pass123    |
| Manager  | maya@epas.com    | manager123 |
| HR       | hr@epas.com      | hr123      |
| Admin    | admin@epas.com   | admin123   |

## Authority levels
1 Employee: own data only. 2 Manager: own team only (targets, feedback, metrics, add/deactivate staff).
3 HR: all employees (read), reports, model retraining. 4 Admin: everything, plus role assignment.
The AI assistant and insights are scoped by the same rules.

## Score and levels
Score = 35% task completion + 25% target achievement + 20% attendance + 20% manager feedback (see `WEIGHTS` in `database.py`).
XP = 2 x monthly scores + 5 per completed task + mission XP. Six levels: Rookie to Legend.

## AI features
- Forecast: random forest predicts next month's score (`ml/train_model.py`).
- Explainable insights: trend slopes on score, workload and attendance, each with a "How the AI reached this" trace.
- Team and organisation insights: high-risk people, declining departments, overload, top training need.
- Ask the analyst: keyword Q&A restricted to the caller's scope. Swap `insights.ask()` for an LLM call later.

## Before real use
- Replace the demo data with real records, then retrain (HR dashboard button or `python ml/train_model.py`).
- Set `SECRET_KEY`, run behind HTTPS with gunicorn, and add rate limiting on login.
- Treat forecasts as decision support only; document how employee data is used and who can see it.
- MySQL: replace `conn/q/ex` in `database.py` with mysql-connector or SQLAlchemy and change `?` to `%s`.
