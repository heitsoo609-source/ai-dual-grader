"""SQLite 数据层：考试、题目、答卷。零第三方依赖。"""
import sqlite3, json, os, hashlib, time, secrets

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE, "data")
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
DB_PATH = os.path.join(DATA_DIR, "grader.db")

def conn():
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c

def init_db():
    c = conn()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS exams(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      title TEXT NOT NULL, subject TEXT DEFAULT '',
      total_score REAL DEFAULT 100, threshold REAL DEFAULT 2,
      created_at TEXT DEFAULT (datetime('now','localtime')));
    CREATE TABLE IF NOT EXISTS questions(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      exam_id INTEGER NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
      number TEXT NOT NULL, title TEXT DEFAULT '',
      max_score REAL NOT NULL DEFAULT 10,
      reference_answer TEXT DEFAULT '', scoring_points TEXT DEFAULT '',
      sort INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS papers(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      exam_id INTEGER NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
      anon_code TEXT NOT NULL, student_name TEXT DEFAULT '',
      image_path TEXT DEFAULT '', status TEXT DEFAULT 'pending',
      score_a REAL, score_b REAL, final_score REAL,
      detail_a TEXT DEFAULT '', detail_b TEXT DEFAULT '',
      final_detail TEXT DEFAULT '', error TEXT DEFAULT '',
      is_blank INTEGER DEFAULT 0,
      created_at TEXT DEFAULT (datetime('now','localtime')));
    """)
    cols = [r[1] for r in c.execute("PRAGMA table_info(papers)")]
    if "grade_mode" not in cols:  # 五人格模式迁移（旧库自动补列）
        c.execute("ALTER TABLE papers ADD COLUMN grade_mode TEXT DEFAULT 'dual'")
    if "detail_five" not in cols:
        c.execute("ALTER TABLE papers ADD COLUMN detail_five TEXT DEFAULT ''")
    c.commit(); c.close()

def rows(sql, args=()):
    c = conn(); r = [dict(x) for x in c.execute(sql, args)]; c.close(); return r

def one(sql, args=()):
    r = rows(sql, args); return r[0] if r else None

def execute(sql, args=()):
    c = conn(); cur = c.execute(sql, args); c.commit()
    rid = cur.lastrowid; c.close(); return rid

def anon_code(seed=""):
    raw = f"{seed}-{time.time_ns()}-{secrets.token_hex(4)}"
    return "P-" + hashlib.sha256(raw.encode()).hexdigest()[:8].upper()

def paper_public(p):
    if not p: return None
    d = dict(p)
    for k in ("detail_a", "detail_b", "final_detail", "detail_five"):
        try: d[k] = json.loads(d[k]) if d[k] else None
        except Exception: d[k] = None
    return d
