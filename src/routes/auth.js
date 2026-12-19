const express = require('express');
const bcrypt = require('bcryptjs');
const db = require('../db');
const { signToken, authenticate, requireRole, formatUser } = require('../middleware/auth');

const router = express.Router();

const EMAIL_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const PHONE_REGEX = /^[+]?[\d\s\-()]{7,20}$/;

const VALID_PROFICIENCIES = ['Beginner', 'Intermediate', 'Advanced', 'Expert'];

function normalizeProficiency(value) {
  if (!value || typeof value !== 'string') return '';
  const trimmed = value.trim();
  const matched = VALID_PROFICIENCIES.find(
    (level) => level.toLowerCase() === trimmed.toLowerCase()
  );
  return matched || trimmed;
}

function validateStudentDetails(body) {
  const errors = [];

  const collegeName = typeof body.collegeName === 'string' ? body.collegeName.trim() : '';
  const name = typeof body.name === 'string' ? body.name.trim() : '';
  const degree = typeof body.degree === 'string' ? body.degree.trim() : '';
  const department = typeof body.department === 'string' ? body.department.trim() : '';
  const email = typeof body.email === 'string' ? body.email.trim().toLowerCase() : '';
  const phoneNumber = typeof body.phoneNumber === 'string' ? body.phoneNumber.trim() : '';
  const programmingProficiency = normalizeProficiency(body.programmingProficiency);

  if (!collegeName) errors.push('collegeName is required.');
  if (!name) errors.push('name is required.');
  if (!degree) errors.push('degree is required.');
  if (!department) errors.push('department is required.');
  if (!email || !EMAIL_REGEX.test(email)) errors.push('A valid email is required.');
  if (!phoneNumber || !PHONE_REGEX.test(phoneNumber)) {
    errors.push('A valid phoneNumber is required.');
  }
  if (!programmingProficiency) errors.push('programmingProficiency is required.');

  return {
    errors,
    data: {
      collegeName,
      name,
      degree,
      department,
      email,
      phoneNumber,
      programmingProficiency,
    },
  };
}

/**
 * POST /api/auth/student/login
 * Student logs in / registers by entering their required profile details.
 * If the email already belongs to a student, their details are updated.
 */
router.post('/student/login', (req, res) => {
  const { errors, data } = validateStudentDetails(req.body || {});
  if (errors.length > 0) {
    return res.status(400).json({ error: 'Validation failed.', details: errors });
  }

  const existing = db.prepare('SELECT * FROM users WHERE email = ?').get(data.email);

  if (existing && existing.role === 'host') {
    return res.status(409).json({
      error: 'This email is reserved for a host account. Please use /api/auth/host/login.',
    });
  }

  let student;
  let isNew = false;

  if (existing) {
    db.prepare(
      `UPDATE users
       SET name = ?,
           college_name = ?,
           degree = ?,
           department = ?,
           phone_number = ?,
           programming_proficiency = ?,
           updated_at = datetime('now')
       WHERE id = ?`
    ).run(
      data.name,
      data.collegeName,
      data.degree,
      data.department,
      data.phoneNumber,
      data.programmingProficiency,
      existing.id
    );
    student = db.prepare('SELECT * FROM users WHERE id = ?').get(existing.id);
  } else {
    isNew = true;
    const result = db
      .prepare(
        `INSERT INTO users (
           role, email, name, college_name, degree, department, phone_number, programming_proficiency
         ) VALUES ('student', ?, ?, ?, ?, ?, ?, ?)`
      )
      .run(
        data.email,
        data.name,
        data.collegeName,
        data.degree,
        data.department,
        data.phoneNumber,
        data.programmingProficiency
      );
    student = db.prepare('SELECT * FROM users WHERE id = ?').get(result.lastInsertRowid);
  }

  const token = signToken(student);

  return res.status(isNew ? 201 : 200).json({
    message: isNew ? 'Student registered and logged in.' : 'Student details updated and logged in.',
    token,
    user: formatUser(student),
  });
});

/**
 * PUT /api/auth/student/profile
 * Allows an authenticated student to update their profile details.
 */
router.put('/student/profile', authenticate, requireRole('student'), (req, res) => {
  const mergedBody = {
    collegeName: req.body?.collegeName ?? req.user.college_name,
    name: req.body?.name ?? req.user.name,
    degree: req.body?.degree ?? req.user.degree,
    department: req.body?.department ?? req.user.department,
    email: req.user.email, // Email cannot be changed here
    phoneNumber: req.body?.phoneNumber ?? req.user.phone_number,
    programmingProficiency:
      req.body?.programmingProficiency ?? req.user.programming_proficiency,
  };

  const { errors, data } = validateStudentDetails(mergedBody);
  if (errors.length > 0) {
    return res.status(400).json({ error: 'Validation failed.', details: errors });
  }

  db.prepare(
    `UPDATE users
     SET name = ?,
         college_name = ?,
         degree = ?,
         department = ?,
         phone_number = ?,
         programming_proficiency = ?,
         updated_at = datetime('now')
     WHERE id = ?`
  ).run(
    data.name,
    data.collegeName,
    data.degree,
    data.department,
    data.phoneNumber,
    data.programmingProficiency,
    req.user.id
  );

  const updated = db.prepare('SELECT * FROM users WHERE id = ?').get(req.user.id);
  return res.json({
    message: 'Student profile updated.',
    user: formatUser(updated),
  });
});

/**
 * POST /api/auth/host/login
 * Host signs in with email and password.
 */
router.post('/host/login', (req, res) => {
  const email = typeof req.body?.email === 'string' ? req.body.email.trim().toLowerCase() : '';
  const password = typeof req.body?.password === 'string' ? req.body.password : '';

  if (!email || !password) {
    return res.status(400).json({ error: 'email and password are required.' });
  }

  const host = db
    .prepare("SELECT * FROM users WHERE role = 'host' AND email = ?")
    .get(email);

  if (!host || !host.password_hash || !bcrypt.compareSync(password, host.password_hash)) {
    return res.status(401).json({ error: 'Invalid host email or password.' });
  }

  const token = signToken(host);
  return res.json({
    message: 'Host logged in successfully.',
    token,
    user: formatUser(host),
  });
});

/**
 * GET /api/auth/me
 * Returns the currently authenticated user.
 */
router.get('/me', authenticate, (req, res) => {
  return res.json({ user: formatUser(req.user) });
});

module.exports = router;
