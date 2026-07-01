from fastapi import FastAPI, HTTPException, UploadFile, File, Form
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, List
import sqlite3, os, shutil, uuid
from datetime import date, datetime

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory="static"), name="static")
app.mount("/uploads", StaticFiles(directory="static/uploads"), name="uploads")

DB = "db.sqlite3"

def get_db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT,
            period TEXT NOT NULL DEFAULT 'day',
            due_date TEXT,
            image_url TEXT,
            created_at TEXT DEFAULT (datetime('now')),
            teacher_comment TEXT
        );
        CREATE TABLE IF NOT EXISTS task_status (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL,
            done INTEGER DEFAULT 0,
            student_comment TEXT,
            student_image_url TEXT,
            completed_at TEXT,
            FOREIGN KEY (task_id) REFERENCES tasks(id)
        );
        CREATE TABLE IF NOT EXISTS stars (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            delta INTEGER NOT NULL,
            reason TEXT,
            created_at TEXT DEFAULT (datetime('now'))
        );
    """)
    conn.commit()
    conn.close()

init_db()

# ── Pages ──────────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
def teacher_page():
    return FileResponse("templates/teacher.html")

@app.get("/student", response_class=HTMLResponse)
def student_page():
    return FileResponse("templates/student.html")

# ── Tasks ──────────────────────────────────────────────────────────────────────

class TaskIn(BaseModel):
    title: str
    description: Optional[str] = ""
    period: str = "day"
    due_date: Optional[str] = None
    teacher_comment: Optional[str] = ""

@app.post("/api/tasks")
def create_task(task: TaskIn):
    conn = get_db()
    cur = conn.execute(
        "INSERT INTO tasks (title, description, period, due_date, teacher_comment) VALUES (?,?,?,?,?)",
        (task.title, task.description, task.period, task.due_date, task.teacher_comment)
    )
    task_id = cur.lastrowid
    conn.execute("INSERT INTO task_status (task_id) VALUES (?)", (task_id,))
    conn.commit()
    conn.close()
    return {"id": task_id}

@app.get("/api/tasks")
def get_tasks(period: Optional[str] = None):
    conn = get_db()
    query = """
        SELECT t.*, s.done, s.student_comment, s.student_image_url, s.completed_at, s.id as status_id
        FROM tasks t
        LEFT JOIN task_status s ON t.id = s.task_id
    """
    params = []
    if period:
        query += " WHERE t.period = ?"
        params.append(period)
    query += " ORDER BY t.created_at DESC"
    tasks = [dict(r) for r in conn.execute(query, params).fetchall()]
    conn.close()
    return tasks

@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: int):
    conn = get_db()
    conn.execute("DELETE FROM task_status WHERE task_id=?", (task_id,))
    conn.execute("DELETE FROM tasks WHERE id=?", (task_id,))
    conn.commit()
    conn.close()
    return {"ok": True}

# ── Task image upload (teacher) ────────────────────────────────────────────────

@app.post("/api/tasks/{task_id}/image")
async def upload_task_image(task_id: int, file: UploadFile = File(...)):
    ext = file.filename.rsplit(".", 1)[-1]
    filename = f"{uuid.uuid4()}.{ext}"
    path = f"static/uploads/{filename}"
    with open(path, "wb") as f:
        shutil.copyfileobj(file.file, f)
    url = f"/uploads/{filename}"
    conn = get_db()
    conn.execute("UPDATE tasks SET image_url=? WHERE id=?", (url, task_id))
    conn.commit()
    conn.close()
    return {"url": url}

# ── Student completes task ─────────────────────────────────────────────────────

@app.post("/api/tasks/{task_id}/complete")
async def complete_task(
    task_id: int,
    comment: str = Form(""),
    file: Optional[UploadFile] = File(None)
):
    image_url = None
    if file and file.filename:
        ext = file.filename.rsplit(".", 1)[-1]
        filename = f"{uuid.uuid4()}.{ext}"
        path = f"static/uploads/{filename}"
        with open(path, "wb") as f:
            shutil.copyfileobj(file.file, f)
        image_url = f"/uploads/{filename}"

    conn = get_db()
    row = conn.execute("SELECT done FROM task_status WHERE task_id=?", (task_id,)).fetchone()
    already_done = row and row["done"]

    conn.execute("""
        UPDATE task_status
        SET done=1, student_comment=?, student_image_url=?, completed_at=datetime('now')
        WHERE task_id=?
    """, (comment, image_url, task_id))

    if not already_done:
        conn.execute("INSERT INTO stars (delta, reason) VALUES (1, 'Задача выполнена')")

    conn.commit()
    conn.close()
    return {"ok": True}

@app.post("/api/tasks/{task_id}/uncomplete")
def uncomplete_task(task_id: int):
    conn = get_db()
    row = conn.execute("SELECT done FROM task_status WHERE task_id=?", (task_id,)).fetchone()
    was_done = row and row["done"]
    conn.execute("""
        UPDATE task_status SET done=0, student_comment=NULL, student_image_url=NULL, completed_at=NULL
        WHERE task_id=?
    """, (task_id,))
    if was_done:
        conn.execute("INSERT INTO stars (delta, reason) VALUES (-1, 'Задача отменена')")
    conn.commit()
    conn.close()
    return {"ok": True}

# ── Stars ──────────────────────────────────────────────────────────────────────

@app.get("/api/stars")
def get_stars():
    conn = get_db()
    total = conn.execute("SELECT COALESCE(SUM(delta),0) as total FROM stars").fetchone()["total"]
    history = [dict(r) for r in conn.execute("SELECT * FROM stars ORDER BY created_at DESC LIMIT 20").fetchall()]
    conn.close()
    return {"total": total, "history": history}

# ── Progress ───────────────────────────────────────────────────────────────────

@app.get("/api/progress")
def get_progress():
    today = date.today().isoformat()
    conn = get_db()

    total = conn.execute("SELECT COUNT(*) as c FROM tasks").fetchone()["c"]
    done_all = conn.execute("SELECT COUNT(*) as c FROM task_status WHERE done=1").fetchone()["c"]

    today_total = conn.execute(
        "SELECT COUNT(*) as c FROM tasks WHERE due_date=? OR (due_date IS NULL AND period='day')", (today,)
    ).fetchone()["c"]
    today_done = conn.execute(
        """SELECT COUNT(*) as c FROM tasks t
           JOIN task_status s ON t.id=s.task_id
           WHERE s.done=1 AND (t.due_date=? OR (t.due_date IS NULL AND t.period='day'))""", (today,)
    ).fetchone()["c"]

    conn.close()
    return {
        "total": total, "done_all": done_all,
        "today_total": today_total, "today_done": today_done
    }
