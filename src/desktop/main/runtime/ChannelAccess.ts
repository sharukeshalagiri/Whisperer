import { CHANNELS } from '../../shared/protocol';

/** The kinds of window the main process creates. */
export type WindowRole = 'hub' | 'scratchpad' | 'overlay' | 'transform-popup';

/** Maps the renderer route a window was created with to its role; anything else has none. */
export function windowRoleForRoute(route: string): WindowRole | null {
  if (route === 'home') return 'hub';
  if (route === 'scratchpad' || route.startsWith('scratchpad?')) return 'scratchpad';
  if (route === 'overlay' || route === 'transform-popup') return route;
  return null;
}

/**
 * The only requests the recording pill makes. It is always on top and reachable without focus,
 * so it gets exactly what its own controls need and nothing that reads or changes stored data.
 */
const OVERLAY_CHANNELS: ReadonlySet<string> = new Set([
  CHANNELS.app.bootstrap,
  CHANNELS.recording.start,
  CHANNELS.recording.stop,
  CHANNELS.recording.cancel,
  CHANNELS.meetings.captureStop,
  CHANNELS.transformations.runQuick,
  CHANNELS.window.showHub,
  CHANNELS.window.openScratchpad,
  ...Object.values(CHANNELS.overlay),
]);

/** The only requests the transform result pop-up makes. */
const POPUP_CHANNELS: ReadonlySet<string> = new Set([CHANNELS.app.bootstrap, ...Object.values(CHANNELS.transformPopup)]);

/** Channels that belong to one small window and that the hub never needs. */
const SMALL_WINDOW_CHANNELS: ReadonlySet<string> = new Set([...Object.values(CHANNELS.overlay), ...Object.values(CHANNELS.transformPopup)]);

/**
 * Returns whether a window of this role may send this request (audit B4).
 *
 * Fail-closed: the pill and pop-up get an allowlist. The hub and the standalone scratchpad are
 * full, focused app windows that render the same shell (sign-in included), so they get everything
 * except the small windows' own controls. A window without a role gets nothing.
 */
export function channelAllowed(role: WindowRole | null | undefined, channel: string): boolean {
  if (role === 'overlay') return OVERLAY_CHANNELS.has(channel);
  if (role === 'transform-popup') return POPUP_CHANNELS.has(channel);
  if (role === 'hub' || role === 'scratchpad') return !SMALL_WINDOW_CHANNELS.has(channel);
  return false;
}
