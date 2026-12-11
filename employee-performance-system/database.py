"""Data layer. SQLite by default (zero setup). Schema is plain SQL, so moving to MySQL means
swapping conn()/q()/ex() for mysql-connector or SQLAlchemy and changing '?' to '%s'."""
import os, sqlite3, random, datetime as dt
from werkzeug.security import generate_password_hash

DB = os.environ.get("EPAS_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "epas.db"))

# How each variable contributes to the 0-100 performance score ("mission variables")
WEIGHTS = {"task_rate": 0.35, "target_pct": 0.25, "attendance_pct": 0.20, "feedback_rating": 0.20}

def compute_score(done, assigned, target, attendance, rating):
    task_rate = min(100, done / max(assigned, 1) * 100)
    return round(WEIGHTS["task_rate"] * task_rate + WEIGHTS["target_pct"] * target
                 + WEIGHTS["attendance_pct"] * attendance + WEIGHTS["feedback_rating"] * rating * 20, 1)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'employee',
  department TEXT, manager_id INTEGER, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS metrics(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, month TEXT NOT NULL,
  tasks_assigned INTEGER, tasks_completed INTEGER, attendance_pct REAL, target_pct REAL,
  feedback_rating REAL, workload_hours REAL, score REAL, UNIQUE(user_id, month));
CREATE TABLE IF NOT EXISTS targets(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, title TEXT NOT NULL, goal TEXT,
  progress INTEGER DEFAULT 0, xp INTEGER DEFAULT 100, due TEXT, status TEXT DEFAULT 'active', created_by INTEGER);
CREATE TABLE IF NOT EXISTS feedback(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, manager_id INTEGER,
  rating REAL, comment TEXT, created TEXT);
"""

def conn():
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row; return c

def q(sql, args=(), one=False):
    c = conn(); rows = c.execute(sql, args).fetchall(); c.close()
    return (rows[0] if rows else None) if one else rows

def ex(sql, args=()):
    c = conn(); cur = c.execute(sql, args); c.commit(); i = cur.lastrowid; c.close(); return i

def init_db():
    c = conn(); c.executescript(SCHEMA); c.commit(); c.close()
    if not q("SELECT 1 FROM users LIMIT 1", one=True): seed()

def months(n=12):
    d = dt.date.today().replace(day=1); out = []
    for _ in range(n):
        out.append(d.strftime("%Y-%m")); d = (d - dt.timedelta(days=1)).replace(day=1)
    return out[::-1]

def seed():
    r = random.Random(7); clip = lambda v, a, b: max(a, min(b, v))
    pw = lambda p: generate_password_hash(p)
    ex("INSERT INTO users(name,email,password_hash,role,department) VALUES(?,?,?,?,?)", ("Site Admin", "admin@epas.com", pw("admin123"), "admin", "Management"))
    ex("INSERT INTO users(name,email,password_hash,role,department) VALUES(?,?,?,?,?)", ("Hannah Brooks", "hr@epas.com", pw("hr123"), "hr", "HR"))
    teams = {"Engineering": ("Maya Rao", ["Arjun Mehta", "Isha Kapoor", "Kabir Shah", "Neha Verma"]),
             "Sales": ("Ravi Nair", ["Sana Iyer", "Dev Malhotra", "Pooja Jain", "Rohan Das"]),
             "Support": ("Elena Costa", ["Tara Singh", "Vikram Joshi", "Anita Roy", "Sameer Khan"])}
    declining = {"Isha Kapoor", "Dev Malhotra", "Vikram Joshi"}
    ms = months()
    for dept, (mgr, emps) in teams.items():
        mid = ex("INSERT INTO users(name,email,password_hash,role,department) VALUES(?,?,?,?,?)",
                 (mgr, mgr.split()[0].lower() + "@epas.com", pw("manager123"), "manager", dept))
        for name in emps:
            uid = ex("INSERT INTO users(name,email,password_hash,role,department,manager_id) VALUES(?,?,?,?,?,?)",
                     (name, name.split()[0].lower() + "@epas.com", pw("pass123"), "employee", dept, mid))
            base = r.uniform(62, 90)
            for i, m in enumerate(ms):
                fall = max(0, i - 8) if name in declining else 0
                ab = base - 4.5 * fall + r.uniform(-3, 3)
                wl = 38 + r.uniform(-3, 3) + (5 * fall if name in declining else 0)
                asg = r.randint(18, 28); done = round(asg * clip(ab / 100 + r.uniform(-.05, .05), .4, 1))
                att = round(clip(ab + 8 + r.uniform(-4, 4), 68, 100), 1); tgt = round(clip(ab + r.uniform(-8, 8), 30, 100), 1)
                rt = round(clip(ab / 20 + r.uniform(-.4, .4), 1.5, 5), 1)
                ex("INSERT INTO metrics(user_id,month,tasks_assigned,tasks_completed,attendance_pct,target_pct,feedback_rating,workload_hours,score) VALUES(?,?,?,?,?,?,?,?,?)",
                   (uid, m, asg, done, att, tgt, rt, round(wl, 1), compute_score(done, asg, tgt, att, rt)))
            for t, g, xp, prog in [("Close quarterly goals", "Hit 90% of assigned quarterly targets", 300, r.choice([100, 100, 60])),
                                   ("Mentor a teammate", "Run four mentoring sessions", 150, r.choice([25, 50, 75])),
                                   ("Skill upgrade", "Finish one certification course", 200, r.choice([0, 40, 100]))]:
                ex("INSERT INTO targets(user_id,title,goal,progress,xp,due,status,created_by) VALUES(?,?,?,?,?,?,?,?)",
                   (uid, t, g, prog, xp, (dt.date.today() + dt.timedelta(days=30)).isoformat(), "done" if prog == 100 else "active", mid))
            ex("INSERT INTO feedback(user_id,manager_id,rating,comment,created) VALUES(?,?,?,?,?)",
               (uid, mid, round(clip(base / 20, 2, 5), 1), "Reliable delivery this quarter. Keep sharing progress early in standups.", dt.date.today().isoformat()))
