from fastapi import FastAPI, HTTPException, Header, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
import sqlite3, os, json

ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin123")
DB_PATH = os.getenv("DB_PATH", "/data/exams.db")

app = FastAPI(title="Exam API - SQLite")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"]
)

os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)

def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def ensure_schema():
    with get_conn() as conn:
        c = conn.cursor()
        c.execute("""
        create table if not exists exams (
          id TEXT primary key default (lower(hex(randomblob(16)))),
          title TEXT,
          duration_minutes INTEGER,
          is_active INTEGER default 0,
          created_at TIMESTAMP default CURRENT_TIMESTAMP
        )
        """)
        c.execute("""
        create table if not exists questions (
          id TEXT primary key default (lower(hex(randomblob(16)))),
          exam_id TEXT,
          type TEXT,
          question TEXT not null,
          options TEXT,
          correct_answer TEXT,
          model_answer TEXT,
          created_at TIMESTAMP default CURRENT_TIMESTAMP
        )
        """)
        c.execute("""
        create table if not exists results (
          id TEXT primary key default (lower(hex(randomblob(16)))),
          exam_id TEXT,
          student_name TEXT,
          student_id TEXT,
          score INTEGER,
          total INTEGER,
          answers TEXT,
          essay_grades TEXT,
          final_score INTEGER,
          final_total INTEGER,
          created_at TIMESTAMP default CURRENT_TIMESTAMP
        )
        """)
        conn.commit()

ensure_schema()

def admin_required(auth: str | None):
    if not auth or not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="unauthorized")
    token = auth.split(" ",1)[1]
    if token != ADMIN_PASSWORD:
        raise HTTPException(status_code=401, detail="unauthorized")

@app.get("/api/exam")
def get_exam():
    with get_conn() as conn:
        ex = conn.execute("select * from exams order by created_at desc limit 1").fetchone()
        if not ex:
            return None
        qs = conn.execute("select * from questions where exam_id=? order by created_at", (ex["id"],)).fetchall()
        def parse_row(r):
            d = dict(r)
            if d.get("options"):
                try: d["options"] = json.loads(d["options"]) 
                except: d["options"] = []
            return d
        return {
            "id": ex["id"],
            "title": ex["title"],
            "duration": ex["duration_minutes"],
            "isActive": bool(ex["is_active"]),
            "questions": [parse_row(q) for q in qs]
        }

@app.post("/api/exam")
def save_exam(payload: dict, authorization: str | None = Header(None)):
    admin_required(authorization)
    title = payload.get("title")
    duration = int(payload.get("duration") or 30)
    questions = payload.get("questions") or []
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("insert into exams(title, duration_minutes, is_active) values(?,?,0)", (title, duration))
        exam_id = cur.lastrowid
        # get id
        eid = conn.execute("select id from exams order by created_at desc limit 1").fetchone()[0]
        for q in questions:
            cur.execute(
                "insert into questions(exam_id,type,question,options,correct_answer,model_answer) values(?,?,?,?,?,?)",
                (eid, q.get("type"), q.get("question"), json.dumps(q.get("options") or []),
                 None if q.get("correctAnswer") is None else str(q.get("correctAnswer")), q.get("modelAnswer"))
            )
        conn.commit()
        return {"id": eid}

@app.post("/api/exam/toggle")
def toggle_exam(payload: dict, authorization: str | None = Header(None)):
    admin_required(authorization)
    is_active = bool(payload.get("isActive"))
    with get_conn() as conn:
        ex = conn.execute("select id from exams order by created_at desc limit 1").fetchone()
        if not ex:
            raise HTTPException(status_code=400, detail="no_exam")
        conn.execute("update exams set is_active=? where id=?", (1 if is_active else 0, ex["id"]))
        conn.commit()
        return {"ok": True}

@app.post("/api/results")
def add_result(payload: dict):
    with get_conn() as conn:
        ex = conn.execute("select id from exams order by created_at desc limit 1").fetchone()
        exam_id = ex["id"] if ex else None
        conn.execute(
            "insert into results(exam_id,student_name,student_id,score,total,answers,final_score,final_total) values(?,?,?,?,?,?,?,?)",
            (
                exam_id,
                payload.get("studentName"), payload.get("studentId"),
                int(payload.get("score") or 0), int(payload.get("total") or 0),
                json.dumps(payload.get("answers") or {}),
                int(payload.get("finalScore") or payload.get("score") or 0),
                int(payload.get("finalTotal") or payload.get("total") or 0)
            )
        )
        conn.commit()
        r = conn.execute("select id from results order by created_at desc limit 1").fetchone()
        return {"id": r["id"]}

@app.get("/api/results")
def list_results(studentId: str | None = Query(default=None), authorization: str | None = Header(None)):
    with get_conn() as conn:
        if studentId:
            r = conn.execute("select * from results where student_id=? order by created_at desc limit 1", (studentId,)).fetchone()
            return dict(r) if r else None
        admin_required(authorization)
        rows = conn.execute("select * from results order by created_at desc").fetchall()
        return [dict(x) for x in rows]

@app.patch("/api/results/{rid}/essay")
def grade_essay(rid: str, payload: dict, authorization: str | None = Header(None)):
    admin_required(authorization)
    with get_conn() as conn:
        conn.execute(
            "update results set essay_grades=?, final_score=?, final_total=? where id=?",
            (json.dumps(payload.get("essayGrades") or {}), int(payload.get("finalScore") or 0), int(payload.get("finalTotal") or 0), rid)
        )
        conn.commit()
        return {"ok": True}

@app.delete("/api/results/{rid}")
def delete_result(rid: str, authorization: str | None = Header(None)):
    admin_required(authorization)
    with get_conn() as conn:
        conn.execute("delete from results where id=?", (rid,))
        conn.commit()
        return {"ok": True}

@app.delete("/api/results")
def clear_results(authorization: str | None = Header(None)):
    admin_required(authorization)
    with get_conn() as conn:
        conn.execute("delete from results")
        conn.commit()
        return {"ok": True}


