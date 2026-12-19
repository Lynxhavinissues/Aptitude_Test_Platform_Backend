const jwt = require('jsonwebtoken');
const config = require('../config');
const db = require('../db');

function signToken(user) {
  return jwt.sign(
    {
      sub: user.id,
      role: user.role,
      email: user.email,
    },
    config.jwtSecret,
    { expiresIn: config.jwtExpiresIn }
  );
}

function authenticate(req, res, next) {
  const header = req.headers.authorization || '';
  if (!header.startsWith('Bearer ')) {
    return res.status(401).json({ error: 'Authorization token required (Bearer <token>).' });
  }

  const token = header.slice(7).trim();
  if (!token) {
    return res.status(401).json({ error: 'Authorization token is empty.' });
  }

  try {
    const payload = jwt.verify(token, config.jwtSecret);
    const user = db
      .prepare(
        `SELECT id, role, email, name, college_name, degree, department,
                phone_number, programming_proficiency, created_at, updated_at
         FROM users WHERE id = ?`
      )
      .get(payload.sub);

    if (!user) {
      return res.status(401).json({ error: 'User account no longer exists.' });
    }

    req.user = user;
    next();
  } catch (err) {
    return res.status(401).json({ error: 'Invalid or expired token.' });
  }
}

function requireRole(role) {
  return (req, res, next) => {
    if (!req.user || req.user.role !== role) {
      return res.status(403).json({ error: `Access denied. ${role} role required.` });
    }
    next();
  };
}

function formatUser(row) {
  if (!row) return null;
  const base = {
    id: row.id,
    role: row.role,
    email: row.email,
    name: row.name,
    createdAt: row.created_at,
    updatedAt: row.updated_at,
  };

  if (row.role === 'student') {
    return {
      ...base,
      collegeName: row.college_name,
      degree: row.degree,
      department: row.department,
      phoneNumber: row.phone_number,
      programmingProficiency: row.programming_proficiency,
    };
  }

  return base;
}

module.exports = {
  signToken,
  authenticate,
  requireRole,
  formatUser,
};
