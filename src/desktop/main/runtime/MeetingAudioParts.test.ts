import { describe, expect, test } from 'vitest';

import { exportPartName, meetingAudioParts } from './MeetingAudioParts';

const segment = (id: string, createdAt: number, audioPath?: string, status: 'recording' | 'synced' = 'synced') => ({ id, meetingId: 'm', audioPath, durationMs: 1, contentType: 'audio/webm', language: 'en', status, createdAt });

describe('meetingAudioParts', () => {
  test('lists every recorded segment of a resumed meeting in recording order (audit A12)', () => {
    const contained = (path: string) => !path.includes('outside');
    const parts = meetingAudioParts([segment('b', 20, '/a/b.webm'), segment('a', 10, '/a/a.webm'), segment('c', 30, '/a/c.webm')], undefined, contained);
    expect(parts).toEqual(['/a/a.webm', '/a/b.webm', '/a/c.webm']);
  });

  test('skips missing, uncontained and still-recording audio, and falls back to the legacy single file', () => {
    const contained = (path: string) => !path.includes('outside');
    expect(meetingAudioParts([segment('a', 1), segment('b', 2, '/outside/b.webm'), segment('c', 3, '/a/c.webm', 'recording')], undefined, contained)).toEqual([]);
    expect(meetingAudioParts([], '/a/imported.m4a', contained)).toEqual(['/a/imported.m4a']);
    expect(meetingAudioParts([segment('a', 1, '/a/a.webm')], '/a/imported.m4a', contained)).toEqual(['/a/a.webm']);
  });

  test('names exported parts in order with their own extension', () => {
    expect(exportPartName('/a/x-y.webm', 0, 1)).toBe('meeting.webm');
    expect(exportPartName('/a/x-y.webm', 0, 3)).toBe('meeting-part-1-of-3.webm');
    expect(exportPartName('/a/x-y.m4a', 2, 12)).toBe('meeting-part-03-of-12.m4a');
  });
});
