# Aptitude Test Platform Backend

REST API built with Node.js, Express, and SQLite (`node:sqlite`, built into Node 22).

## Features
- **Student onboarding & login** with required details:
  - College Name (`collegeName`)
  - Name (`name`)
  - Degree (`degree`)
  - Department (`department`)
  - Email (`email`)
  - Phone Number (`phoneNumber`)
  - Programming Proficiency (`programmingProficiency`)
- **Host (Admin) MCQ management**:
  - Single MCQ upload (`POST /api/host/questions`)
  - Bulk JSON upload (`POST /api/host/questions/bulk`)
  - Bulk CSV upload (`POST /api/host/questions/upload-csv`, using `multipart/form-data` field `file`)
  - Edit / activate / deactivate / delete MCQs
  - Any active MCQ uploaded by the host immediately reflects for students
  - View registered students and leaderboard/results with filters
- **Student test engine**:
  - Fetch active questions (without exposing `correctOption`)
  - Start or resume a timed test attempt
  - Save individual answers in progress
  - Submit (with optional bulk answers) for automatic grading & score calculation

## Setup

```bash
npm install
npm start
```

Server starts at `http://localhost:4000` (configurable in `.env`).

Default seeded host credentials (from `.env`):
- Email: `host@aptitude.local`
- Password: `ChangeMe123!`

> Update `JWT_SECRET` and `HOST_PASSWORD` in `.env` before deploying.

## API Endpoints

### Auth & Student Details
| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `POST` | `/api/auth/student/login` | Public | Register/update student details & get JWT |
| `PUT` | `/api/auth/student/profile` | Student | Update student profile details |
| `POST` | `/api/auth/host/login` | Public | Host login with email & password |
| `GET` | `/api/auth/me` | Any | Get current authenticated user |

#### Example: Student Login Body
```json
{
  "collegeName": "ABC Institute of Technology",
  "name": "Ravi Kumar",
  "degree": "B.E",
  "department": "Computer Science",
  "email": "ravi@example.com",
  "phoneNumber": "+919876543210",
  "programmingProficiency": "Intermediate"
}
```

### Host Endpoints (`Authorization: Bearer <host_token>`)
| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/host/questions` | List all MCQs (filters: `category`, `difficulty`, `isActive`) |
| `POST` | `/api/host/questions` | Upload a single MCQ |
| `POST` | `/api/host/questions/bulk` | Upload multiple MCQs via JSON |
| `POST` | `/api/host/questions/upload-csv` | Upload MCQs via CSV file (field name: `file`) |
| `PUT` | `/api/host/questions/:id` | Update an MCQ |
| `DELETE` | `/api/host/questions/:id` | Delete an MCQ |
| `GET` | `/api/host/students` | List students (filters: `collegeName`, `department`, `degree`, `programmingProficiency`, `search`) |
| `GET` | `/api/host/results` | List test results & scores (filters: `status`, `collegeName`, `department`) |

#### Example: Single MCQ Body
```json
{
  "questionText": "What is the time complexity of binary search?",
  "optionA": "O(n)",
  "optionB": "O(log n)",
  "optionC": "O(n log n)",
  "optionD": "O(1)",
  "correctOption": "B",
  "category": "Programming",
  "difficulty": "Easy",
  "marks": 1,
  "isActive": true
}
```

See [sample_mcqs.csv](sample_mcqs.csv) for the CSV upload format.

### Student Test Endpoints (`Authorization: Bearer <student_token>`)
| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/test/questions` | Fetch all active MCQs (no answers exposed) |
| `POST` | `/api/test/start` | Start or resume a test attempt |
| `POST` | `/api/test/:attemptId/answer` | Save/update answer (`{ questionId, selectedOption }`) |
| `POST` | `/api/test/:attemptId/submit` | Submit & grade test (optional `{ answers: [...] }`) |
| `GET` | `/api/test/my-results` | View student's attempts and scores |
