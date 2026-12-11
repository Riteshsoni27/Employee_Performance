import os, io, secrets, sqlite3, datetime as dt
from functools import wraps
import pandas as pd
from flask import Flask, render_template, request, redirect, url_for, session, flash, abort, jsonify, Response
from werkzeug.security import generate_password_hash, check_password_hash
import database as db
from database import q, ex, compute_score
import insights as ai

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-change-me")
db.init_db(); ai.ensure_model()

# Authority levels: each role sees and can change more than the one below it
AUTH = {"employee": 1, "manager": 2, "hr": 3, "admin": 4}

def current_user():
    uid = session.get("uid")
    return q("SELECT * FROM users WHERE id=? AND active=1", (uid,), one=True) if uid else None

def csrf():
    session.setdefault("csrf", secrets.token_hex(16)); return session["csrf"]
app.jinja_env.globals["csrf"] = csrf

@app.before_request
def csrf_protect():
    if request.method == "POST" and session.get("csrf") != (request.form.get("csrf") or request.headers.get("X-CSRF")):
        abort(400)

@app.context_processor
def inject(): return {"user": current_user()}

def access(*roles):
    def deco(f):
        @wraps(f)
        def w(*a, **k):
            u = current_user()
            if not u: return redirect(url_for("login"))
            if u["role"] not in roles and u["role"] != "admin": abort(403)
            return f(*a, **k)
        return w
    return deco

def scope_ids(u):
    if u["role"] == "employee": return [u["id"]]
    if u["role"] == "manager": return [r["id"] for r in q("SELECT id FROM users WHERE manager_id=? AND active=1 AND role='employee'", (u["id"],))]
    return [r["id"] for r in q("SELECT id FROM users WHERE active=1 AND role='employee'")]

def in_scope(uid): return uid in scope_ids(current_user())

# ---------- public + auth ----------
@app.route("/")
def index(): return render_template("index.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    mgrs = q("SELECT id,name,department FROM users WHERE role='manager' AND active=1")
    if request.method == "POST":
        f = request.form; m = q("SELECT * FROM users WHERE id=? AND role='manager'", (f.get("manager_id"),), one=True)
        if not m or len(f.get("password", "")) < 6 or not f.get("name", "").strip(): flash("Enter your name, choose a manager and use a password of 6+ characters.", "err")
        else:
            try:
                ex("INSERT INTO users(name,email,password_hash,role,department,manager_id) VALUES(?,?,?,?,?,?)",
                   (f["name"].strip(), f["email"].strip().lower(), generate_password_hash(f["password"]), "employee", m["department"], m["id"]))
                flash("Account created. Log in to continue.", "ok"); return redirect(url_for("login"))
            except sqlite3.IntegrityError: flash("That email is already registered.", "err")
    return render_template("register.html", mgrs=mgrs)

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = q("SELECT * FROM users WHERE email=? AND active=1", (request.form.get("email", "").strip().lower(),), one=True)
        if u and check_password_hash(u["password_hash"], request.form.get("password", "")):
            session.clear(); session["uid"] = u["id"]; return redirect(url_for("dashboard"))
        flash("Email or password is incorrect.", "err")
    return render_template("login.html")

@app.route("/logout")
def logout(): session.clear(); return redirect(url_for("index"))

@app.route("/dashboard")
@access("employee", "manager", "hr")
def dashboard():
    r = current_user()["role"]
    return redirect(url_for({"employee": "employee_view", "manager": "manager_view"}.get(r, "hr_view")))

# ---------- employee ----------
@app.route("/employee")
@app.route("/employee/<int:uid>")
@access("employee", "manager", "hr")
def employee_view(uid=None):
    u = current_user(); uid = uid or u["id"]
    if uid != u["id"] and not in_scope(uid): abort(403)
    emp = q("SELECT * FROM users WHERE id=?", (uid,), one=True)
    if not emp or emp["role"] != "employee": return redirect(url_for("dashboard"))
    return render_template("employee_dashboard.html", emp=emp, a=ai.analyze(uid), is_self=(uid == u["id"]),
        targets=q("SELECT * FROM targets WHERE user_id=? ORDER BY status, due", (uid,)),
        fb=q("SELECT f.*,u.name mname FROM feedback f LEFT JOIN users u ON u.id=f.manager_id WHERE f.user_id=? ORDER BY f.id DESC LIMIT 5", (uid,)))

@app.route("/target/<int:tid>/progress", methods=["POST"])
@access("employee")
def target_progress(tid):
    u = current_user(); t = q("SELECT * FROM targets WHERE id=? AND user_id=?", (tid, u["id"]), one=True)
    if not t: abort(404)
    p = max(0, min(100, int(request.form.get("progress", 0))))
    ex("UPDATE targets SET progress=?, status=? WHERE id=?", (p, "done" if p == 100 else "active", tid))
    flash(f"Mission complete: +{t['xp']} XP" if p == 100 else "Progress saved.", "ok"); return redirect(url_for("employee_view"))

# ---------- manager ----------
@app.route("/manager")
@access("manager")
def manager_view():
    u = current_user(); ids = scope_ids(u); ov = ai.team_overview(ids)
    team = q(f"SELECT id,name FROM users WHERE id IN ({','.join('?'*len(ids)) or 'NULL'})", ids)
    comp = q(f"SELECT status, COUNT(*) n FROM targets WHERE user_id IN ({','.join('?'*len(ids)) or 'NULL'}) GROUP BY status", ids)
    return render_template("manager_dashboard.html", ov=ov, team=team, ai_insights=ai.group_insights(ov, "team"),
                           missions={r["status"]: r["n"] for r in comp}, month=dt.date.today().strftime("%Y-%m"))

def own_member(uid):
    if not in_scope(int(uid or 0)): abort(403)
    return int(uid)

@app.post("/manager/add_employee")
@access("manager")
def add_employee():
    u = current_user(); f = request.form
    try:
        ex("INSERT INTO users(name,email,password_hash,role,department,manager_id) VALUES(?,?,?,?,?,?)",
           (f["name"].strip(), f["email"].strip().lower(), generate_password_hash(f["password"]), "employee", u["department"] or "General", u["id"]))
        flash("Employee added.", "ok")
    except (sqlite3.IntegrityError, KeyError): flash("Could not add employee. Check the email is new.", "err")
    return redirect(url_for("manager_view"))

@app.post("/manager/deactivate")
@access("manager")
def deactivate():
    ex("UPDATE users SET active=0 WHERE id=?", (own_member(request.form.get("user_id")),)); flash("Employee deactivated.", "ok"); return redirect(url_for("manager_view"))

@app.post("/manager/target")
@access("manager")
def assign_target():
    f = request.form
    ex("INSERT INTO targets(user_id,title,goal,xp,due,created_by) VALUES(?,?,?,?,?,?)",
       (own_member(f.get("user_id")), f["title"], f.get("goal", ""), int(f.get("xp") or 100), f.get("due"), current_user()["id"]))
    flash("Mission assigned.", "ok"); return redirect(url_for("manager_view"))

@app.post("/manager/feedback")
@access("manager")
def give_feedback():
    f = request.form
    ex("INSERT INTO feedback(user_id,manager_id,rating,comment,created) VALUES(?,?,?,?,?)",
       (own_member(f.get("user_id")), current_user()["id"], float(f["rating"]), f["comment"], dt.date.today().isoformat()))
    flash("Feedback sent.", "ok"); return redirect(url_for("manager_view"))

@app.post("/manager/metrics")
@access("manager")
def log_metrics():
    f = request.form; uid = own_member(f.get("user_id"))
    v = [int(f["tasks_assigned"]), int(f["tasks_completed"]), float(f["attendance_pct"]), float(f["target_pct"]), float(f["feedback_rating"]), float(f["workload_hours"])]
    ex("""INSERT INTO metrics(user_id,month,tasks_assigned,tasks_completed,attendance_pct,target_pct,feedback_rating,workload_hours,score)
          VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id,month) DO UPDATE SET tasks_assigned=excluded.tasks_assigned,
          tasks_completed=excluded.tasks_completed, attendance_pct=excluded.attendance_pct, target_pct=excluded.target_pct,
          feedback_rating=excluded.feedback_rating, workload_hours=excluded.workload_hours, score=excluded.score""",
       (uid, f["month"], *v, compute_score(v[1], v[0], v[3], v[2], v[4])))
    flash("Monthly metrics saved. Score recalculated.", "ok"); return redirect(url_for("manager_view"))

# ---------- HR / admin ----------
def org_frame():
    c = db.conn()
    df = pd.read_sql_query("SELECT m.*,u.name,u.department FROM metrics m JOIN users u ON u.id=m.user_id WHERE u.role='employee' AND u.active=1", c); c.close()
    df["task_rate"] = df.tasks_completed / df.tasks_assigned.clip(lower=1) * 100; return df

@app.route("/hr")
@access("hr")
def hr_view():
    df = org_frame(); ids = scope_ids(current_user()); ov = ai.team_overview(ids)
    last = df.month.max(); cur = df[df.month == last]
    trend = df.groupby("month")[["score", "attendance_pct", "workload_hours"]].mean().round(1)
    dept = cur.groupby("department").score.mean().round(1)
    df["quarter"] = pd.PeriodIndex(df.month, freq="M").asfreq("Q").astype(str)
    qt = df.groupby(["quarter", "department"])[["score", "attendance_pct"]].mean().round(1).reset_index().sort_values(["quarter", "department"], ascending=[False, True])
    need = {}
    for o in ov:
        for t in o["training"]: need[t] = need.get(t, 0) + 1
    users = q("SELECT id,name,email,role,department FROM users WHERE active=1 ORDER BY id") if current_user()["role"] == "admin" else []
    return render_template("hr_dashboard.html", total=len(ids), avg=round(cur.score.mean(), 1), at_risk=sum(o["risk"] == "high" for o in ov), last=last,
        trend=trend.reset_index().to_dict("list"), dept=dict(dept), need=need, qt=qt.to_dict("records"), ov=ov,
        ai_insights=ai.group_insights(ov, "employee"), model=ai.model_info(), users=users, roles=list(AUTH))

@app.post("/hr/retrain")
@access("hr")
def retrain():
    m = ai.ensure_model(force=True); flash(f"Model retrained on {m['rows']} records.", "ok"); return redirect(url_for("hr_view"))

@app.route("/hr/report.csv")
@access("hr")
def report():
    df = org_frame(); period = request.args.get("period", "monthly")
    if period == "quarterly": df["period"] = pd.PeriodIndex(df.month, freq="M").asfreq("Q").astype(str)
    else: df["period"] = df.month
    out = df.groupby(["period", "department"]).agg(employees=("user_id", "nunique"), avg_score=("score", "mean"), avg_attendance=("attendance_pct", "mean"),
                                                  avg_task_completion=("task_rate", "mean"), avg_weekly_hours=("workload_hours", "mean")).round(1).reset_index()
    return Response(out.to_csv(index=False), mimetype="text/csv", headers={"Content-Disposition": f"attachment; filename={period}_report.csv"})

@app.post("/admin/role")
@access("admin")
def set_role():
    uid, role = int(request.form["user_id"]), request.form["role"]
    if role not in AUTH or uid == current_user()["id"]: abort(400)
    ex("UPDATE users SET role=? WHERE id=?", (role, uid)); flash("Role updated.", "ok"); return redirect(url_for("hr_view"))

# ---------- AI assistant (answers only about people inside the caller's authority) ----------
@app.post("/api/ask")
@access("manager", "hr")
def api_ask():
    return jsonify(answer=ai.ask((request.get_json(silent=True) or {}).get("question", ""), scope_ids(current_user())))

@app.errorhandler(403)
def forbidden(e): return render_template("login.html", denied=True), 403

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
