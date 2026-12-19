import sqlite3
import bcrypt
from contextlib import contextmanager
from typing import Generator
from app.config import settings


def get_connection() -> sqlite3.Connection:
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(settings.db_path), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA busy_timeout = 30000;")
    return conn


@contextmanager
def db_session() -> Generator[sqlite3.Connection, None, None]:
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with db_session() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              role TEXT NOT NULL CHECK (role IN ('student', 'host')),
              email TEXT NOT NULL UNIQUE,
              password_hash TEXT,
              name TEXT NOT NULL,
              college_name TEXT,
              degree TEXT,
              department TEXT,
              phone_number TEXT,
              programming_proficiency TEXT,
              created_at TEXT NOT NULL DEFAULT (datetime('now')),
              updated_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS questions (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              question_text TEXT NOT NULL,
              option_a TEXT NOT NULL,
              option_b TEXT NOT NULL,
              option_c TEXT NOT NULL,
              option_d TEXT NOT NULL,
              correct_option TEXT NOT NULL CHECK (correct_option IN ('A', 'B', 'C', 'D')),
              category TEXT NOT NULL DEFAULT 'General',
              difficulty TEXT NOT NULL DEFAULT 'Medium',
              marks INTEGER NOT NULL DEFAULT 1 CHECK (marks > 0),
              is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
              created_by INTEGER NOT NULL,
              created_at TEXT NOT NULL DEFAULT (datetime('now')),
              updated_at TEXT NOT NULL DEFAULT (datetime('now')),
              FOREIGN KEY (created_by) REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS test_attempts (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              student_id INTEGER NOT NULL,
              status TEXT NOT NULL DEFAULT 'in_progress' CHECK (status IN ('in_progress', 'submitted')),
              duration_minutes INTEGER NOT NULL,
              total_questions INTEGER NOT NULL DEFAULT 0,
              total_marks INTEGER NOT NULL DEFAULT 0,
              answered_count INTEGER NOT NULL DEFAULT 0,
              correct_count INTEGER NOT NULL DEFAULT 0,
              score INTEGER NOT NULL DEFAULT 0,
              started_at TEXT NOT NULL DEFAULT (datetime('now')),
              expires_at TEXT NOT NULL,
              submitted_at TEXT,
              FOREIGN KEY (student_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS attempt_answers (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              attempt_id INTEGER NOT NULL,
              question_id INTEGER NOT NULL,
              selected_option TEXT NOT NULL CHECK (selected_option IN ('A', 'B', 'C', 'D')),
              is_correct INTEGER,
              answered_at TEXT NOT NULL DEFAULT (datetime('now')),
              UNIQUE (attempt_id, question_id),
              FOREIGN KEY (attempt_id) REFERENCES test_attempts(id) ON DELETE CASCADE,
              FOREIGN KEY (question_id) REFERENCES questions(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_questions_active ON questions(is_active);
            CREATE INDEX IF NOT EXISTS idx_attempts_student ON test_attempts(student_id);
            CREATE INDEX IF NOT EXISTS idx_attempt_answers_attempt ON attempt_answers(attempt_id);
            """
        )

        existing = conn.execute(
            "SELECT id FROM users WHERE role = 'host' AND email = ?",
            (settings.host_email,),
        ).fetchone()

        if not existing:
            pw_hash = bcrypt.hashpw(
                settings.host_password.encode("utf-8"), bcrypt.gensalt()
            ).decode("utf-8")
            conn.execute(
                """
                INSERT INTO users (role, email, password_hash, name)
                VALUES ('host', ?, ?, ?)
                """,
                (settings.host_email, pw_hash, settings.host_name),
            )
