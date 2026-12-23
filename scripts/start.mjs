// Starts the sample database (if it is not running) and the app on http://localhost:8000
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { connect } from 'node:net';
import { join } from 'node:path';
import { root, venvPython } from './python.mjs';

const dbPort = Number(process.env.DB_PORT ?? 5433), port = process.env.PORT ?? '8000';
const isOpen = (p) => new Promise((done) => {
  const s = connect(Number(p), '127.0.0.1');
  s.once('connect', () => { s.destroy(); done(true); });
  s.once('error', () => done(false));
});

if (!existsSync(venvPython) || !existsSync(join(root, 'frontend', 'dist'))) {
  console.error('Run this first: npm run setup');
  process.exit(1);
}
if (await isOpen(port)) {
  console.error(`Port ${port} is already in use. IntelliQuery may be running already: http://localhost:${port}`);
  process.exit(1);
}

const children = [];
const stop = (code = 0) => { children.forEach((c) => c.kill('SIGINT')); setTimeout(() => process.exit(code), 1500); };
process.on('SIGINT', () => stop());
process.on('SIGTERM', () => stop());

if (await isOpen(dbPort)) {
  console.log(`Using the database already running on port ${dbPort}.`);
} else {
  const db = spawn(process.execPath, [join(root, 'scripts', 'db.mjs')], { stdio: ['ignore', 'pipe', 'inherit'] });
  children.push(db);
  await new Promise((ready) => {
    db.stdout.on('data', (d) => { process.stdout.write(d); if (String(d).includes('database ready')) ready(); });
    db.on('exit', (code) => { console.error('The database stopped.'); stop(code || 1); });
  });
}
const api = spawn(venvPython, ['-m', 'uvicorn', 'app.main:app', '--app-dir', join(root, 'backend'), '--port', port, '--log-level', 'warning'], { stdio: 'inherit' });
children.push(api);
api.on('exit', (code) => stop(code || 0));
while (!(await isOpen(port))) await new Promise((r) => setTimeout(r, 200));
console.log(`\nIntelliQuery is running: http://localhost:${port}   (Ctrl+C to stop)`);
