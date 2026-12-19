const express = require('express');
const multer = require('multer');
const db = require('../db');
const { authenticate, requireRole, formatUser } = require('../middleware/auth');
const { parseCsv } = require('../utils/csv');

const router = express.Router();

const upload = multer({
  storage: multer.memoryStorage(),
  limits: { fileSize: 5 * 1024 * 1024 }, // 5 MB
});

const VALID_OPTIONS = ['A', 'B', 'C', 'D'];

function normalizeQuestionPayload(raw) {
  const questionText = String(raw.questionText ?? raw.question_text ?? raw.question ?? '').trim();
  const optionA = String(raw.optionA ?? raw.option_a ?? '').trim();
  const optionB = String(raw.optionB ?? raw.option_b ?? '').trim();
  const optionC = String(raw.optionC ?? raw.option_c ?? '').trim();
  const optionD = String(raw.optionD ?? raw.option_d ?? '').trim();

  // Also support options array: { options: ["...", "...", "...", "..."] }
  const optionsArr = Array.isArray(raw.options) ? raw.options : null;
  const resolvedA = optionA || (optionsArr?.[0] !== undefined ? String(optionsArr[0]).trim() : '');
  const resolvedB = optionB || (optionsArr?.[1] !== undefined ? String(optionsArr[1]).trim() : '');
  const resolvedC = optionC || (optionsArr?.[2] !== undefined ? String(optionsArr[2]).trim() : '');
  const resolvedD = optionD || (optionsArr?.[3] !== undefined ? String(optionsArr[3]).trim() : '');

  const correctOption = String(raw.correctOption ?? raw.correct_option ?? raw.answer ?? '')
    .trim()
    .toUpperCase();
  const category = String(raw.category ?? 'General').trim() || 'General';
  const difficulty = String(raw.difficulty ?? 'Medium').trim() || 'Medium';
  const marksRaw = raw.marks === undefined || raw.marks === '' ? 1 : Number(raw.marks);
  const isActiveRaw = raw.isActive ?? raw.is_active;
  const isActive =
    isActiveRaw === undefined || isActiveRaw === ''
      ? 1
      : String(isActiveRaw).toLowerCase() === 'false' || Number(isActiveRaw) === 0
      ? 0
      : 1;

  const errors = [];
  if (!questionText) errors.push('questionText is required.');
  if (!resolvedA || !resolvedB || !resolvedC || !resolvedD) {
    errors.push('All four options (optionA, optionB, optionC, optionD) are required.');
  }
  if (!VALID_OPTIONS.includes(correctOption)) {
    errors.push('correctOption must be one of A, B, C, or D.');
  }
  if (!Number.isInteger(marksRaw) || marksRaw <= 0) {
    errors.push('marks must be a positive integer.');
  }

  return {
    errors,
    data: {
      questionText,
      optionA: resolvedA,
      optionB: resolvedB,
      optionC: resolvedC,
      optionD: resolvedD,
      correctOption,
      category,
      difficulty,
      marks: marksRaw,
      isActive,
    },
  };
}

function formatQuestion(row) {
  return {
    id: row.id,
    questionText: row.question_text,
    options: {
      A: row.option_a,
      B: row.option_b,
      C: row.option_c,
      D: row.option_d,
    },
    correctOption: row.correct_option,
    category: row.category,
    difficulty: row.difficulty,
    marks: row.marks,
    isActive: Boolean(row.is_active),
    createdBy: row.created_by,
    createdAt: row.created_at,
    updatedAt: row.updated_at,
  };
}

// All host routes require an authenticated host account
router.use(authenticate, requireRole('host'));

/**
 * GET /api/host/questions
 * List all MCQs (including inactive ones).
 */
router.get('/questions', (req, res) => {
  const clauses = [];
  const params = [];

  if (req.query.category) {
    clauses.push('LOWER(category) = LOWER(?)');
    params.push(String(req.query.category).trim());
  }
  if (req.query.difficulty) {
    clauses.push('LOWER(difficulty) = LOWER(?)');
    params.push(String(req.query.difficulty).trim());
  }
  if (req.query.isActive !== undefined) {
    const activeVal = String(req.query.isActive).toLowerCase() === 'true' || req.query.isActive === '1' ? 1 : 0;
    clauses.push('is_active = ?');
    params.push(activeVal);
  }

  const where = clauses.length ? `WHERE ${clauses.join(' AND ')}` : '';
  const rows = db
    .prepare(`SELECT * FROM questions ${where} ORDER BY id DESC`)
    .all(...params);

  return res.json({
    count: rows.length,
    questions: rows.map(formatQuestion),
  });
});

/**
 * POST /api/host/questions
 * Upload a single MCQ. Immediately reflects for students if active.
 */
router.post('/questions', (req, res) => {
  const { errors, data } = normalizeQuestionPayload(req.body || {});
  if (errors.length > 0) {
    return res.status(400).json({ error: 'Validation failed.', details: errors });
  }

  const result = db
    .prepare(
      `INSERT INTO questions (
         question_text, option_a, option_b, option_c, option_d,
         correct_option, category, difficulty, marks, is_active, created_by
       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
    )
    .run(
      data.questionText,
      data.optionA,
      data.optionB,
      data.optionC,
      data.optionD,
      data.correctOption,
      data.category,
      data.difficulty,
      data.marks,
      data.isActive,
      req.user.id
    );

  const created = db.prepare('SELECT * FROM questions WHERE id = ?').get(result.lastInsertRowid);
  return res.status(201).json({
    message: 'MCQ uploaded successfully.',
    question: formatQuestion(created),
  });
});

/**
 * Helper to bulk insert validated questions inside a transaction.
 */
function insertQuestionsBatch(rawList, hostId) {
  const invalid = [];
  const valid = [];

  rawList.forEach((item, index) => {
    const { errors, data } = normalizeQuestionPayload(item || {});
    if (errors.length > 0) {
      invalid.push({ index, rowNumber: index + 1, errors });
    } else {
      valid.push(data);
    }
  });

  if (valid.length === 0) {
    return { inserted: [], invalid };
  }

  const insertStmt = db.prepare(
    `INSERT INTO questions (
       question_text, option_a, option_b, option_c, option_d,
       correct_option, category, difficulty, marks, is_active, created_by
     ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
  );

  const insertedIds = [];
  db.exec('BEGIN');
  try {
    for (const q of valid) {
      const result = insertStmt.run(
        q.questionText,
        q.optionA,
        q.optionB,
        q.optionC,
        q.optionD,
        q.correctOption,
        q.category,
        q.difficulty,
        q.marks,
        q.isActive,
        hostId
      );
      insertedIds.push(Number(result.lastInsertRowid));
    }
    db.exec('COMMIT');
  } catch (err) {
    db.exec('ROLLBACK');
    throw err;
  }

  const placeholders = insertedIds.map(() => '?').join(',');
  const rows = db
    .prepare(`SELECT * FROM questions WHERE id IN (${placeholders}) ORDER BY id ASC`)
    .all(...insertedIds);

  return { inserted: rows.map(formatQuestion), invalid };
}

/**
 * POST /api/host/questions/bulk
 * Upload multiple MCQs via JSON array ({ questions: [...] } or direct array).
 */
router.post('/questions/bulk', (req, res) => {
  const rawList = Array.isArray(req.body) ? req.body : req.body?.questions;
  if (!Array.isArray(rawList) || rawList.length === 0) {
    return res.status(400).json({
      error: 'Provide a non-empty array of questions in the request body or under "questions".',
    });
  }

  const { inserted, invalid } = insertQuestionsBatch(rawList, req.user.id);
  if (inserted.length === 0) {
    return res.status(400).json({
      error: 'No valid questions found to upload.',
      failedCount: invalid.length,
      failed: invalid,
    });
  }

  return res.status(201).json({
    message: `Uploaded ${inserted.length} MCQ(s)${invalid.length ? `, ${invalid.length} skipped` : ''}.`,
    insertedCount: inserted.length,
    failedCount: invalid.length,
    failed: invalid,
    questions: inserted,
  });
});

/**
 * POST /api/host/questions/upload-csv
 * Upload MCQs via a CSV file (multipart/form-data with field name "file").
 * Expected CSV headers:
 *   question_text,option_a,option_b,option_c,option_d,correct_option,category,difficulty,marks,is_active
 */
router.post('/questions/upload-csv', upload.single('file'), (req, res) => {
  if (!req.file) {
    return res.status(400).json({ error: 'CSV file is required under form-data field "file".' });
  }

  const csvText = req.file.buffer.toString('utf8');
  const records = parseCsv(csvText);

  if (records.length === 0) {
    return res.status(400).json({ error: 'CSV file is empty or missing data rows.' });
  }

  const { inserted, invalid } = insertQuestionsBatch(records, req.user.id);
  if (inserted.length === 0) {
    return res.status(400).json({
      error: 'No valid MCQ rows found in the CSV.',
      failedCount: invalid.length,
      failed: invalid,
    });
  }

  return res.status(201).json({
    message: `Uploaded ${inserted.length} MCQ(s) from CSV${invalid.length ? `, ${invalid.length} skipped` : ''}.`,
    insertedCount: inserted.length,
    failedCount: invalid.length,
    failed: invalid,
    questions: inserted,
  });
});

/**
 * PUT /api/host/questions/:id
 * Update an existing MCQ.
 */
router.put('/questions/:id', (req, res) => {
  const id = Number(req.params.id);
  if (!Number.isInteger(id) || id <= 0) {
    return res.status(400).json({ error: 'Invalid question id.' });
  }

  const existing = db.prepare('SELECT * FROM questions WHERE id = ?').get(id);
  if (!existing) {
    return res.status(404).json({ error: 'Question not found.' });
  }

  const merged = {
    questionText: req.body?.questionText ?? req.body?.question_text ?? existing.question_text,
    optionA: req.body?.optionA ?? req.body?.option_a ?? req.body?.options?.[0] ?? existing.option_a,
    optionB: req.body?.optionB ?? req.body?.option_b ?? req.body?.options?.[1] ?? existing.option_b,
    optionC: req.body?.optionC ?? req.body?.option_c ?? req.body?.options?.[2] ?? existing.option_c,
    optionD: req.body?.optionD ?? req.body?.option_d ?? req.body?.options?.[3] ?? existing.option_d,
    correctOption: req.body?.correctOption ?? req.body?.correct_option ?? existing.correct_option,
    category: req.body?.category ?? existing.category,
    difficulty: req.body?.difficulty ?? existing.difficulty,
    marks: req.body?.marks ?? existing.marks,
    isActive: req.body?.isActive ?? req.body?.is_active ?? existing.is_active,
  };

  const { errors, data } = normalizeQuestionPayload(merged);
  if (errors.length > 0) {
    return res.status(400).json({ error: 'Validation failed.', details: errors });
  }

  db.prepare(
    `UPDATE questions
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
     WHERE id = ?`
  ).run(
    data.questionText,
    data.optionA,
    data.optionB,
    data.optionC,
    data.optionD,
    data.correctOption,
    data.category,
    data.difficulty,
    data.marks,
    data.isActive,
    id
  );

  const updated = db.prepare('SELECT * FROM questions WHERE id = ?').get(id);
  return res.json({
    message: 'MCQ updated successfully.',
    question: formatQuestion(updated),
  });
});

/**
 * DELETE /api/host/questions/:id
 * Delete an MCQ.
 */
router.delete('/questions/:id', (req, res) => {
  const id = Number(req.params.id);
  if (!Number.isInteger(id) || id <= 0) {
    return res.status(400).json({ error: 'Invalid question id.' });
  }

  const info = db.prepare('DELETE FROM questions WHERE id = ?').run(id);
  if (info.changes === 0) {
    return res.status(404).json({ error: 'Question not found.' });
  }

  return res.json({ message: 'MCQ deleted successfully.' });
});

/**
 * GET /api/host/students
 * View all registered students with optional filtering.
 */
router.get('/students', (req, res) => {
  const clauses = ["role = 'student'"];
  const params = [];

  if (req.query.collegeName) {
    clauses.push('LOWER(college_name) LIKE LOWER(?)');
    params.push(`%${String(req.query.collegeName).trim()}%`);
  }
  if (req.query.department) {
    clauses.push('LOWER(department) LIKE LOWER(?)');
    params.push(`%${String(req.query.department).trim()}%`);
  }
  if (req.query.degree) {
    clauses.push('LOWER(degree) LIKE LOWER(?)');
    params.push(`%${String(req.query.degree).trim()}%`);
  }
  if (req.query.programmingProficiency) {
    clauses.push('LOWER(programming_proficiency) = LOWER(?)');
    params.push(String(req.query.programmingProficiency).trim());
  }
  if (req.query.search) {
    const term = `%${String(req.query.search).trim()}%`;
    clauses.push('(LOWER(name) LIKE LOWER(?) OR LOWER(email) LIKE LOWER(?) OR phone_number LIKE ?)');
    params.push(term, term, term);
  }

  const rows = db
    .prepare(
      `SELECT id, role, email, name, college_name, degree, department,
              phone_number, programming_proficiency, created_at, updated_at
       FROM users
       WHERE ${clauses.join(' AND ')}
       ORDER BY created_at DESC`
    )
    .all(...params);

  return res.json({
    count: rows.length,
    students: rows.map(formatUser),
  });
});

/**
 * GET /api/host/results
 * View all student test attempts and scores.
 */
router.get('/results', (req, res) => {
  const clauses = [];
  const params = [];

  if (req.query.status && ['in_progress', 'submitted'].includes(req.query.status)) {
    clauses.push('ta.status = ?');
    params.push(req.query.status);
  }
  if (req.query.collegeName) {
    clauses.push('LOWER(u.college_name) LIKE LOWER(?)');
    params.push(`%${String(req.query.collegeName).trim()}%`);
  }
  if (req.query.department) {
    clauses.push('LOWER(u.department) LIKE LOWER(?)');
    params.push(`%${String(req.query.department).trim()}%`);
  }

  const where = clauses.length ? `WHERE ${clauses.join(' AND ')}` : '';
  const rows = db
    .prepare(
      `SELECT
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
       ${where}
       ORDER BY ta.score DESC, ta.submitted_at ASC, ta.id DESC`
    )
    .all(...params);

  const results = rows.map((r) => ({
    attemptId: r.attempt_id,
    status: r.status,
    durationMinutes: r.duration_minutes,
    totalQuestions: r.total_questions,
    totalMarks: r.total_marks,
    answeredCount: r.answered_count,
    correctCount: r.correct_count,
    score: r.score,
    percentage: r.total_marks > 0 ? Number(((r.score / r.total_marks) * 100).toFixed(2)) : 0,
    startedAt: r.started_at,
    expiresAt: r.expires_at,
    submittedAt: r.submitted_at,
    student: {
      id: r.student_id,
      name: r.name,
      email: r.email,
      collegeName: r.college_name,
      degree: r.degree,
      department: r.department,
      phoneNumber: r.phone_number,
      programmingProficiency: r.programming_proficiency,
    },
  }));

  return res.json({
    count: results.length,
    results,
  });
});

module.exports = router;
