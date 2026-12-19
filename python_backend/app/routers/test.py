from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel
from app.auth_utils import require_student
from app.config import settings
from app.db import db_session

router = APIRouter(
    prefix="/api/test",
    tags=["Student Test Engine"],
    dependencies=[Depends(require_student)],
)

VALID_OPTIONS = ("A", "B", "C", "D")


def format_student_question(row: Any) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "questionText": row["question_text"],
        "options": {
            "A": row["option_a"],
            "B": row["option_b"],
            "C": row["option_c"],
            "D": row["option_d"],
        },
        "category": row["category"],
        "difficulty": row["difficulty"],
        "marks": row["marks"],
    }


def format_attempt(row: Any) -> Dict[str, Any]:
    return {
        "attemptId": row["id"],
        "status": row["status"],
        "durationMinutes": row["duration_minutes"],
        "totalQuestions": row["total_questions"],
        "totalMarks": row["total_marks"],
        "answeredCount": row["answered_count"],
        "correctCount": row["correct_count"],
        "score": row["score"],
        "percentage": (
            round((row["score"] / row["total_marks"]) * 100, 2)
            if row["total_marks"] > 0
            else 0
        ),
        "startedAt": row["started_at"],
        "expiresAt": row["expires_at"],
        "submittedAt": row["submitted_at"],
    }


class SaveAnswerRequest(BaseModel):
    questionId: int
    selectedOption: str


class SubmitTestRequest(BaseModel):
    answers: Optional[List[SaveAnswerRequest]] = None


@router.get("/questions")
def get_active_questions() -> Dict[str, Any]:
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT id, question_text, option_a, option_b, option_c, option_d,
                   category, difficulty, marks
            FROM questions
            WHERE is_active = 1
            ORDER BY id ASC
            """
        ).fetchall()

    total_marks = sum(r["marks"] for r in rows)
    return {
        "count": len(rows),
        "totalMarks": total_marks,
        "durationMinutes": settings.default_test_duration_minutes,
        "questions": [format_student_question(r) for r in rows],
    }


@router.post("/start")
def start_test(
    response: Response,
    student: Dict[str, Any] = Depends(require_student),
) -> Dict[str, Any]:
    with db_session() as conn:
        active_questions = conn.execute(
            """
            SELECT id, question_text, option_a, option_b, option_c, option_d,
                   category, difficulty, marks
            FROM questions
            WHERE is_active = 1
            ORDER BY id ASC
            """
        ).fetchall()

        if not active_questions:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No active MCQs are available yet. Please wait for the host to upload questions.",
            )

        existing = conn.execute(
            """
            SELECT * FROM test_attempts
            WHERE student_id = ? AND status = 'in_progress'
            ORDER BY id DESC LIMIT 1
            """,
            (student["id"],),
        ).fetchone()

        if existing:
            saved = conn.execute(
                "SELECT question_id, selected_option FROM attempt_answers WHERE attempt_id = ?",
                (existing["id"],),
            ).fetchall()
            response.status_code = status.HTTP_200_OK
            return {
                "message": "Resuming existing in-progress test attempt.",
                "attempt": format_attempt(existing),
                "savedAnswers": [
                    {
                        "questionId": s["question_id"],
                        "selectedOption": s["selected_option"],
                    }
                    for s in saved
                ],
                "questions": [format_student_question(r) for r in active_questions],
            }

        if not settings.allow_retakes:
            previous = conn.execute(
                """
                SELECT id FROM test_attempts
                WHERE student_id = ? AND status = 'submitted'
                LIMIT 1
                """,
                (student["id"],),
            ).fetchone()
            if previous:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="You have already submitted the test. Retakes are disabled.",
                )

        duration = settings.default_test_duration_minutes
        total_marks = sum(r["marks"] for r in active_questions)
        cur = conn.execute(
            """
            INSERT INTO test_attempts (
              student_id, status, duration_minutes, total_questions, total_marks,
              started_at, expires_at
            ) VALUES (?, 'in_progress', ?, ?, ?, datetime('now'), datetime('now', ?))
            """,
            (
                student["id"],
                duration,
                len(active_questions),
                total_marks,
                f"+{duration} minutes",
            ),
        )
        attempt = conn.execute(
            "SELECT * FROM test_attempts WHERE id = ?", (cur.lastrowid,)
        ).fetchone()

    response.status_code = status.HTTP_201_CREATED
    return {
        "message": "Test started successfully.",
        "attempt": format_attempt(attempt),
        "savedAnswers": [],
        "questions": [format_student_question(r) for r in active_questions],
    }


@router.post("/{attempt_id}/answer")
def save_answer(
    attempt_id: int,
    payload: SaveAnswerRequest,
    student: Dict[str, Any] = Depends(require_student),
) -> Dict[str, Any]:
    selected_option = (payload.selectedOption or "").strip().upper()
    if selected_option not in VALID_OPTIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="selectedOption must be one of A, B, C, or D.",
        )

    with db_session() as conn:
        attempt = conn.execute(
            "SELECT * FROM test_attempts WHERE id = ? AND student_id = ?",
            (attempt_id, student["id"]),
        ).fetchone()

        if not attempt:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Test attempt not found."
            )
        if attempt["status"] != "in_progress":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This test attempt has already been submitted.",
            )

        question = conn.execute(
            "SELECT id FROM questions WHERE id = ? AND is_active = 1",
            (payload.questionId,),
        ).fetchone()
        if not question:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Active question not found.",
            )

        conn.execute(
            """
            INSERT INTO attempt_answers (attempt_id, question_id, selected_option, answered_at)
            VALUES (?, ?, ?, datetime('now'))
            ON CONFLICT (attempt_id, question_id)
            DO UPDATE SET selected_option = excluded.selected_option, answered_at = datetime('now')
            """,
            (attempt_id, payload.questionId, selected_option),
        )

        answered_count = conn.execute(
            "SELECT COUNT(*) AS count FROM attempt_answers WHERE attempt_id = ?",
            (attempt_id,),
        ).fetchone()["count"]

        conn.execute(
            "UPDATE test_attempts SET answered_count = ? WHERE id = ?",
            (answered_count, attempt_id),
        )

    return {
        "message": "Answer saved.",
        "attemptId": attempt_id,
        "questionId": payload.questionId,
        "selectedOption": selected_option,
        "answeredCount": answered_count,
    }


@router.post("/{attempt_id}/submit")
def submit_test(
    attempt_id: int,
    payload: Optional[SubmitTestRequest] = None,
    student: Dict[str, Any] = Depends(require_student),
) -> Dict[str, Any]:
    with db_session() as conn:
        attempt = conn.execute(
            "SELECT * FROM test_attempts WHERE id = ? AND student_id = ?",
            (attempt_id, student["id"]),
        ).fetchone()

        if not attempt:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Test attempt not found."
            )
        if attempt["status"] == "submitted":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This test attempt has already been submitted.",
            )

        if payload and payload.answers:
            for item in payload.answers:
                opt = (item.selectedOption or "").strip().upper()
                if item.questionId <= 0 or opt not in VALID_OPTIONS:
                    continue
                exists = conn.execute(
                    "SELECT id FROM questions WHERE id = ? AND is_active = 1",
                    (item.questionId,),
                ).fetchone()
                if exists:
                    conn.execute(
                        """
                        INSERT INTO attempt_answers (attempt_id, question_id, selected_option, answered_at)
                        VALUES (?, ?, ?, datetime('now'))
                        ON CONFLICT (attempt_id, question_id)
                        DO UPDATE SET selected_option = excluded.selected_option, answered_at = datetime('now')
                        """,
                        (attempt_id, item.questionId, opt),
                    )

        active_stats = conn.execute(
            """
            SELECT COUNT(*) AS total_questions, COALESCE(SUM(marks), 0) AS total_marks
            FROM questions WHERE is_active = 1
            """
        ).fetchone()

        saved_answers = conn.execute(
            """
            SELECT aa.id, aa.selected_option, q.correct_option, q.marks
            FROM attempt_answers aa
            JOIN questions q ON q.id = aa.question_id
            WHERE aa.attempt_id = ?
            """,
            (attempt_id,),
        ).fetchall()

        correct_count = 0
        score = 0
        for ans in saved_answers:
            is_correct = 1 if ans["selected_option"] == ans["correct_option"] else 0
            if is_correct:
                correct_count += 1
                score += ans["marks"]
            conn.execute(
                "UPDATE attempt_answers SET is_correct = ? WHERE id = ?",
                (is_correct, ans["id"]),
            )

        total_questions = max(attempt["total_questions"], active_stats["total_questions"])
        total_marks = max(attempt["total_marks"], active_stats["total_marks"])

        conn.execute(
            """
            UPDATE test_attempts
            SET status = 'submitted',
                total_questions = ?,
                total_marks = ?,
                answered_count = ?,
                correct_count = ?,
                score = ?,
                submitted_at = datetime('now')
            WHERE id = ?
            """,
            (total_questions, total_marks, len(saved_answers), correct_count, score, attempt_id),
        )

        finalized = conn.execute(
            "SELECT * FROM test_attempts WHERE id = ?", (attempt_id,)
        ).fetchone()

    return {
        "message": "Test submitted and evaluated successfully.",
        "result": format_attempt(finalized),
    }


@router.get("/my-results")
def get_my_results(student: Dict[str, Any] = Depends(require_student)) -> Dict[str, Any]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM test_attempts WHERE student_id = ? ORDER BY id DESC",
            (student["id"],),
        ).fetchall()

    return {"count": len(rows), "attempts": [format_attempt(r) for r in rows]}
