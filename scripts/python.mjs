import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

export const root = join(dirname(fileURLToPath(import.meta.url)), '..');
export const windows = process.platform === 'win32';
export const venvPython = join(root, 'backend', '.venv', windows ? 'Scripts/python.exe' : 'bin/python');
