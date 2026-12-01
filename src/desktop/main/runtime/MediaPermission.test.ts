import { describe, expect, test } from 'vitest';

import { mediaCheckAllowed } from './MediaPermission';

const base = { fromHub: true, permission: 'media', origin: 'whisperer://local', mediaType: 'audio', ready: true } as const;

describe('mediaCheckAllowed (audit B12)', () => {
  test('answers yes only for the hub asking about audio from app content when recording is possible', () => {
    expect(mediaCheckAllowed(base)).toBe(true);
  });

  test('answers no for video, an unknown media type, another window, origin or permission, or when not ready', () => {
    for (const change of [
      { mediaType: 'video' }, { mediaType: 'unknown' }, { mediaType: undefined }, { fromHub: false },
      { origin: 'https://example.com' }, { permission: 'geolocation' }, { ready: false },
    ]) {
      expect(mediaCheckAllowed({ ...base, ...change }), JSON.stringify(change)).toBe(false);
    }
  });
});
