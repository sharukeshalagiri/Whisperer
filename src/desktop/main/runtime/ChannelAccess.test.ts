import { describe, expect, test } from 'vitest';

import { CHANNELS } from '../../shared/protocol';
import { channelAllowed, windowRoleForRoute } from './ChannelAccess';

/** Every request channel in the contract. */
const ALL = Object.values(CHANNELS).flatMap((group) => Object.values(group) as string[]).filter((name) => !name.startsWith('event:'));

describe('channelAllowed', () => {
  test('the recording pill can reach only its own controls', () => {
    const allowed = ALL.filter((channel) => channelAllowed('overlay', channel)).sort();
    expect(allowed).toEqual([
      'app:bootstrap', 'meetings:capture-stop', 'overlay:drag', 'overlay:set-hovered', 'overlay:start-notetaker',
      'recording:cancel', 'recording:start', 'recording:stop', 'transformations:run-quick', 'window:open-scratchpad', 'window:show-hub',
    ]);
    for (const reachesData of [CHANNELS.history.delete, CHANNELS.auth.signOut, CHANNELS.settings.update, CHANNELS.notes.save]) {
      expect(channelAllowed('overlay', reachesData), reachesData).toBe(false);
    }
  });

  test('the transform pop-up can reach only its own controls', () => {
    expect(ALL.filter((channel) => channelAllowed('transform-popup', channel)).sort()).toEqual([
      'app:bootstrap', 'transform-popup:dismiss', 'transform-popup:set-expanded', 'transform-popup:set-pinned',
    ]);
  });

  test('the hub and scratchpad reach everything except the small windows’ own controls', () => {
    for (const channel of ALL) {
      const expected = !channel.startsWith('overlay:') && !channel.startsWith('transform-popup:');
      expect(channelAllowed('hub', channel), channel).toBe(expected);
      expect(channelAllowed('scratchpad', channel), channel).toBe(expected);
    }
  });

  test('a window without a role reaches nothing', () => {
    for (const channel of ALL) {
      expect(channelAllowed(null, channel)).toBe(false);
      expect(channelAllowed(undefined, channel)).toBe(false);
    }
  });
});

describe('windowRoleForRoute', () => {
  test('knows the four windows and nothing else', () => {
    expect(windowRoleForRoute('home')).toBe('hub');
    expect(windowRoleForRoute('overlay')).toBe('overlay');
    expect(windowRoleForRoute('transform-popup')).toBe('transform-popup');
    expect(windowRoleForRoute('scratchpad')).toBe('scratchpad');
    expect(windowRoleForRoute('scratchpad?id=note-1')).toBe('scratchpad');
    expect(windowRoleForRoute('scratchpadx')).toBeNull();
    expect(windowRoleForRoute('')).toBeNull();
  });
});
