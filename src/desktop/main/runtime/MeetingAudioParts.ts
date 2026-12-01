import { extname } from 'node:path';

import type { LocalMeetingSegment } from '../storage/models';

/**
 * Lists a meeting's playable local recordings, oldest first.
 *
 * A resumed meeting has one recording per segment. Each is a complete container file, and joining
 * them byte for byte would corrupt the audio, so they stay separate parts. Segments still being
 * recorded, without a file, or outside the audio root are left out. A meeting imported before
 * segments existed falls back to its single file.
 *
 * Args: segments — the meeting's segments; legacyPath — the meeting-level file, if any;
 * contained — whether a path is a regular file inside the audio root.
 * Returns: Absolute paths in recording order.
 */
export function meetingAudioParts(segments: readonly LocalMeetingSegment[], legacyPath: string | undefined, contained: (path: string) => boolean): string[] {
  const parts = [...segments]
    .filter((segment) => segment.status !== 'recording' && segment.audioPath && contained(segment.audioPath))
    .sort((left, right) => left.createdAt - right.createdAt || left.id.localeCompare(right.id))
    .map((segment) => segment.audioPath as string);
  if (parts.length === 0 && legacyPath && contained(legacyPath)) return [legacyPath];
  return parts;
}

/**
 * The file name an exported part gets, numbered when there is more than one.
 *
 * Args: path — the part's file; index — its 0-based position; total — how many parts there are.
 * Returns: For example `meeting.webm` or `meeting-part-2-of-3.webm`.
 */
export function exportPartName(path: string, index: number, total: number): string {
  const extension = extname(path).toLowerCase() || '.webm';
  if (total <= 1) return `meeting${extension}`;
  const width = String(total).length;
  return `meeting-part-${String(index + 1).padStart(width, '0')}-of-${total}${extension}`;
}
