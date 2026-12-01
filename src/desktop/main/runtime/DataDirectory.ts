import { posix, win32 } from 'node:path';

const MAX_LENGTH = 1024;

/**
 * Validates the `WHISPERER_DESKTOP_DATA_DIR` profile override used by acceptance and benchmark runs.
 *
 * Packaged builds honour it too, so only a plain absolute local folder is accepted: no relative or
 * `..` segments, no filesystem root, and on Windows no network (UNC) or device path (audit B8).
 *
 * Args: value — the variable's value; platform — Node's `process.platform`.
 * Returns: The normalized folder, or null when the override must be ignored.
 */
export function dataDirectoryOverride(value: string | undefined, platform: string): string | null {
  if (!value || value.length > MAX_LENGTH || value.includes('\0')) return null;
  const path = platform === 'win32' ? win32 : posix;
  if (platform === 'win32' && !/^[A-Za-z]:\\/.test(value)) return null;
  if (!path.isAbsolute(value) || value.split(/[\\/]/).includes('..')) return null;
  const normalized = path.normalize(value).replace(/[\\/]+$/, '');
  if (!normalized || normalized === path.parse(normalized).root.replace(/[\\/]+$/, '')) return null;
  return normalized;
}
