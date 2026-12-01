import { describe, expect, test, vi } from 'vitest';

import { guardWebContents, installWebContentsGuard, type GuardedWebContents, type PreventableEvent } from './WebContentsGuard';

type Listener = (event?: PreventableEvent) => void;

/** A web contents double that records listeners and DevTools calls. */
function fakeContents(): GuardedWebContents & { listeners: Map<string, Listener>; openHandler: (() => { action: string }) | null; closeDevTools: ReturnType<typeof vi.fn> } {
  const listeners = new Map<string, Listener>();
  const contents = {
    listeners,
    openHandler: null as (() => { action: string }) | null,
    closeDevTools: vi.fn(),
    on(event: string, listener: Listener) { listeners.set(event, listener); return contents; },
    setWindowOpenHandler(handler: () => { action: 'deny' }) { contents.openHandler = handler; },
  };
  return contents as never;
}

/** Fire one cancellable event and report whether the guard cancelled it. */
function prevented(contents: ReturnType<typeof fakeContents>, event: string): boolean {
  const preventDefault = vi.fn();
  contents.listeners.get(event)?.({ preventDefault });
  return preventDefault.mock.calls.length === 1;
}

describe('guardWebContents', () => {
  test('denies navigation, redirects, webviews and pop-ups', () => {
    const contents = fakeContents();
    guardWebContents(contents, { allowDevTools: true });

    expect(prevented(contents, 'will-navigate')).toBe(true);
    expect(prevented(contents, 'will-redirect')).toBe(true);
    expect(prevented(contents, 'will-attach-webview')).toBe(true);
    expect(contents.openHandler?.()).toEqual({ action: 'deny' });
  });

  test('closes DevTools in packaged builds only', () => {
    const packaged = fakeContents();
    guardWebContents(packaged, { allowDevTools: false });
    packaged.listeners.get('devtools-opened')?.();
    expect(packaged.closeDevTools).toHaveBeenCalledTimes(1);

    const development = fakeContents();
    guardWebContents(development, { allowDevTools: true });
    expect(development.listeners.has('devtools-opened')).toBe(false);
  });

  test('guards every web contents the app creates', () => {
    let created: ((event: unknown, contents: GuardedWebContents) => void) | null = null;
    installWebContentsGuard({ on: (_event, listener) => { created = listener; } }, { allowDevTools: false });
    const contents = fakeContents();
    created!({}, contents);

    expect(prevented(contents, 'will-attach-webview')).toBe(true);
    expect(contents.listeners.has('devtools-opened')).toBe(true);
  });
});
