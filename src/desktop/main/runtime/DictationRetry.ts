/** Dictations this short get two bounded attempts; longer ones keep one. */
const SHORT_DICTATION_MS = 60_000;
/** The longest a dictation waits in total, as before. */
const TOTAL_TIMEOUT_MS = 120_000;

/**
 * Transcribes one dictation. A short dictation gets two attempts of 60 s each: the second runs only
 * when the first came back empty or timed out, and never after cancellation. The total wait stays
 * at 120 s. A whisper-base dictation once returned nothing within 120 s and its manual retry worked
 * (#19); this makes that retry automatic. Other failures, and long dictations, are not retried.
 *
 * Args: attempt — sends the audio with the caller's signal and a timeout in milliseconds;
 * options — the cancellation signal and the dictation's length.
 * Returns: The first non-empty result, or the last result.
 */
export async function transcribeDictation<T extends { text: string }>(
  attempt: (signal: AbortSignal, timeoutMs: number) => Promise<T>,
  options: { signal: AbortSignal; durationMs: number },
): Promise<T> {
  if (options.durationMs > SHORT_DICTATION_MS) return attempt(options.signal, TOTAL_TIMEOUT_MS);
  const half = TOTAL_TIMEOUT_MS / 2;
  try {
    const first = await attempt(options.signal, half);
    if (first.text.trim() || options.signal.aborted) return first;
  } catch (error) {
    if (options.signal.aborted || !(error instanceof Error) || error.name !== 'TimeoutError') throw error;
  }
  return attempt(options.signal, half);
}
