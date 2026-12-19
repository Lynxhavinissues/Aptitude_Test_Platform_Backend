import csv
import io
from typing import Any, Dict, List, Optional, Tuple
from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, UploadFile, status
from app.auth_utils import format_user, require_host
from app.db import db_session
from app.docx_parser import parse_docx_mcqs

router = APIRouter(
    prefix="/api/host",
    tags=["Host MCQ Management & Results"],
    dependencies=[Depends(require_host)],
)

VALID_OPTIONS = ("A", "B", "C", "D")


def normalize_question(raw: Dict[str, Any]) -> Tuple[List[str], Dict[str, Any]]:
    question_text = str(
        raw.get("questionText") or raw.get("question_text") or raw.get("question") or ""
    ).strip()

    options_arr = raw.get("options") if isinstance(raw.get("options"), list) else None
    option_a = str(raw.get("optionA") or raw.get("option_a") or (options_arr[0] if options_arr and len(options_arr) > 0 else "")).strip()
    option_b = str(raw.get("optionB") or raw.get("option_b") or (options_arr[1] if options_arr and len(options_arr) > 1 else "")).strip()
    option_c = str(raw.get("optionC") or raw.get("option_c") or (options_arr[2] if options_arr and len(options_arr) > 2 else "")).strip()
    option_d = str(raw.get("optionD") or raw.get("option_d") or (options_arr[3] if options_arr and len(options_arr) > 3 else "")).strip()

    correct_option = str(
        raw.get("correctOption") or raw.get("correct_option") or raw.get("answer") or ""
    ).strip().upper()
    category = str(raw.get("category") or "General").strip() or "General"
    difficulty = str(raw.get("difficulty") or "Medium").strip() or "Medium"

    marks_raw = raw.get("marks")
    if marks_raw is None or marks_raw == "":
        marks = 1
    else:
        try:
            marks = int(marks_raw)
        except (ValueError, TypeError):
            marks = 0

    is_active_raw = raw.get("isActive") if "isActive" in raw else raw.get("is_active")
    if is_active_raw is None or is_active_raw == "":
        is_active = 1
    elif str(is_active_raw).strip().lower() in ("false", "0", "no"):
        is_active = 0
    else:
        is_active = 1

    errors: List[str] = []
    if not question_text:
        errors.append("questionText is required.")
    if not (option_a and option_b and option_c and option_d):
        errors.append("All four options (optionA, optionB, optionC, optionD) are required.")
    if correct_option not in VALID_OPTIONS:
        errors.append("correctOption must be one of A, B, C, or D.")
    if marks <= 0:
        errors.append("marks must be a positive integer.")

    return errors, {
        "questionText": question_text,
        "optionA": option_a,
        "optionB": option_b,
        "optionC": option_c,
        "optionD": option_d,
        "correctOption": correct_option,
        "category": category,
        "difficulty": difficulty,
        "marks": marks,
        "isActive": is_active,
    }


def format_question(row: Any) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "questionText": row["question_text"],
        "options": {
            "A": row["option_a"],
            "B": row["option_b"],
            "C": row["option_c"],
            "D": row["option_d"],
        },
        "correctOption": row["correct_option"],
        "category": row["category"],
        "difficulty": row["difficulty"],
        "marks": row["marks"],
        "isActive": bool(row["is_active"]),
        "createdBy": row["created_by"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def insert_questions_batch(
    raw_list: List[Dict[str, Any]], host_id: int
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    invalid: List[Dict[str, Any]] = []
    valid: List[Dict[str, Any]] = []

    for idx, item in enumerate(raw_list):
        errors, data = normalize_question(item if isinstance(item, dict) else {})
        if errors:
            invalid.append({"index": idx, "rowNumber": idx + 1, "errors": errors})
        else:
            valid.append(data)

    if not valid:
        return [], invalid

    with db_session() as conn:
        inserted_ids: List[int] = []
        for q in valid:
            cur = conn.execute(
                """
                INSERT INTO questions (
                  question_text, option_a, option_b, option_c, option_d,
                  correct_option, category, difficulty, marks, is_active, created_by
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    q["questionText"],
                    q["optionA"],
                    q["optionB"],
                    q["optionC"],
                    q["optionD"],
                    q["correctOption"],
                    q["category"],
                    q["difficulty"],
                    q["marks"],
                    q["isActive"],
                    host_id,
                ),
            )
            if cur.lastrowid is not None:
                inserted_ids.append(cur.lastrowid)

        placeholders = ",".join("?" for _ in inserted_ids)
        rows = conn.execute(
            f"SELECT * FROM questions WHERE id IN ({placeholders}) ORDER BY id ASC",
            inserted_ids,
        ).fetchall()

    return [format_question(r) for r in rows], invalid


@router.get("/questions")
def list_questions(
    category: Optional[str] = Query(default=None),
    difficulty: Optional[str] = Query(default=None),
    isActive: Optional[bool] = Query(default=None),
) -> Dict[str, Any]:
    clauses: List[str] = []
    params: List[Any] = []

    if category:
        clauses.append("LOWER(category) = LOWER(?)")
        params.append(category.strip())
    if difficulty:
        clauses.append("LOWER(difficulty) = LOWER(?)")
        params.append(difficulty.strip())
    if isActive is not None:
        clauses.append("is_active = ?")
        params.append(1 if isActive else 0)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db_session() as conn:
        rows = conn.execute(
            f"SELECT * FROM questions {where} ORDER BY id DESC", params
        ).fetchall()

    return {"count": len(rows), "questions": [format_question(r) for r in rows]}


@router.post("/questions", status_code=status.HTTP_201_CREATED)
def create_question(
    payload: Dict[str, Any],
    host: Dict[str, Any] = Depends(require_host),
) -> Dict[str, Any]:
    errors, data = normalize_question(payload)
    if errors:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "Validation failed.", "details": errors},
        )

    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO questions (
              question_text, option_a, option_b, option_c, option_d,
              correct_option, category, difficulty, marks, is_active, created_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["questionText"],
                data["optionA"],
                data["optionB"],
                data["optionC"],
                data["optionD"],
                data["correctOption"],
                data["category"],
                data["difficulty"],
                data["marks"],
                data["isActive"],
                host["id"],
            ),
        )
        created = conn.execute(
            "SELECT * FROM questions WHERE id = ?", (cur.lastrowid,)
        ).fetchone()

    return {
        "message": "MCQ uploaded successfully.",
        "question": format_question(created),
    }


@router.post("/questions/bulk", status_code=status.HTTP_201_CREATED)
def bulk_create_questions(
    payload: Any = Body(...),
    host: Dict[str, Any] = Depends(require_host),
) -> Dict[str, Any]:
    raw_list = payload if isinstance(payload, list) else (payload.get("questions") if isinstance(payload, dict) else None)
    if not isinstance(raw_list, list) or len(raw_list) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail='Provide a non-empty array of questions in the body or under "questions".',
        )

    inserted, invalid = insert_questions_batch(raw_list, host["id"])
    if not inserted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "No valid questions found to upload.",
                "failedCount": len(invalid),
                "failed": invalid,
            },
        )

    suffix = f", {len(invalid)} skipped" if invalid else ""
    return {
        "message": f"Uploaded {len(inserted)} MCQ(s){suffix}.",
        "insertedCount": len(inserted),
        "failedCount": len(invalid),
        "failed": invalid,
        "questions": inserted,
    }


@router.post("/questions/upload-csv", status_code=status.HTTP_201_CREATED)
async def upload_questions_csv(
    file: UploadFile = File(...),
    host: Dict[str, Any] = Depends(require_host),
) -> Dict[str, Any]:
    content = await file.read()
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Uploaded CSV exceeds the 5 MB limit.",
        )

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="CSV file must be UTF-8 encoded.",
        )

    reader = csv.DictReader(io.StringIO(text))
    records: List[Dict[str, Any]] = []
    for row in reader:
        normalized_row = {
            (k.strip().lower().replace(" ", "_") if k else ""): (v.strip() if isinstance(v, str) else v)
            for k, v in row.items()
        }
        if any(val for val in normalized_row.values()):
            records.append(normalized_row)

    if not records:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="CSV file is empty or missing data rows.",
        )

    inserted, invalid = insert_questions_batch(records, host["id"])
    if not inserted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "No valid MCQ rows found in the CSV.",
                "failedCount": len(invalid),
                "failed": invalid,
            },
        )

    suffix = f", {len(invalid)} skipped" if invalid else ""
    return {
        "message": f"Uploaded {len(inserted)} MCQ(s) from CSV{suffix}.",
        "insertedCount": len(inserted),
        "failedCount": len(invalid),
        "failed": invalid,
        "questions": inserted,
    }


@router.post("/questions/upload-docx", status_code=status.HTTP_201_CREATED)
async def upload_questions_docx(
    file: UploadFile = File(...),
    host: Dict[str, Any] = Depends(require_host),
) -> Dict[str, Any]:
    filename = (file.filename or "").lower()
    if filename and not filename.endswith(".docx"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please upload a Microsoft Word (.docx) file.",
        )

    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Uploaded Word document exceeds the 10 MB limit.",
        )

    try:
        records = parse_docx_mcqs(content)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Could not read the Word (.docx) document: {exc}",
        )

    if not records:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No MCQs could be detected in the document. Use numbered questions with options A-D and Answer: <A|B|C|D> (or a table).",
        )

    inserted, invalid = insert_questions_batch(records, host["id"])
    if not inserted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "Detected question blocks, but none passed validation.",
                "failedCount": len(invalid),
                "failed": invalid,
            },
        )

    suffix = f", {len(invalid)} skipped" if invalid else ""
    return {
        "message": f"Auto-allocated {len(inserted)} MCQ(s) from Word document{suffix}.",
        "insertedCount": len(inserted),
        "failedCount": len(invalid),
        "failed": invalid,
        "questions": inserted,
    }


@router.put("/questions/{question_id}")
def update_question(question_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    with db_session() as conn:
        existing = conn.execute(
            "SELECT * FROM questions WHERE id = ?", (question_id,)
        ).fetchone()
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Question not found."
            )

        opts = payload.get("options") if isinstance(payload.get("options"), list) else None
        merged = {
            "questionText": payload.get("questionText", payload.get("question_text", existing["question_text"])),
            "optionA": payload.get("optionA", payload.get("option_a", opts[0] if opts and len(opts) > 0 else existing["option_a"])),
            "optionB": payload.get("optionB", payload.get("option_b", opts[1] if opts and len(opts) > 1 else existing["option_b"])),
            "optionC": payload.get("optionC", payload.get("option_c", opts[2] if opts and len(opts) > 2 else existing["option_c"])),
            "optionD": payload.get("optionD", payload.get("option_d", opts[3] if opts and len(opts) > 3 else existing["option_d"])),
            "correctOption": payload.get("correctOption", payload.get("correct_option", existing["correct_option"])),
            "category": payload.get("category", existing["category"]),
            "difficulty": payload.get("difficulty", existing["difficulty"]),
            "marks": payload.get("marks", existing["marks"]),
            "isActive": payload.get("isActive", payload.get("is_active", existing["is_active"])),
        }

        errors, data = normalize_question(merged)
        if errors:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"error": "Validation failed.", "details": errors},
            )

        conn.execute(
            """
            UPDATE questions
            SET question_text = ?,
                option_a = ?,
                option_b = ?,
                option_c = ?,
                option_d = ?,
                correct_option = ?,
                category = ?,
                difficulty = ?,
                marks = ?,
                is_active = ?,
                updated_at = datetime('now')
            WHERE id = ?
            """,
            (
                data["questionText"],
                data["optionA"],
                data["optionB"],
                data["optionC"],
                data["optionD"],
                data["correctOption"],
                data["category"],
                data["difficulty"],
                data["marks"],
                data["isActive"],
                question_id,
            ),
        )
        updated = conn.execute(
            "SELECT * FROM questions WHERE id = ?", (question_id,)
        ).fetchone()

    return {"message": "MCQ updated successfully.", "question": format_question(updated)}


@router.delete("/questions")
def delete_all_questions() -> Dict[str, Any]:
    with db_session() as conn:
        count = conn.execute("SELECT COUNT(*) AS count FROM questions").fetchone()["count"]
        conn.execute("DELETE FROM attempt_answers")
        conn.execute("DELETE FROM questions")
        conn.execute(
            "DELETE FROM sqlite_sequence WHERE name IN ('questions', 'attempt_answers')"
        )
    return {
        "message": f"Deleted all {count} MCQ(s).",
        "deletedCount": count,
    }


@router.delete("/questions/{question_id}")
def delete_question(question_id: int) -> Dict[str, Any]:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM questions WHERE id = ?", (question_id,))
        if cur.rowcount == 0:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Question not found."
            )
    return {"message": "MCQ deleted successfully."}


@router.get("/students")
def list_students(
    collegeName: Optional[str] = Query(default=None),
    department: Optional[str] = Query(default=None),
    degree: Optional[str] = Query(default=None),
    programmingProficiency: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    clauses = ["role = 'student'"]
    params: List[Any] = []

    if collegeName:
        clauses.append("LOWER(college_name) LIKE LOWER(?)")
        params.append(f"%{collegeName.strip()}%")
    if department:
        clauses.append("LOWER(department) LIKE LOWER(?)")
        params.append(f"%{department.strip()}%")
    if degree:
        clauses.append("LOWER(degree) LIKE LOWER(?)")
        params.append(f"%{degree.strip()}%")
    if programmingProficiency:
        clauses.append("LOWER(programming_proficiency) = LOWER(?)")
        params.append(programmingProficiency.strip())
    if search:
        term = f"%{search.strip()}%"
        clauses.append(
            "(LOWER(name) LIKE LOWER(?) OR LOWER(email) LIKE LOWER(?) OR phone_number LIKE ?)"
        )
        params.extend([term, term, term])

    with db_session() as conn:
        rows = conn.execute(
            f"""
            SELECT id, role, email, name, college_name, degree, department,
                   phone_number, programming_proficiency, created_at, updated_at
            FROM users
            WHERE {' AND '.join(clauses)}
            ORDER BY created_at DESC
            """,
            params,
        ).fetchall()

    return {"count": len(rows), "students": [format_user(r) for r in rows]}


@router.get("/results")
def list_results(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    collegeName: Optional[str] = Query(default=None),
    department: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    clauses: List[str] = []
    params: List[Any] = []

    if status_filter in ("in_progress", "submitted"):
        clauses.append("ta.status = ?")
        params.append(status_filter)
    if collegeName:
        clauses.append("LOWER(u.college_name) LIKE LOWER(?)")
        params.append(f"%{collegeName.strip()}%")
    if department:
        clauses.append("LOWER(u.department) LIKE LOWER(?)")
        params.append(f"%{department.strip()}%")

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db_session() as conn:
        rows = conn.execute(
            f"""
            SELECT
              ta.id AS attempt_id,
              ta.status,
              ta.duration_minutes,
              ta.total_questions,
              ta.total_marks,
              ta.answered_count,
              ta.correct_count,
              ta.score,
              ta.started_at,
              ta.expires_at,
              ta.submitted_at,
              u.id AS student_id,
              u.name,
              u.email,
              u.college_name,
              u.degree,
              u.department,
              u.phone_number,
              u.programming_proficiency
            FROM test_attempts ta
            JOIN users u ON u.id = ta.student_id
            {where}
            ORDER BY ta.score DESC, ta.submitted_at ASC, ta.id DESC
            """,
            params,
        ).fetchall()

    results = [
        {
            "attemptId": r["attempt_id"],
            "status": r["status"],
            "durationMinutes": r["duration_minutes"],
            "totalQuestions": r["total_questions"],
            "totalMarks": r["total_marks"],
            "answeredCount": r["answered_count"],
            "correctCount": r["correct_count"],
            "score": r["score"],
            "percentage": (
                round((r["score"] / r["total_marks"]) * 100, 2)
                if r["total_marks"] > 0
                else 0
            ),
            "startedAt": r["started_at"],
            "expiresAt": r["expires_at"],
            "submittedAt": r["submitted_at"],
            "student": {
                "id": r["student_id"],
                "name": r["name"],
                "email": r["email"],
                "collegeName": r["college_name"],
                "degree": r["degree"],
                "department": r["department"],
                "phoneNumber": r["phone_number"],
                "programmingProficiency": r["programming_proficiency"],
            },
        }
        for r in rows
    ]
    return {"count": len(results), "results": results}
