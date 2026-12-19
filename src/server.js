const config = require('./config');
// Ensure DB schema is initialized and default host is seeded at startup
require('./db');
const app = require('./app');

app.listen(config.port, () => {
  console.log(`Aptitude Test Backend running at http://localhost:${config.port}`);
  console.log(`Default host login: ${config.hostEmail}`);
});
