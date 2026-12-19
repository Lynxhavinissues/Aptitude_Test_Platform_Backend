# Aptitude Test Platform Backend (Python / FastAPI)

REST API built with **FastAPI**, **SQLite (`sqlite3`)**, **PyJWT**, and **bcrypt**.

## Setup & Run

```bash
cd python_backend
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

- API base URL: `http://localhost:8000`
- Interactive Swagger docs: `http://localhost:8000/docs`
- Default host login (configurable in `.env`):
  - Email: `host@aptitude.local`
  - Password: `ChangeMe123!`

## Endpoints

### Auth & Student Details
- `POST /api/auth/student/login` — register/update student details (`collegeName`, `name`, `degree`, `department`, `email`, `phoneNumber`, `programmingProficiency`) and get JWT
- `PUT /api/auth/student/profile` — update logged-in student details
- `POST /api/auth/host/login` — host login with `email` & `password`
- `GET /api/auth/me` — current authenticated user

### Host (`Authorization: Bearer <host_token>`)
- `GET /api/host/questions` — list all MCQs (filters: `category`, `difficulty`, `isActive`)
- `POST /api/host/questions` — upload a single MCQ
- `POST /api/host/questions/bulk` — upload multiple MCQs via JSON array
- `POST /api/host/questions/upload-csv` — upload MCQs via CSV file (form field: `file`)
- `PUT /api/host/questions/{id}` — update an MCQ
- `DELETE /api/host/questions/{id}` — delete an MCQ
- `GET /api/host/students` — list registered students with filters
- `GET /api/host/results` — view test results & scores

### Student Test (`Authorization: Bearer <student_token>`)
- `GET /api/test/questions` — fetch all active MCQs (no `correctOption` exposed)
- `POST /api/test/start` — start or resume a timed test attempt
- `POST /api/test/{attemptId}/answer` — save/update a single answer
- `POST /api/test/{attemptId}/submit` — submit & auto-grade test (optional `{ answers: [...] }`)
- `GET /api/test/my-results` — view student's attempts and scores

See [sample_mcqs.csv](sample_mcqs.csv) for the CSV format.

## Google Sheets Sync (Student Setup Details)

Student initial setup details (`College Name`, `Name`, `Degree`, `Department`, `Email`, `Phone Number`, `Programming Proficiency`) are always saved to SQLite **and** optionally synced to your Google Sheet in the background (non-blocking, so 300 concurrent logins stay fast).

### One-Time Setup
1. Create a Google Sheet and copy its **Sheet ID** from the URL:
   `https://docs.google.com/spreadsheets/d/<SHEET_ID>/edit`
2. In [Google Cloud Console](https://console.cloud.google.com/):
   - Enable the **Google Sheets API** and **Google Drive API**.
   - Create a **Service Account** → download its JSON key.
   - Save the JSON key at `python_backend/credentials/google-service-account.json`.
3. **Share your Google Sheet** (Editor access) with the `client_email` inside that JSON key.
4. Update `python_backend/.env`:
   ```env
   GOOGLE_SHEETS_ENABLED=true
   GOOGLE_SHEETS_SPREADSHEET_ID=<your-sheet-id>
   GOOGLE_SHEETS_WORKSHEET_NAME=Students
   GOOGLE_SHEETS_CREDENTIALS_FILE=./credentials/google-service-account.json
   ```
5. Restart the backend. On the first student login, the backend automatically creates the `Students` tab and header row, then appends new students (or updates existing rows by email).
