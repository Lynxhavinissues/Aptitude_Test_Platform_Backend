const express = require('express');
const db = require('../db');
const config = require('../config');
const { authenticate, requireRole } = require('../middleware/auth');

const router = express.Router();
const VALID_OPTIONS = ['A', 'B', 'C', 'D'];

function formatStudentQuestion(row) {
  return {
    id: row.id,
    questionText: row.question_text,
    options: {
      A: row.option_a,
      B: row.option_b,
      C: row.option_c,
      D: row.option_d,
    },
    category: row.category,
    difficulty: row.difficulty,
    marks: row.marks,
  };
}

function getActiveQuestions() {
  return db
    .prepare(
      `SELECT id, question_text, option_a, option_b, option_c, option_d,
              category, difficulty, marks
       FROM questions
       WHERE is_active = 1
       ORDER BY id ASC`
    )
    .all();
}

function formatAttempt(row) {
  return {
    attemptId: row.id,
    status: row.status,
    durationMinutes: row.duration_minutes,
    totalQuestions: row.total_questions,
    totalMarks: row.total_marks,
    answeredCount: row.answered_count,
    correctCount: row.correct_count,
    score: row.score,
    percentage: row.total_marks > 0 ? Number(((row.score / row.total_marks) * 100).toFixed(2)) : 0,
    startedAt: row.started_at,
    expiresAt: row.expires_at,
    submittedAt: row.submitted_at,
  };
}

function finalizeAttempt(attemptId) {
  const attempt = db.prepare('SELECT * FROM test_attempts WHERE id = ?').get(attemptId);
  if (!attempt || attempt.status === 'submitted') {
    return attempt;
  }

  const activeStats = db
    .prepare(
      `SELECT COUNT(*) AS total_questions, COALESCE(SUM(marks), 0) AS total_marks
       FROM questions
       WHERE is_active = 1`
    )
    .get();

  const savedAnswers = db
    .prepare(
      `SELECT aa.id, aa.question_id, aa.selected_option, q.correct_option, q.marks
       FROM attempt_answers aa
       JOIN questions q ON q.id = aa.question_id
       WHERE aa.attempt_id = ?`
    )
    .all(attemptId);

  let correctCount = 0;
  let score = 0;

  const updateAnswerStmt = db.prepare(
    'UPDATE attempt_answers SET is_correct = ? WHERE id = ?'
  );

  db.exec('BEGIN');
  try {
    for (const ans of savedAnswers) {
      const isCorrect = ans.selected_option === ans.correct_option ? 1 : 0;
      if (isCorrect) {
        correctCount++;
        score += ans.marks;
      }
      updateAnswerStmt.run(isCorrect, ans.id);
    }

    const totalQuestions = Math.max(attempt.total_questions, activeStats.total_questions);
    const totalMarks = Math.max(attempt.total_marks, activeStats.total_marks);

    db.prepare(
      `UPDATE test_attempts
       SET status = 'submitted',
           total_questions = ?,
           total_marks = ?,
           answered_count = ?,
           correct_count = ?,
           score = ?,
           submitted_at = datetime('now')
       WHERE id = ?`
    ).run(totalQuestions, totalMarks, savedAnswers.length, correctCount, score, attemptId);

    db.exec('COMMIT');
  } catch (err) {
    db.exec('ROLLBACK');
    throw err;
  }

  return db.prepare('SELECT * FROM test_attempts WHERE id = ?').get(attemptId);
}

// All test routes require an authenticated student
router.use(authenticate, requireRole('student'));

/**
 * GET /api/test/questions
 * Returns all currently active MCQs (without correctOption).
 * Any MCQ uploaded by the host immediately appears here.
 */
router.get('/questions', (_req, res) => {
  const rows = getActiveQuestions();
  const totalMarks = rows.reduce((sum, q) => sum + q.marks, 0);

  return res.json({
    count: rows.length,
    totalMarks,
    durationMinutes: config.defaultTestDurationMinutes,
    questions: rows.map(formatStudentQuestion),
  });
});

/**
 * POST /api/test/start
 * Starts a new test attempt (or resumes an existing in-progress attempt).
 */
router.post('/start', (req, res) => {
  const activeQuestions = getActiveQuestions();
  if (activeQuestions.length === 0) {
    return res.status(409).json({
      error: 'No active MCQs are available yet. Please wait for the host to upload questions.',
    });
  }

  const existingInProgress = db
    .prepare(
      `SELECT * FROM test_attempts
       WHERE student_id = ? AND status = 'in_progress'
       ORDER BY id DESC LIMIT 1`
    )
    .get(req.user.id);

  if (existingInProgress) {
    const saved = db
      .prepare('SELECT question_id, selected_option FROM attempt_answers WHERE attempt_id = ?')
      .all(existingInProgress.id);

    return res.json({
      message: 'Resuming existing in-progress test attempt.',
      attempt: formatAttempt(existingInProgress),
      savedAnswers: saved.map((s) => ({
        questionId: s.question_id,
        selectedOption: s.selected_option,
      })),
      questions: activeQuestions.map(formatStudentQuestion),
    });
  }

  if (!config.allowRetakes) {
    const previousSubmitted = db
      .prepare(
        `SELECT id FROM test_attempts
         WHERE student_id = ? AND status = 'submitted'
         LIMIT 1`
      )
      .get(req.user.id);

    if (previousSubmitted) {
      return res.status(409).json({
        error: 'You have already submitted the test. Retakes are disabled.',
      });
    }
  }

  const durationMinutes = config.defaultTestDurationMinutes;
  const totalMarks = activeQuestions.reduce((sum, q) => sum + q.marks, 0);

  const result = db
    .prepare(
      `INSERT INTO test_attempts (
         student_id, status, duration_minutes, total_questions, total_marks,
         started_at, expires_at
       ) VALUES (?, 'in_progress', ?, ?, ?, datetime('now'), datetime('now', ?))`
    )
    .run(
      req.user.id,
      durationMinutes,
      activeQuestions.length,
      totalMarks,
      `+${durationMinutes} minutes`
    );

  const attempt = db.prepare('SELECT * FROM test_attempts WHERE id = ?').get(result.lastInsertRowid);

  return res.status(201).json({
    message: 'Test started successfully.',
    attempt: formatAttempt(attempt),
    savedAnswers: [],
    questions: activeQuestions.map(formatStudentQuestion),
  });
});

/**
 * POST /api/test/:attemptId/answer
 * Saves or updates a student's answer for a single question.
 */
router.post('/:attemptId/answer', (req, res) => {
  const attemptId = Number(req.params.attemptId);
  const questionId = Number(req.body?.questionId);
  const selectedOption = String(req.body?.selectedOption ?? '').trim().toUpperCase();

  if (!Number.isInteger(attemptId) || attemptId <= 0) {
    return res.status(400).json({ error: 'Invalid attemptId.' });
  }
  if (!Number.isInteger(questionId) || questionId <= 0) {
    return res.status(400).json({ error: 'A valid questionId is required.' });
  }
  if (!VALID_OPTIONS.includes(selectedOption)) {
    return res.status(400).json({ error: 'selectedOption must be one of A, B, C, or D.' });
  }

  const attempt = db
    .prepare('SELECT * FROM test_attempts WHERE id = ? AND student_id = ?')
    .get(attemptId, req.user.id);

  if (!attempt) {
    return res.status(404).json({ error: 'Test attempt not found.' });
  }
  if (attempt.status !== 'in_progress') {
    return res.status(409).json({ error: 'This test attempt has already been submitted.' });
  }

  const question = db
    .prepare('SELECT id FROM questions WHERE id = ? AND is_active = 1')
    .get(questionId);
  if (!question) {
    return res.status(404).json({ error: 'Active question not found.' });
  }

  db.prepare(
    `INSERT INTO attempt_answers (attempt_id, question_id, selected_option, answered_at)
     VALUES (?, ?, ?, datetime('now'))
     ON CONFLICT (attempt_id, question_id)
     DO UPDATE SET selected_option = excluded.selected_option, answered_at = datetime('now')`
  ).run(attemptId, questionId, selectedOption);

  const countRow = db
    .prepare('SELECT COUNT(*) AS count FROM attempt_answers WHERE attempt_id = ?')
    .get(attemptId);

  db.prepare('UPDATE test_attempts SET answered_count = ? WHERE id = ?').run(
    countRow.count,
    attemptId
  );

  return res.json({
    message: 'Answer saved.',
    attemptId,
    questionId,
    selectedOption,
    answeredCount: countRow.count,
  });
});

/**
 * POST /api/test/:attemptId/submit
 * Finalizes the test attempt and computes the score.
 * Optionally accepts { answers: [{ questionId, selectedOption }, ...] } to save in bulk before grading.
 */
router.post('/:attemptId/submit', (req, res) => {
  const attemptId = Number(req.params.attemptId);
  if (!Number.isInteger(attemptId) || attemptId <= 0) {
    return res.status(400).json({ error: 'Invalid attemptId.' });
  }

  const attempt = db
    .prepare('SELECT * FROM test_attempts WHERE id = ? AND student_id = ?')
    .get(attemptId, req.user.id);

  if (!attempt) {
    return res.status(404).json({ error: 'Test attempt not found.' });
  }
  if (attempt.status === 'submitted') {
    return res.status(409).json({
      error: 'This test attempt has already been submitted.',
      attempt: formatAttempt(attempt),
    });
  }

  const incomingAnswers = Array.isArray(req.body?.answers) ? req.body.answers : [];
  if (incomingAnswers.length > 0) {
    const upsertStmt = db.prepare(
      `INSERT INTO attempt_answers (attempt_id, question_id, selected_option, answered_at)
       VALUES (?, ?, ?, datetime('now'))
       ON CONFLICT (attempt_id, question_id)
       DO UPDATE SET selected_option = excluded.selected_option, answered_at = datetime('now')`
    );
    const activeCheckStmt = db.prepare('SELECT id FROM questions WHERE id = ? AND is_active = 1');

    db.exec('BEGIN');
    try {
      for (const item of incomingAnswers) {
        const qId = Number(item?.questionId);
        const opt = String(item?.selectedOption ?? '').trim().toUpperCase();
        if (!Number.isInteger(qId) || qId <= 0 || !VALID_OPTIONS.includes(opt)) {
          continue;
        }
        if (activeCheckStmt.get(qId)) {
          upsertStmt.run(attemptId, qId, opt);
        }
      }
      db.exec('COMMIT');
    } catch (err) {
      db.exec('ROLLBACK');
      throw err;
    }
  }

  const finalized = finalizeAttempt(attemptId);
  return res.json({
    message: 'Test submitted and evaluated successfully.',
    result: formatAttempt(finalized),
  });
});

/**
 * GET /api/test/my-results
 * Returns the authenticated student's test attempts and scores.
 */
router.get('/my-results', (req, res) => {
  const rows = db
    .prepare(
      `SELECT * FROM test_attempts
       WHERE student_id = ?
       ORDER BY id DESC`
    )
    .all(req.user.id);

  return res.json({
    count: rows.length,
    attempts: rows.map(formatAttempt),
  });
});

module.exports = router;
