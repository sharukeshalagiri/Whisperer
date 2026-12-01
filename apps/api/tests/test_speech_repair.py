"""Dropped-passage repair for transducer speech models (issue #18)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from whisperer_api import speech_repair
from whisperer_api.speech_repair import find_gaps, frame_levels, recognize_with_repair

RATE = 16_000
SLOT = 0.4  # One synthetic word every 0.4 s: a 0.3 s tone, then 0.1 s of silence.
TONE = 0.3


def _word_audio(count: int, *, first: int = 0) -> np.ndarray:
    """Return ``count`` tone bursts whose pitch encodes each word's number."""
    pieces = []
    for index in range(first, first + count):
        t = np.arange(int(TONE * RATE)) / RATE
        # A syllable-shaped swell and fade, so loudness varies the way speech does.
        envelope = np.sin(np.pi * np.arange(t.shape[0]) / t.shape[0]) ** 2
        pieces.append(0.3 * envelope * np.sin(2 * np.pi * (300 + 20 * index) * t))
        pieces.append(np.zeros(int((SLOT - TONE) * RATE)))
    return np.concatenate(pieces).astype(np.float32)


@dataclass
class Result:
    """A stand-in for onnx-asr's ``TimestampedResult``."""

    text: str
    timestamps: list[float] | None
    tokens: list[str] | None


class DroppingModel:
    """Reads tone bursts back as words, and skips 10 to 20 s of any window longer than 25 s."""

    def __init__(self) -> None:
        self.calls: list[float] = []

    def __call__(self, samples: Any) -> Result:
        duration = samples.shape[0] / RATE
        self.calls.append(duration)
        loud = np.abs(samples) > 0.05
        tokens: list[str] = []
        stamps: list[float] = []
        index = 0
        while index < loud.shape[0]:
            if not loud[index]:
                index += 1
                continue
            end = index
            while end < loud.shape[0] and loud[end : end + 80].any():
                end += 1
            run = samples[index:end]
            start_s = index / RATE
            is_word = int(0.15 * RATE) <= run.shape[0] <= RATE  # A 6 s drone is not a word.
            if is_word and not (duration > 25 and 10 <= start_s < 20):
                crossings = int(np.count_nonzero(np.diff(np.signbit(run))))
                frequency = crossings / (2 * run.shape[0] / RATE)
                tokens.append(f" w{round((frequency - 300) / 20)}")
                stamps.append(start_s)
            index = end
        return Result("".join(tokens).strip(), stamps, tokens)


def _words(text: str) -> list[int]:
    return [int(word[1:]) for word in text.split()]


def test_recovers_a_dropped_passage_in_order() -> None:
    """A 10 s token-free stretch over speech is recognized again and spliced in place."""
    model = DroppingModel()
    text = recognize_with_repair(model, _word_audio(75))

    assert _words(text) == list(range(75))
    assert len(model.calls) == 2
    assert model.calls[1] < 11


def test_window_without_gaps_keeps_the_model_text() -> None:
    """Nothing changes, and nothing runs twice, when the model kept every word."""
    model = DroppingModel()
    audio = _word_audio(50)  # 20 s: the fake drops nothing at this length.

    assert recognize_with_repair(model, audio) == model(audio).text
    assert len(model.calls) == 2  # One from the repair, one from the comparison above.


def test_a_real_pause_is_not_treated_as_a_dropped_passage() -> None:
    """Silence has no voiced frames, so a long pause between sentences stays a pause."""
    model = DroppingModel()
    audio = np.concatenate(
        [_word_audio(20), np.zeros(6 * RATE, dtype=np.float32), _word_audio(20, first=20)]
    )

    assert _words(recognize_with_repair(model, audio)) == list(range(40))
    assert len(model.calls) == 1


def test_find_gaps_needs_length_and_voicing() -> None:
    """Short stretches and mostly silent stretches are not gaps."""
    speech = frame_levels(_word_audio(30))  # 12 s of continuous speech.
    assert find_gaps([0.0, 1.0, 2.0], 12.0, speech) == [(2.0, 12.0)]
    assert find_gaps([0.0, 2.5, 5.0, 7.5, 10.0], 12.0, speech) == []

    silent = frame_levels(np.concatenate([_word_audio(5), np.zeros(10 * RATE, dtype=np.float32)]))
    assert find_gaps([0.0, 0.4, 0.8, 1.2, 1.6], 12.0, silent) == []


def test_a_steady_hum_is_not_treated_as_a_dropped_passage() -> None:
    """A hum is loud but does not rise and fall like speech, so it is never re-recognized."""
    t = np.arange(6 * RATE) / RATE
    hum = (0.2 * np.sin(2 * np.pi * 120 * t)).astype(np.float32)
    model = DroppingModel()
    audio = np.concatenate([_word_audio(20), hum, _word_audio(20, first=20)])

    assert _words(recognize_with_repair(model, audio)) == list(range(40))
    assert len(model.calls) == 1


def _split(samples: Any) -> list[Any]:
    """The chunking the provider uses for gap retries."""
    from whisperer_api.inference import _windows
    from whisperer_api.speech_repair import REPAIR_CHUNK_SECONDS

    return _windows(samples, REPAIR_CHUNK_SECONDS)


class EmptyLongModel(DroppingModel):
    """Returns nothing at all for any input longer than 25 s: the whole window is dropped."""

    def __call__(self, samples: Any) -> Result:
        if samples.shape[0] / RATE > 25:
            self.calls.append(samples.shape[0] / RATE)
            return Result("", [], [])
        return super().__call__(samples)


def test_a_window_with_no_words_at_all_is_recognized_again() -> None:
    """An empty result over speech is the largest possible drop, not a reason to stop."""
    model = EmptyLongModel()
    assert _words(recognize_with_repair(model, _word_audio(75), _split)) == list(range(75))


class RedroppingModel(DroppingModel):
    """Drops the middle third of anything longer than 12 s, so long gap retries drop again."""

    def __call__(self, samples: Any) -> Result:
        result = DroppingModel.__call__(self, samples)
        duration = samples.shape[0] / RATE
        if duration <= 12 or not result.tokens or result.timestamps is None:
            return result
        keep = [
            i for i, at in enumerate(result.timestamps) if not duration / 3 <= at < 2 * duration / 3
        ]
        tokens = [result.tokens[i] for i in keep]
        return Result("".join(tokens).strip(), [result.timestamps[i] for i in keep], tokens)


def test_a_long_gap_is_recognized_again_in_short_chunks() -> None:
    """Splitting a long gap keeps every retry short enough not to drop again."""
    model = RedroppingModel()
    assert _words(recognize_with_repair(model, _word_audio(75), _split)) == list(range(75))


def test_boundary_word_recognized_twice_is_kept_once() -> None:
    """A word at the edge of the gap is not duplicated when the segment repeats it."""
    assert speech_repair._without_overlap("one two", "Two three four", "four five") == "three"
    assert speech_repair._without_overlap("", "three", "") == "three"


class _TimestampedAdapter:
    def __init__(self, model: DroppingModel) -> None:
        self._model = model

    def recognize(self, samples: Any, *, sample_rate: int) -> Result:
        assert sample_rate == RATE
        return self._model(samples)


class _FakeRecognizer:
    def __init__(self) -> None:
        self.model = DroppingModel()
        self.timestamp_requests = 0

    def recognize(self, samples: Any, *, sample_rate: int, **options: Any) -> str:
        return self.model(samples).text

    def with_timestamps(self) -> _TimestampedAdapter:
        self.timestamp_requests += 1
        return _TimestampedAdapter(self.model)


def _provider(tmp_path: Path, model_id: str, recognizer: _FakeRecognizer) -> Any:
    from whisperer_api.inference import OnnxSpeechProvider
    from whisperer_api.model_store import CATALOG, ModelStore

    class InstalledStore(ModelStore):
        def is_installed(self, spec: object) -> bool:  # type: ignore[override]
            return True

        def verify(self, spec: object) -> Path:  # type: ignore[override]
            return tmp_path

    # The tests call _recognize with samples directly: decoding audio needs the 'local' extra.
    return OnnxSpeechProvider(
        InstalledStore(tmp_path, httpx.AsyncClient),
        CATALOG[model_id],
        loader=lambda spec, path: recognizer,
    )


def test_parakeet_provider_repairs_each_window(tmp_path: Path) -> None:
    """The on-device Parakeet path recovers a passage the model skipped."""
    recognizer = _FakeRecognizer()
    provider = _provider(tmp_path, "istupakov/parakeet-tdt-0.6b-v3-onnx", recognizer)
    loaded = asyncio.run(provider._ensure_loaded())
    audio = _word_audio(75)
    provider.spec = replace(provider.spec, window_seconds=60.0)

    assert _words(provider._recognize(loaded, audio, "en")) == list(range(75))
    assert recognizer.timestamp_requests == 1


def test_whisper_provider_keeps_its_plain_path(tmp_path: Path) -> None:
    """Whisper reports no token times, so it never asks for them."""
    recognizer = _FakeRecognizer()
    provider = _provider(tmp_path, "istupakov/whisper-base-onnx", recognizer)
    loaded = asyncio.run(provider._ensure_loaded())

    provider._recognize(loaded, _word_audio(20), "en")
    assert recognizer.timestamp_requests == 0
