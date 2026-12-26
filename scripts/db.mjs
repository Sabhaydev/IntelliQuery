// Runs a real PostgreSQL from inside the project (no Docker, no admin install).
//   npm run db            start, creating and seeding the database the first time
//   npm run db -- --reset re-create the sample tables, then keep running
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import EmbeddedPostgres from 'embedded-postgres';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const dataDir = join(root, '.pgdata');
const port = Number(process.env.DB_PORT ?? 5433);
const firstRun = !existsSync(join(dataDir, 'PG_VERSION'));

const pg = new EmbeddedPostgres({
  databaseDir: dataDir,
  user: 'postgres',
  password: process.env.DB_ADMIN_PASSWORD ?? 'admin_local_only',
  port,
  persistent: true,
  initdbFlags: ['--encoding=UTF8', '--locale=C'],
  postgresFlags: ['-c', 'listen_addresses=127.0.0.1', '-c', 'shared_buffers=32MB', '-c', 'max_connections=30'],
  onLog: (m) => process.env.DB_VERBOSE && console.log(String(m).trim()),
  onError: (m) => m && console.error(String(m).trim()),
});

if (firstRun) {
  console.log('First run: creating the database...');
  await pg.initialise();
}
await pg.start();

const admin = pg.getPgClient('postgres', '127.0.0.1');
await admin.connect();
const found = await admin.query("SELECT 1 FROM pg_database WHERE datname = 'intelliquery'");
if (!found.rowCount) await admin.query('CREATE DATABASE intelliquery');
await admin.end();

const db = pg.getPgClient('intelliquery', '127.0.0.1');
await db.connect();
const ready = await db.query("SELECT to_regclass('shop.orders') AS t");
if (!ready.rows[0].t || process.argv.includes('--reset')) {
  for (const f of ['01_schema.sql', '02_seed.sql', '03_readonly_role.sql', '04_shop.sql']) {
    await db.query(readFileSync(join(root, 'database', f), 'utf8'));
    console.log(`applied ${f}`);
  }
}
// Uploaded tables are kept, even with --reset.
await db.query(readFileSync(join(root, 'database', '05_my_data.sql'), 'utf8'));
await db.end();
console.log(`IntelliQuery database ready on 127.0.0.1:${port}  (Ctrl+C to stop)`);

const stop = async () => { await pg.stop(); process.exit(0); };
process.on('SIGINT', stop);
process.on('SIGTERM', stop);
setInterval(() => {}, 1 << 30);
