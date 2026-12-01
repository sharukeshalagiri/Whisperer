import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, describe, expect, test } from 'vitest';

import { Logger, redact } from './Logger';

const directories: string[] = [];
afterEach(() => { for (const directory of directories.splice(0)) rmSync(directory, { recursive: true, force: true }); });

describe('redact', () => {
  test('replaces the home folder in file paths, so logs carry no OS user name (audit D13)', () => {
    expect(redact("ENOENT: no such file or directory, open '/home/alice/.config/Whisperer/x.webm'")).toBe("ENOENT: no such file or directory, open '~/.config/Whisperer/x.webm'");
    expect(redact('EACCES /Users/Bob Smith/Library/Logs')).toBe('EACCES ~/Library/Logs');
    expect(redact('cwd /home/frank')).toBe('cwd ~');
    expect(redact('open C:\\Users\\gina failed')).toBe('open ~ failed');
    expect(redact('EPERM: operation not permitted, unlink C:\\Users\\carol\\AppData\\Roaming\\Whisperer\\a.webm')).toBe('EPERM: operation not permitted, unlink ~\\AppData\\Roaming\\Whisperer\\a.webm');
    expect(redact('{"path":"C:\\\\Users\\\\dave\\\\AppData"}')).toBe('{"path":"~\\\\AppData"}');
    expect(redact('/usr/lib/whisperer and /tmp/x stay as they are')).toBe('/usr/lib/whisperer and /tmp/x stay as they are');
  });

  test('still removes tokens', () => {
    expect(redact('Authorization: Bearer abc.def')).not.toContain('abc.def');
  });
});

describe('Logger', () => {
  test('writes redacted single-line records', () => {
    const directory = mkdtempSync(join(tmpdir(), 'whisperer-log-'));
    directories.push(directory);
    const file = join(directory, 'main.log');
    new Logger(file).warn('failed to read /home/erin/secret\nnext line');
    expect(readFileSync(file, 'utf8')).toMatch(/ warn failed to read ~\/secret next line\n$/);
  });
});
