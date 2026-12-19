import re
from typing import Any, Dict, Optional
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status
from pydantic import BaseModel
from app.auth_utils import (
    create_access_token,
    format_user,
    get_current_user,
    require_student,
    verify_password,
)
from app.db import db_session
from app.google_sheets import sync_student_to_sheets

router = APIRouter(prefix="/api/auth", tags=["Auth & Student Profile"])

EMAIL_REGEX = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
PHONE_REGEX = re.compile(r"^[+]?[\d\s\-()]{7,20}$")
VALID_PROFICIENCIES = ["Beginner", "Intermediate", "Advanced", "Expert"]


def normalize_proficiency(value: str) -> str:
    trimmed = (value or "").strip()
    for level in VALID_PROFICIENCIES:
        if level.lower() == trimmed.lower():
            return level
    return trimmed


def validate_student_fields(
    college_name: str,
    name: str,
    degree: str,
    department: str,
    email: str,
    phone_number: str,
    programming_proficiency: str,
) -> Dict[str, str]:
    errors = []
    college_name = (college_name or "").strip()
    name = (name or "").strip()
    degree = (degree or "").strip()
    department = (department or "").strip()
    email = (email or "").strip().lower()
    phone_number = (phone_number or "").strip()
    programming_proficiency = normalize_proficiency(programming_proficiency)

    if not college_name:
        errors.append("collegeName is required.")
    if not name:
        errors.append("name is required.")
    if not degree:
        errors.append("degree is required.")
    if not department:
        errors.append("department is required.")
    if not email or not EMAIL_REGEX.match(email):
        errors.append("A valid email is required.")
    if not phone_number or not PHONE_REGEX.match(phone_number):
        errors.append("A valid phoneNumber is required.")
    if not programming_proficiency:
        errors.append("programmingProficiency is required.")

    if errors:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "Validation failed.", "details": errors},
        )

    return {
        "collegeName": college_name,
        "name": name,
        "degree": degree,
        "department": department,
        "email": email,
        "phoneNumber": phone_number,
        "programmingProficiency": programming_proficiency,
    }


class StudentLoginRequest(BaseModel):
    collegeName: str
    name: str
    degree: str
    department: str
    email: str
    phoneNumber: str
    programmingProficiency: str


class StudentProfileUpdateRequest(BaseModel):
    collegeName: Optional[str] = None
    name: Optional[str] = None
    degree: Optional[str] = None
    department: Optional[str] = None
    phoneNumber: Optional[str] = None
    programmingProficiency: Optional[str] = None


class HostLoginRequest(BaseModel):
    email: str
    password: str


@router.post("/student/login")
def student_login(
    payload: StudentLoginRequest,
    response: Response,
    background_tasks: BackgroundTasks,
) -> Dict[str, Any]:
    data = validate_student_fields(
        payload.collegeName,
        payload.name,
        payload.degree,
        payload.department,
        payload.email,
        payload.phoneNumber,
        payload.programmingProficiency,
    )

    with db_session() as conn:
        existing = conn.execute(
            "SELECT * FROM users WHERE email = ?", (data["email"],)
        ).fetchone()

        if existing and existing["role"] == "host":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This email is reserved for a host account. Please use /api/auth/host/login.",
            )

        is_new = existing is None
        if existing:
            conn.execute(
                """
                UPDATE users
                SET name = ?,
                    college_name = ?,
                    degree = ?,
                    department = ?,
                    phone_number = ?,
                    programming_proficiency = ?,
                    updated_at = datetime('now')
                WHERE id = ?
                """,
                (
                    data["name"],
                    data["collegeName"],
                    data["degree"],
                    data["department"],
                    data["phoneNumber"],
                    data["programmingProficiency"],
                    existing["id"],
                ),
            )
            student = conn.execute(
                "SELECT * FROM users WHERE id = ?", (existing["id"],)
            ).fetchone()
        else:
            cur = conn.execute(
                """
                INSERT INTO users (
                  role, email, name, college_name, degree, department,
                  phone_number, programming_proficiency
                ) VALUES ('student', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["email"],
                    data["name"],
                    data["collegeName"],
                    data["degree"],
                    data["department"],
                    data["phoneNumber"],
                    data["programmingProficiency"],
                ),
            )
            student = conn.execute(
                "SELECT * FROM users WHERE id = ?", (cur.lastrowid,)
            ).fetchone()

    formatted_user = format_user(student)
    background_tasks.add_task(sync_student_to_sheets, formatted_user)

    token = create_access_token(student["id"], student["role"], student["email"])
    response.status_code = status.HTTP_201_CREATED if is_new else status.HTTP_200_OK
    return {
        "message": (
            "Student registered and logged in."
            if is_new
            else "Student details updated and logged in."
        ),
        "token": token,
        "user": formatted_user,
    }


@router.put("/student/profile")
def update_student_profile(
    payload: StudentProfileUpdateRequest,
    background_tasks: BackgroundTasks,
    user: Dict[str, Any] = Depends(require_student),
) -> Dict[str, Any]:
    data = validate_student_fields(
        payload.collegeName if payload.collegeName is not None else user["college_name"],
        payload.name if payload.name is not None else user["name"],
        payload.degree if payload.degree is not None else user["degree"],
        payload.department if payload.department is not None else user["department"],
        user["email"],
        payload.phoneNumber if payload.phoneNumber is not None else user["phone_number"],
        (
            payload.programmingProficiency
            if payload.programmingProficiency is not None
            else user["programming_proficiency"]
        ),
    )

    with db_session() as conn:
        conn.execute(
            """
            UPDATE users
            SET name = ?,
                college_name = ?,
                degree = ?,
                department = ?,
                phone_number = ?,
                programming_proficiency = ?,
                updated_at = datetime('now')
            WHERE id = ?
            """,
            (
                data["name"],
                data["collegeName"],
                data["degree"],
                data["department"],
                data["phoneNumber"],
                data["programmingProficiency"],
                user["id"],
            ),
        )
        updated = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()

    formatted_user = format_user(updated)
    background_tasks.add_task(sync_student_to_sheets, formatted_user)
    return {"message": "Student profile updated.", "user": formatted_user}


@router.post("/host/login")
def host_login(payload: HostLoginRequest) -> Dict[str, Any]:
    email = (payload.email or "").strip().lower()
    password = payload.password or ""

    if not email or not password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="email and password are required.",
        )

    with db_session() as conn:
        host = conn.execute(
            "SELECT * FROM users WHERE role = 'host' AND email = ?", (email,)
        ).fetchone()

    if not host or not host["password_hash"] or not verify_password(password, host["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid host email or password.",
        )

    token = create_access_token(host["id"], host["role"], host["email"])
    return {
        "message": "Host logged in successfully.",
        "token": token,
        "user": format_user(host),
    }


@router.get("/me")
def get_me(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return {"user": format_user(user)}
