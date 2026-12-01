import { describe, expect, test, vi } from 'vitest';

import { transcribeDictation } from './DictationRetry';

const timeout = (): Error => Object.assign(new Error('The operation timed out.'), { name: 'TimeoutError' });

describe('transcribeDictation', () => {
  test('a short dictation that comes back empty is tried once more (#19)', async () => {
    const attempt = vi.fn().mockResolvedValueOnce({ text: '  ' }).mockResolvedValueOnce({ text: 'hello there' });
    const result = await transcribeDictation(attempt, { signal: new AbortController().signal, durationMs: 4_000 });
    expect(result).toEqual({ text: 'hello there' });
    expect(attempt.mock.calls.map((call) => call[1])).toEqual([60_000, 60_000]);
  });

  test('a short dictation that times out is tried once more, within the same 120 s ceiling', async () => {
    const attempt = vi.fn().mockRejectedValueOnce(timeout()).mockResolvedValueOnce({ text: 'second try' });
    await expect(transcribeDictation(attempt, { signal: new AbortController().signal, durationMs: 4_000 })).resolves.toEqual({ text: 'second try' });
    expect(attempt).toHaveBeenCalledTimes(2);
  });

  test('only one retry: a second empty result is returned as it is', async () => {
    const attempt = vi.fn().mockResolvedValue({ text: '' });
    await expect(transcribeDictation(attempt, { signal: new AbortController().signal, durationMs: 4_000 })).resolves.toEqual({ text: '' });
    expect(attempt).toHaveBeenCalledTimes(2);
  });

  test('other failures are not retried', async () => {
    const attempt = vi.fn().mockRejectedValue(Object.assign(new Error('Sign in again.'), { status: 401 }));
    await expect(transcribeDictation(attempt, { signal: new AbortController().signal, durationMs: 4_000 })).rejects.toThrow('Sign in again.');
    expect(attempt).toHaveBeenCalledTimes(1);
  });

  test('a cancelled dictation is never retried', async () => {
    const controller = new AbortController();
    const attempt = vi.fn(async () => { controller.abort(); return { text: '' }; });
    await transcribeDictation(attempt, { signal: controller.signal, durationMs: 4_000 });
    expect(attempt).toHaveBeenCalledTimes(1);
  });

  test('a long dictation keeps one attempt with the full 120 s', async () => {
    const attempt = vi.fn().mockResolvedValue({ text: '' });
    await transcribeDictation(attempt, { signal: new AbortController().signal, durationMs: 90_000 });
    expect(attempt.mock.calls.map((call) => call[1])).toEqual([120_000]);
  });
});
