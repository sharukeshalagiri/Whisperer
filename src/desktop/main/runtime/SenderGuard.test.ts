import { describe, expect, test } from 'vitest';

import { isAppFrameUrl, SenderGuard } from './SenderGuard';

const APP_URL = 'whisperer://local/index.html#/dictation';

describe('SenderGuard', () => {
  test('accepts only an owned window main frame', () => {
    const ownedMainFrame = { url: APP_URL };
    const ownedContents = { mainFrame: ownedMainFrame };
    const guard = new SenderGuard(() => [ownedContents]);

    expect(guard.allows({ sender: ownedContents, senderFrame: ownedMainFrame })).toBe(true);
    expect(guard.allows({ sender: ownedContents, senderFrame: { url: APP_URL } })).toBe(false);
    expect(guard.allows({ sender: { mainFrame: ownedMainFrame }, senderFrame: ownedMainFrame })).toBe(false);
  });

  test('rejects an owned main frame that is not showing app content', () => {
    const ownedMainFrame = { url: 'https://example.com/' };
    const ownedContents = { mainFrame: ownedMainFrame };
    const guard = new SenderGuard(() => [ownedContents]);

    expect(guard.allows({ sender: ownedContents, senderFrame: ownedMainFrame })).toBe(false);
  });
});

describe('isAppFrameUrl', () => {
  test('accepts only whisperer://local', () => {
    expect(isAppFrameUrl(APP_URL)).toBe(true);
    expect(isAppFrameUrl('whisperer://local/index.html#/overlay')).toBe(true);
    for (const url of ['', 'about:blank', 'file:///index.html', 'https://local/', 'whisperer://evil/index.html', 'whisperer://user@local/', 'whisperer://local.evil/', 'not a url']) {
      expect(isAppFrameUrl(url), url).toBe(false);
    }
  });
});
