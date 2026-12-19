require('dotenv').config();
const path = require('node:path');

const config = {
  port: Number(process.env.PORT) || 4000,
  jwtSecret: process.env.JWT_SECRET || 'dev-aptitude-jwt-secret-change-in-production',
  jwtExpiresIn: process.env.JWT_EXPIRES_IN || '12h',
  dbPath: path.resolve(process.cwd(), process.env.DB_PATH || './data/aptitude.db'),
  hostEmail: (process.env.HOST_EMAIL || 'host@aptitude.local').trim().toLowerCase(),
  hostPassword: process.env.HOST_PASSWORD || 'ChangeMe123!',
  hostName: (process.env.HOST_NAME || 'Test Host').trim(),
  defaultTestDurationMinutes: Number(process.env.DEFAULT_TEST_DURATION_MINUTES) || 60,
  allowRetakes: String(process.env.ALLOW_RETAKES || 'false').toLowerCase() === 'true',
};

module.exports = config;
