"""Recover passages a transducer speech model left out of a window.

Parakeet TDT sometimes emits no tokens for several seconds of clear speech in the
middle of a window, then carries on correctly (issue #18). The words are lost,
not misheard, so the gap is visible: a long stretch between token timestamps
over audio that is plainly voiced. Each such gap is recognized again on its own,
which the model handles, and the text is spliced back in order.

Only windows that contain a suspicious gap change. A window without one returns
the model's own text untouched, so normal dictation is unaffected.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from importlib import import_module
from itertools import pairwise
from typing import Any, Protocol

SAMPLE_RATE = 16_000
MIN_GAP_SECONDS = 3.0
"""Shortest token-free stretch treated as a dropped passage. The shortest measured drop was
11 words, about 4 s at read-speech pace, so 3 s catches it with margin."""
MIN_VOICED_FRACTION = 0.6
"""Share of a gap that must be voiced. On synthesized speech from clean to 12 dB SNR, speech
regions read at least 0.89 voiced and silent pauses at most 0.19 (tools/benchmark/repair_sim.py)."""
MIN_MODULATION = 0.25
"""Spread of log energy over a gap's loud frames. Speech rises and falls with each syllable and
read at least 0.47 even at 12 dB SNR; a steady hum read 0.04. It keeps hums and drones out."""
_EDGE_TRIM_SECONDS = (
    0.5,
    0.2,
)  # The tail of the word that opens a gap, and the lead-in of the next.
_HANGOVER_FRAMES = 12  # 240 ms: bridges the short silences between words.
_FRAME = 320  # 20 ms at 16 kHz.
_LEAD_IN_SECONDS = 0.4  # Skip the token that opens the gap, so it is not recognized twice.
_TAIL_SECONDS = 0.1
_MAX_DEPTH = 2
_MIN_CHUNK_SAMPLES = 1_600  # 0.1 s.
REPAIR_CHUNK_SECONDS = 10.0
"""Longest piece a skipped gap is recognized in."""


class TimestampedText(Protocol):
    """The parts of an onnx-asr ``TimestampedResult`` used here.

    Args:
        None.
    """

    text: str
    timestamps: list[float] | None
    tokens: list[str] | None


Recognize = Callable[[Any], TimestampedText]
"""Recognize one 16 kHz mono window and return text with per-token start times."""

Split = Callable[[Any], list[Any]]
"""Cut 16 kHz mono samples into consecutive shorter chunks."""


def frame_levels(samples: Any) -> Any:  # noqa: ANN401
    """Return the natural log of each 20 ms frame's RMS energy.

    Args:
        samples: 16 kHz mono float32 samples.

    Returns:
        One float per whole frame.
    """
    numpy = import_module("numpy")
    usable = (int(samples.shape[0]) // _FRAME) * _FRAME
    rms = numpy.sqrt(
        numpy.square(samples[:usable].astype("float64")).reshape(-1, _FRAME).mean(axis=1)
    )
    levels: Any = numpy.log(rms + 1e-6)
    return levels


def _loud_frames(levels: Any) -> Any:  # noqa: ANN401
    """Mark frames louder than the window's own noise floor.

    Speech sits well above the quietest tenth of the window; a window with no pauses at all
    caps the threshold at a quarter of its loud frames so continuous speech still counts.

    Args:
        levels: Log frame energies from ``frame_levels``.

    Returns:
        A boolean array with one entry per frame.
    """
    numpy = import_module("numpy")
    rms = numpy.exp(levels)
    floor = float(numpy.percentile(rms, 10))
    loud = float(numpy.percentile(rms, 90))
    threshold = max(0.005, min(floor * 3.0, loud * 0.25))
    above: Any = rms > threshold
    return above


def voiced_frames(levels: Any) -> Any:  # noqa: ANN401
    """Mark frames as voiced by energy against the window's own floor, bridging word gaps.

    Args:
        levels: Log frame energies from ``frame_levels``.

    Returns:
        A boolean array with one entry per frame.
    """
    numpy = import_module("numpy")
    if len(levels) == 0:
        return numpy.zeros(0, dtype=bool)
    window = numpy.ones(2 * _HANGOVER_FRAMES + 1, dtype=int)
    voiced: Any = numpy.convolve(_loud_frames(levels).astype(int), window, mode="same") > 0
    return voiced


def find_gaps(
    timestamps: Sequence[float],
    duration: float,
    levels: Any,  # noqa: ANN401
) -> list[tuple[float, float]]:
    """Return token-free stretches long, voiced and modulated enough to be dropped speech.

    Args:
        timestamps: Start time in seconds of each emitted token, ascending.
        duration: Window length in seconds.
        levels: Log frame energies from ``frame_levels``.

    Returns:
        ``(start, end)`` pairs in seconds, in order.
    """
    frames = len(levels)
    if frames == 0:
        return []
    voiced = voiced_frames(levels)
    loud = _loud_frames(levels)
    bounds = [0.0, *timestamps, duration]
    gaps: list[tuple[float, float]] = []
    for index, (start, end) in enumerate(pairwise(bounds)):
        if end - start < MIN_GAP_SECONDS:
            continue
        # Judge the interior: the word that opens the gap is still sounding just after its token.
        lead = _EDGE_TRIM_SECONDS[0] if index > 0 else 0.0
        first = min(frames, int((start + lead) * SAMPLE_RATE) // _FRAME)
        last = min(frames, int((end - _EDGE_TRIM_SECONDS[1]) * SAMPLE_RATE) // _FRAME)
        if last - first < 10:
            continue
        interior_loud = levels[first:last][loud[first:last]]
        if (
            float(voiced[first:last].mean()) >= MIN_VOICED_FRACTION
            and interior_loud.shape[0] >= 10
            and float(interior_loud.std()) >= MIN_MODULATION
        ):
            gaps.append((start, end))
    return gaps


def _join(tokens: Sequence[str]) -> str:
    """Join subword tokens, whose word starts carry a leading space, into text.

    Args:
        tokens: Decoded tokens.

    Returns:
        Text with single spaces.
    """
    return re.sub(r"\s+", " ", "".join(tokens)).strip()


def _word_key(word: str) -> str:
    """Compare words without case or punctuation.

    Args:
        word: One word.

    Returns:
        The word lowercased, with punctuation removed.
    """
    return re.sub(r"\W", "", word).lower()


def _without_overlap(before: str, middle: str, after: str) -> str:
    """Drop a word the re-recognized gap repeats from either side of it.

    Args:
        before: Text before the gap.
        middle: Text recognized inside the gap.
        after: Text after the gap.

    Returns:
        The gap text without a duplicated boundary word.
    """
    words = middle.split()
    if words and before.split() and _word_key(words[0]) == _word_key(before.split()[-1]):
        words = words[1:]
    if words and after.split() and _word_key(words[-1]) == _word_key(after.split()[0]):
        words = words[:-1]
    return " ".join(words)


def recognize_with_repair(
    recognize: Recognize,
    samples: Any,  # noqa: ANN401
    split: Split | None = None,
    depth: int = 0,
) -> str:
    """Recognize a window and re-recognize any voiced stretch the model skipped.

    A window that came back with no words at all is checked too: that is the largest drop.

    Args:
        recognize: Timestamped recognizer for one window.
        samples: 16 kHz mono float32 samples.
        split: Cuts a long gap into shorter chunks at quiet points before it is recognized
            again, since a transducer drops passages less often in shorter input.
        depth: Recursion depth; a repaired chunk is itself checked, a bounded number of times.

    Returns:
        Recognized text, with recovered passages in place.
    """
    result = recognize(samples)
    tokens, timestamps = result.tokens, result.timestamps
    if (
        tokens is None
        or timestamps is None
        or len(tokens) != len(timestamps)
        or depth >= _MAX_DEPTH
    ):
        return result.text.strip()
    duration = int(samples.shape[0]) / SAMPLE_RATE
    gaps = find_gaps(timestamps, duration, frame_levels(samples))
    if not gaps:
        return result.text.strip()

    pieces: list[str] = []
    cursor = 0
    for start, end in gaps:
        boundary = next((i for i, at in enumerate(timestamps) if at >= end), len(tokens))
        before = _join(tokens[cursor:boundary])
        lead_in = _LEAD_IN_SECONDS if start > 0 else 0.0
        segment = samples[
            int((start + lead_in) * SAMPLE_RATE) : int(
                max(start, end - _TAIL_SECONDS) * SAMPLE_RATE
            )
        ]
        chunks = split(segment) if split is not None else [segment]
        middle = " ".join(
            text
            for chunk in chunks
            if chunk.shape[0] >= _MIN_CHUNK_SAMPLES
            and (text := recognize_with_repair(recognize, chunk, split, depth + 1))
        )
        after = _join(tokens[boundary:])
        pieces.extend([before, _without_overlap(before, middle, after)])
        cursor = boundary
    pieces.append(_join(tokens[cursor:]))
    return " ".join(piece for piece in pieces if piece)
