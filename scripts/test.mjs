import { spawnSync } from 'node:child_process';
import { join } from 'node:path';
import { root, venvPython } from './python.mjs';

process.exit(spawnSync(venvPython, ['-m', 'pytest', '-q', ...process.argv.slice(2)],
  { cwd: join(root, 'backend'), stdio: 'inherit' }).status ?? 1);
