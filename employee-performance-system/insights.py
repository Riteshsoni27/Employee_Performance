"""Analytics + AI layer: scoring breakdown, XP levels, forecasts, explainable insights."""
import numpy as np, pandas as pd
from database import conn, q, WEIGHTS
from ml.train_model import train, load, add_features

LEVELS = [(0, "Rookie"), (1000, "Contributor"), (2000, "Performer"), (3200, "Specialist"), (4500, "Champion"), (6000, "Legend")]
LABEL = {"task_rate": "Task completion", "target_pct": "Target achievement", "attendance_pct": "Attendance", "feedback_rating": "Manager feedback"}
_model = None

def ensure_model(force=False):
    global _model
    _model = train() if force else (load() or train()); return _model

def model_info():
    return _model

def series(uid):
    c = conn(); df = pd.read_sql_query("SELECT * FROM metrics WHERE user_id=? ORDER BY month", c, params=(uid,)); c.close()
    return add_features(df) if len(df) else df

def slope(s):
    s = list(s); return float(np.polyfit(range(len(s)), s, 1)[0]) if len(s) > 1 else 0.0

def xp_for(uid, df):
    done = q("SELECT COALESCE(SUM(xp),0) x FROM targets WHERE user_id=? AND status='done'", (uid,), one=True)["x"]
    return float(df.score.sum() * 2 + df.tasks_completed.sum() * 5 + done) if len(df) else float(done)

def level_info(xp):
    i = max(k for k, (t, _) in enumerate(LEVELS) if xp >= t)
    lo = LEVELS[i][0]; nxt = LEVELS[i + 1][0] if i + 1 < len(LEVELS) else None
    pct = 100 if nxt is None else round((xp - lo) / (nxt - lo) * 100)
    ladder = [dict(name=n, fill=100 if k < i else (pct if k == i else 0)) for k, (_, n) in enumerate(LEVELS)]
    return dict(level=i + 1, name=LEVELS[i][1], xp=int(xp), next=nxt, next_name=LEVELS[i + 1][1] if nxt else None, pct=pct, ladder=ladder)

def predict_next(row):
    m = _model or ensure_model()
    return float(np.clip(m["model"].predict(pd.DataFrame([row[m["feats"]]]))[0], 0, 100))

def analyze(uid):
    df = series(uid)
    if df.empty: return None
    last = df.iloc[-1]; prev = df.iloc[-2] if len(df) > 1 else last
    s3, w3, a3 = slope(df.score.tail(3)), slope(df.workload_hours.tail(3)), slope(df.attendance_pct.tail(3))
    pred = predict_next(last)
    vals = {"task_rate": float(last.task_rate), "target_pct": float(last.target_pct),
            "attendance_pct": float(last.attendance_pct), "feedback_rating": float(last.feedback_rating) * 20}
    contrib = {k: round(WEIGHTS[k] * v, 1) for k, v in vals.items()}
    gap = {k: WEIGHTS[k] * (100 - v) for k, v in vals.items()}; weak = max(gap, key=gap.get)
    ins = []
    if s3 <= -1.5 and w3 >= 1:
        ins.append(dict(tone="risk", title="Performance is falling while workload rises",
            detail=f"Score changed {s3*2:+.1f} points over the last 3 months while weekly hours rose {w3*2:+.1f}.",
            action="Review workload and hold a manager check-in this week.",
            steps=[f"Fitted a trend line to the last 3 months of score ({s3:+.1f} per month).",
                   f"Did the same for weekly hours ({w3:+.1f} per month).",
                   "Both move in opposite directions, which points to overload more than a skills gap.",
                   f"The forecast model expects {pred:.0f} next month."]))
    elif s3 <= -1.5:
        ins.append(dict(tone="watch", title="Performance is declining",
            detail=f"Score changed {s3*2:+.1f} points over the last 3 months with steady workload.",
            action="Hold a 1:1 to find blockers and consider targeted training.",
            steps=[f"Score trend is {s3:+.1f} per month.", f"Workload trend is flat ({w3:+.1f}), so overload is unlikely.",
                   "Look at skills, motivation or unclear priorities instead."]))
    elif s3 >= 1.5:
        ins.append(dict(tone="good", title="Momentum is building",
            detail=f"Score improved {s3*2:+.1f} points over the last 3 months.",
            action="Recognise the progress and offer a stretch target.",
            steps=[f"Score trend is {s3:+.1f} per month.", "Improvement is consistent across recent months."]))
    if df.workload_hours.tail(3).mean() >= 46:
        ins.append(dict(tone="watch", title="Sustained high workload",
            detail=f"Average weekly hours over 3 months: {df.workload_hours.tail(3).mean():.0f}.",
            action="Redistribute tasks or move deadlines to reduce burnout risk.",
            steps=["Averaged the last 3 months of weekly hours.", "Anything above 46 for a full quarter is a known burnout signal."]))
    if last.attendance_pct < 90 or a3 <= -2:
        ins.append(dict(tone="watch", title="Attendance needs attention",
            detail=f"Attendance is {last.attendance_pct:.0f}% and moving {a3:+.1f} per month.",
            action="Ask about schedule or wellbeing blockers.",
            steps=["Compared attendance with the 90% healthy baseline.", "Checked its 3-month direction."]))
    ins.append(dict(tone="good" if gap[weak] < 6 else "watch", title=f"Biggest score driver to improve: {LABEL[weak]}",
        detail=f"{LABEL[weak]} is at {vals[weak]:.0f}/100 and costs {gap[weak]:.1f} score points.",
        action=f"Set a focused mission on {LABEL[weak].lower()} next month.",
        steps=["Multiplied each variable's shortfall by its weight in the score.", f"{LABEL[weak]} has the largest weighted shortfall."]))
    if pred <= last.score - 3:
        ins.append(dict(tone="watch", title="Forecast shows a dip",
            detail=f"Model predicts {pred:.0f} next month versus {last.score:.0f} now.",
            action="Act early: agree priorities and remove blockers.",
            steps=["Fed this month's signals into the trained model.", "Predicted score is at least 3 points lower."]))
    risk = "high" if (pred < 65 or s3 <= -2.5 or (s3 <= -1.5 and w3 >= 1)) else ("medium" if (pred < 75 or s3 <= -1) else "low")
    train_recs = []
    if last.task_rate < 75: train_recs.append(("Time management and prioritisation", "Task completion below 75%"))
    if last.target_pct < 70: train_recs.append(("Goal setting workshop", "Target achievement below 70%"))
    if last.attendance_pct < 92: train_recs.append(("Engagement and wellbeing check-in", "Attendance below 92%"))
    if last.feedback_rating < 3.5: train_recs.append(("Communication and collaboration", "Feedback rating below 3.5"))
    if df.workload_hours.tail(3).mean() >= 46: train_recs.append(("Delegation and workload planning", "Weekly hours above 46"))
    xp = xp_for(uid, df)
    return dict(score=float(last.score), delta=float(last.score - prev.score), pred=round(pred, 1), risk=risk, trend=round(s3, 2),
                tasks_done=int(last.tasks_completed), tasks_assigned=int(last.tasks_assigned), attendance=float(last.attendance_pct),
                target=float(last.target_pct), rating=float(last.feedback_rating), workload=float(last.workload_hours),
                contrib=contrib, weights={k: round(v * 100) for k, v in WEIGHTS.items()}, labels=LABEL, insights=ins,
                training=[dict(name=n, why=w) for n, w in train_recs], level=level_info(xp),
                hist=dict(months=df.month.tolist(), score=df.score.tolist(), workload=df.workload_hours.tolist(),
                          attendance=df.attendance_pct.tolist(), tasks=df.task_rate.tolist()))

def team_overview(ids):
    out = []
    for uid in ids:
        a = analyze(uid); u = q("SELECT name,department FROM users WHERE id=?", (uid,), one=True)
        if a: out.append(dict(id=uid, name=u["name"], dept=u["department"], score=a["score"], pred=a["pred"], risk=a["risk"],
                              trend=a["trend"], level=a["level"], attendance=a["attendance"], workload=a["workload"],
                              training=[t["name"] for t in a["training"]], top=a["insights"][0]["title"]))
    return out

def group_insights(ov, scope="team"):
    ins = []
    hi = [o for o in ov if o["risk"] == "high"]
    if hi:
        ins.append(dict(tone="risk", title=f"{len(hi)} {scope} member(s) at high risk", detail=", ".join(o["name"] for o in hi) + ".",
            action="Schedule check-ins this week, starting with the steepest decline.",
            steps=["Combined each person's 3-month trend, workload trend and forecast.", "High risk means a forecast below 65 or a steep falling trend."]))
    depts = {}
    for o in ov: depts.setdefault(o["dept"], []).append(o["trend"])
    for d, t in depts.items():
        if len(depts) > 1 and np.mean(t) <= -0.8:
            ins.append(dict(tone="watch", title=f"{d} is trending down", detail=f"Average score trend is {np.mean(t):+.1f} per month.",
                action="Review department priorities and staffing.", steps=["Averaged each member's 3-month score trend by department."]))
    over = [o for o in ov if o["workload"] >= 46]
    if over:
        ins.append(dict(tone="watch", title=f"{len(over)} people working 46+ hours a week", detail=", ".join(o["name"] for o in over) + ".",
            action="Rebalance assignments before output drops.", steps=["Looked at latest weekly hours for everyone in scope."]))
    cnt = {}
    for o in ov:
        for t in o["training"]: cnt[t] = cnt.get(t, 0) + 1
    if cnt:
        t, n = max(cnt.items(), key=lambda kv: kv[1])
        ins.append(dict(tone="watch", title=f"Top training need: {t}", detail=f"{n} {scope} member(s) would benefit.",
            action="Book one group session instead of individual courses.", steps=["Counted rule-based training triggers across everyone in scope."]))
    if not ins: ins.append(dict(tone="good", title="No major risks detected", detail="Trends are stable across the group.", action="Keep monthly check-ins going.", steps=["No risk, workload or department signals fired."]))
    return ins

def ask(question, ids):
    ql = question.lower(); ov = team_overview(ids)
    if not ov: return "There are no employees with data in your view yet."
    names = lambda L: ", ".join(f"{o['name']} ({o['score']:.0f})" for o in L) or "nobody"
    if any(w in ql for w in ("risk", "struggl", "support", "help")):
        return "Needing support: " + names([o for o in ov if o["risk"] != "low"])
    if any(w in ql for w in ("top", "best", "strong")): return "Top performers: " + names(sorted(ov, key=lambda o: -o["score"])[:3])
    if "attendance" in ql: return "Lowest attendance: " + ", ".join(f"{o['name']} ({o['attendance']:.0f}%)" for o in sorted(ov, key=lambda o: o["attendance"])[:3])
    if any(w in ql for w in ("workload", "burnout", "overwork", "hours")): return "Highest workload: " + ", ".join(f"{o['name']} ({o['workload']:.0f}h)" for o in sorted(ov, key=lambda o: -o["workload"])[:3])
    if "train" in ql: return "Training needed: " + "; ".join(f"{o['name']}: {', '.join(o['training'])}" for o in ov if o["training"]) 
    return "Try asking about risk, top performers, attendance, workload or training."
