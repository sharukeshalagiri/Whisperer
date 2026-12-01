import { describe, expect, test } from 'vitest';

import { dataDirectoryOverride } from './DataDirectory';

describe('dataDirectoryOverride (audit B8)', () => {
  test('accepts a plain absolute folder', () => {
    expect(dataDirectoryOverride('/tmp/whisperer-profile', 'linux')).toBe('/tmp/whisperer-profile');
    expect(dataDirectoryOverride('/tmp/whisperer-profile/', 'darwin')).toBe('/tmp/whisperer-profile');
    expect(dataDirectoryOverride('C:\\Users\\me\\AppData\\Local\\Temp\\wp', 'win32')).toBe('C:\\Users\\me\\AppData\\Local\\Temp\\wp');
  });

  test('ignores an unset, relative, traversing, root, network or oversized path', () => {
    for (const [value, platform] of [
      [undefined, 'linux'], ['', 'linux'], ['profile', 'linux'], ['./profile', 'darwin'], ['/tmp/../etc', 'linux'], ['/', 'linux'],
      ['/tmp/a\0b', 'linux'], [`/tmp/${'a'.repeat(1100)}`, 'linux'],
      ['profile', 'win32'], ['C:\\', 'win32'], ['\\\\server\\share\\wp', 'win32'], ['C:\\Users\\..\\Windows', 'win32'], ['\\\\?\\C:\\wp', 'win32'],
    ] as const) {
      expect(dataDirectoryOverride(value, platform), String(value)).toBeNull();
    }
  });
});
