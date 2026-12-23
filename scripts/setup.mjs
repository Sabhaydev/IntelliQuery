// One-time setup: Python packages, web packages and the production web build.
import { spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { join } from 'node:path';
import { root, venvPython, windows } from './python.mjs';

function run(title, cmd, args, cwd = root) {
  console.log(`\n== ${title}`);
  const npm = cmd === 'npm'; // npm is a script on Windows, so it needs a shell; the arguments are fixed
  const r = npm && windows ? spawnSync(['npm', ...args].join(' '), { cwd, stdio: 'inherit', shell: true })
    : spawnSync(cmd, args, { cwd, stdio: 'inherit' });
  if (r.status !== 0) { console.error(`\nSetup stopped at: ${title}`); process.exit(1); }
}

if (!existsSync(venvPython)) {
  const candidates = windows ? [['py', ['-3']], ['python', []]] : [['python3', []], ['python', []]];
  const found = candidates.find(([c, a]) =>
    spawnSync(c, [...a, '-c', 'import sys; sys.exit(sys.version_info < (3, 11))']).status === 0);
  if (!found) { console.error('Python 3.11 or newer is needed: https://www.python.org/downloads/'); process.exit(1); }
  run('Creating the Python environment', found[0], [...found[1], '-m', 'venv', join('backend', '.venv')]);
}
run('Installing Python packages', venvPython, ['-m', 'pip', 'install', '-q', '-r', join('backend', 'requirements.txt')]);
run('Installing web packages', 'npm', ['install', '--no-fund', '--no-audit'], join(root, 'frontend'));
run('Building the web app', 'npm', ['run', 'build'], join(root, 'frontend'));
console.log('\nSetup finished. Start the app with: npm start');
