/** What a permission check asks, reduced to the fields the decision reads. */
export interface MediaCheck {
  /** Whether the asking web contents is the hub window. */
  fromHub: boolean;
  permission: string;
  origin: string;
  /** Electron's `details.mediaType` for media checks: `audio`, `video` or `unknown`. */
  mediaType: string | undefined;
  /** Whether recording is possible now: connected, or still in onboarding. */
  ready: boolean;
}

/**
 * Decides a permission check: only the hub, showing app content, may hold microphone access, and
 * only for audio. Camera and unknown media types are refused (audit B12).
 *
 * Args: check — the check's fields.
 * Returns: Whether the check is granted.
 */
export function mediaCheckAllowed(check: MediaCheck): boolean {
  return check.fromHub && check.permission === 'media' && check.mediaType === 'audio' && check.origin === 'whisperer://local' && check.ready;
}
