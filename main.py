from fastapi import FastAPI, HTTPException, UploadFile, File, Form
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, List
import sqlite3, os, shutil, uuid
from datetime import date, datetime

app = FastAPI()

# Автоматически создаём папки при старте
os.makedirs("static/uploads", exist_ok=True)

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
    path = "templates/teacher.html" if os.path.exists("templates/teacher.html") else "teacher.html"
    return FileResponse(path)

@app.get("/student", response_class=HTMLResponse)
def student_page():
    path = "templates/student.html" if os.path.exists("templates/student.html") else "student.html"
    return FileResponse(path)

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
