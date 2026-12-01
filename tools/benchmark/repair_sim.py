"""Simulation check for dropped-passage repair (issue #18), run by hand.

Synthesizes speech with espeak-ng, runs it through the shipped `_windows` splitter and
`speech_repair.recognize_with_repair` unchanged, and reports how much dropped speech comes back.

Two engines:

- ``pocketsphinx`` (default) needs no model download. A real decoder gives real token
  timestamps on real speech audio, and a dropper deletes 4 to 25 s runs of its tokens the way
  Parakeet does. Every result is scored against the same decoder's undropped output, so the
  numbers measure the repair, not the decoder's accuracy.
- ``parakeet`` loads the real catalog model from ``--model-dir`` and injects nothing: it scores
  the released path with and without repair against the synthesized text.

Usage:
  python repair_sim.py --api-src <apps/api/src> --out <results.json> [--engine pocketsphinx]
      [--model-dir <parakeet dir>] [--passages 16] [--seed 7] [--short-drop 0.0]

Needs espeak-ng on PATH, numpy, and pocketsphinx (or onnx-asr for the parakeet engine).
Writes only the results file given; generated audio stays in memory.
"""

from __future__ import annotations

import argparse
import io
import json
import random
import subprocess
import sys
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

RATE = 16_000
WORDS = (
    "the a this that our their every some many few market river city morning evening people team "
    "report meeting project budget plan window table garden station train road bridge school "
    "doctor teacher worker student family friend neighbor village country weather rain sun wind "
    "water coffee bread music story letter phone computer screen paper book door street light "
    "walk talk read write open close start finish build carry bring send call check move watch "
    "wait help share follow change explain remember forget decide expect improve deliver review "
    "quickly slowly carefully today tomorrow yesterday later early always never often usually "
    "small large quiet busy bright dark warm cold new old simple clear strong gentle careful "
    "and but because while after before during until although since when where"
).split()
TEMPLATES = (
    "{d} {n} will {v} the {n} {adv}",
    "{d} {adj} {n} {v} {d} {n} {p} the {n}",
    "{adv} the {n} and the {n} {v} {d} {adj} {n}",
    "we should {v} the {adj} {n} {p} {d} {n} {adv}",
    "{d} {n} said the {n} would {v} {adv} {p} the {adj} {n}",
)


def sentence(rng: random.Random) -> str:
    """One plain sentence from the fixed vocabulary."""
    pick = lambda start, end: WORDS[rng.randrange(start, end)]  # noqa: E731
    return rng.choice(TEMPLATES).format(
        d=pick(0, 7),
        n=pick(7, 64),
        v=pick(64, 96),
        adv=pick(96, 106),
        adj=pick(106, 122),
        p=pick(122, len(WORDS)),
    )


def synthesize(text: str, voice: str, speed: int) -> np.ndarray:
    """Speak text with espeak-ng and return 16 kHz mono float32 samples."""
    raw = subprocess.run(
        ["espeak-ng", "-v", voice, "-s", str(speed), "--stdout", text],
        capture_output=True,
        check=True,
    ).stdout
    with wave.open(io.BytesIO(raw)) as source:
        rate = source.getframerate()
        audio = (
            np.frombuffer(source.readframes(source.getnframes()), dtype="<i2").astype(np.float32)
            / 32768
        )
    times = np.arange(0, audio.shape[0] / rate, 1 / RATE)
    return np.interp(times, np.arange(audio.shape[0]) / rate, audio).astype(np.float32)


@dataclass
class Passage:
    """One synthesized recording, its text and the conditions it was made under."""

    samples: np.ndarray
    text: str
    conditions: dict[str, Any]


def make_passage(rng: random.Random, sentences: int) -> Passage:
    """Speech with varied voice, pace, pauses, a hum and background noise."""
    voice = rng.choice(["en-us", "en-gb", "en-us+m3"])
    speed = rng.choice([130, 160, 190, 220])
    noise_db = rng.choice([None, 30, 20, 12])
    pieces: list[np.ndarray] = []
    texts: list[str] = []
    long_pauses = hums = 0
    for _ in range(sentences):
        text = sentence(rng)
        texts.append(text)
        pieces.append(synthesize(text, voice, speed))
        if rng.random() < 0.08:
            long_pauses += 1
            pieces.append(np.zeros(int(rng.uniform(3.0, 6.0) * RATE), dtype=np.float32))
        elif rng.random() < 0.04:
            # A mains hum: loud and steady, but no words. It must not create text.
            hums += 1
            t = np.arange(int(rng.uniform(3.0, 6.0) * RATE)) / RATE
            pieces.append(
                (0.05 * np.sin(2 * np.pi * 120 * t) + 0.03 * np.sin(2 * np.pi * 240 * t)).astype(
                    np.float32
                )
            )
        else:
            pieces.append(np.zeros(int(rng.uniform(0.15, 1.2) * RATE), dtype=np.float32))
    samples = np.concatenate(pieces)
    if noise_db is not None:
        speech_power = (
            float(np.mean(np.square(samples[np.abs(samples) > 0.01])))
            if np.any(np.abs(samples) > 0.01)
            else 1e-4
        )
        noise = np.random.default_rng(rng.randrange(2**32)).normal(
            0, np.sqrt(speech_power / 10 ** (noise_db / 10)), samples.shape[0]
        )
        samples = (samples + noise).astype(np.float32)
    conditions = {
        "voice": voice,
        "speed_wpm": speed,
        "noise_snr_db": noise_db,
        "long_pauses": long_pauses,
        "hums": hums,
        "seconds": round(samples.shape[0] / RATE, 1),
    }
    return Passage(samples, " ".join(texts), conditions)


@dataclass
class Result:
    """The fields of onnx-asr's TimestampedResult that the repair reads."""

    text: str
    timestamps: list[float] | None
    tokens: list[str] | None


class Pocketsphinx:
    """A real decoder that reports word start times, shaped like onnx-asr's timestamped result."""

    def __call__(self, samples: np.ndarray) -> Result:
        from pocketsphinx import Decoder

        # A fresh decoder per call: a reused one carries noise normalization between
        # utterances, so the same audio would not always decode to the same words.
        decoder = Decoder(samprate=RATE, logfn="/dev/null")
        decoder.start_utt()
        decoder.process_raw(
            (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes(), full_utt=True
        )
        decoder.end_utt()
        words = [
            (seg.word.split("(")[0], seg.start_frame / 100)
            for seg in decoder.seg()
            if not seg.word.startswith(("<", "["))
        ]
        tokens = [f" {word}" for word, _ in words]
        return Result("".join(tokens).strip(), [start for _, start in words], tokens)


@dataclass
class Dropper:
    """Deletes runs of tokens from long windows, the way Parakeet skips passages."""

    base: Pocketsphinx
    rng: random.Random
    long_drop: float = 0.7
    short_drop: float = 0.0
    long_seconds: float = 15.0
    calls: int = 0
    dropped_spans: list[tuple[float, float]] = field(default_factory=list)

    def __call__(self, samples: np.ndarray) -> Result:
        self.calls += 1
        result = self.base(samples)
        duration = samples.shape[0] / RATE
        chance = self.long_drop if duration >= self.long_seconds else self.short_drop
        spans: list[tuple[float, float]] = []
        if result.timestamps and self.rng.random() < chance:
            for _ in range(2 if self.rng.random() < 0.3 else 1):
                length = min(self.rng.uniform(4.0, 25.0), max(0.0, duration - 1.0))
                start = self.rng.uniform(0.5, max(0.5, duration - length - 0.5))
                spans.append((start, start + length))
        if not spans:
            return result
        self.dropped_spans.extend(spans)
        keep = [
            i
            for i, at in enumerate(result.timestamps or [])
            if not any(a <= at < b for a, b in spans)
        ]
        tokens = [result.tokens[i] for i in keep] if result.tokens else []
        return Result(
            "".join(tokens).strip(),
            [result.timestamps[i] for i in keep] if result.timestamps else [],
            tokens,
        )


def align(reference: list[str], hypothesis: list[str]) -> dict[str, int]:
    """Count substitutions, deletions and insertions of a minimum edit alignment."""
    rows, cols = len(reference) + 1, len(hypothesis) + 1
    cost = np.zeros((rows, cols), dtype=np.int32)
    cost[:, 0] = np.arange(rows)
    cost[0, :] = np.arange(cols)
    for i in range(1, rows):
        ref = reference[i - 1]
        for j in range(1, cols):
            cost[i, j] = min(
                cost[i - 1, j] + 1,
                cost[i, j - 1] + 1,
                cost[i - 1, j - 1] + (ref != hypothesis[j - 1]),
            )
    s = d = ins = 0
    i, j = rows - 1, cols - 1
    while i > 0 or j > 0:
        if (
            i > 0
            and j > 0
            and cost[i, j] == cost[i - 1, j - 1] + (reference[i - 1] != hypothesis[j - 1])
        ):
            s += reference[i - 1] != hypothesis[j - 1]
            i, j = i - 1, j - 1
        elif i > 0 and cost[i, j] == cost[i - 1, j] + 1:
            d, i = d + 1, i - 1
        else:
            ins, j = ins + 1, j - 1
    return {
        "substitutions": s,
        "deletions": d,
        "insertions": ins,
        "reference_words": len(reference),
    }


def words(text: str) -> list[str]:
    """Lowercase words without punctuation."""
    return [
        w
        for w in "".join(c if c.isalnum() or c in " '" else " " for c in text.lower()).split()
        if w
    ]


def run_pocketsphinx(
    passages: list[Passage], args: argparse.Namespace, windows: Any, repair: Any
) -> dict[str, Any]:  # noqa: ANN401
    """Inject drops into a real decoder's output and measure what the repair restores."""
    base = Pocketsphinx()
    rng = random.Random(args.seed + 1)
    rows = []
    for index, passage in enumerate(passages):
        parts = windows(passage.samples, args.window)
        oracle = " ".join(base(part).text for part in parts)
        control_model = Dropper(base, random.Random(0), long_drop=0.0)
        control = " ".join(repair(control_model, part) for part in parts)
        # Each window gets the same seeded dropper in both runs, so both see identical drops.
        seeds = [rng.randrange(2**32) for _ in parts]
        droppers = [
            Dropper(base, random.Random(seed), short_drop=args.short_drop) for seed in seeds
        ]
        dropped = " ".join(
            dropper(part).text for dropper, part in zip(droppers, parts, strict=True)
        )
        repairers = [
            Dropper(base, random.Random(seed), short_drop=args.short_drop) for seed in seeds
        ]
        repaired = " ".join(
            repair(dropper, part) for dropper, part in zip(repairers, parts, strict=True)
        )
        rows.append(
            {
                "passage": index,
                **passage.conditions,
                "windows": len(parts),
                "no_drop_with_repair_vs_oracle": align(words(oracle), words(control)),
                "control_rerecognitions": control_model.calls - len(parts),
                "dropped_vs_oracle": align(words(oracle), words(dropped)),
                "repaired_vs_oracle": align(words(oracle), words(repaired)),
                "repaired_decoder_calls": sum(d.calls for d in repairers),
                "drops_injected": sum(len(d.dropped_spans) for d in droppers),
            }
        )
        print(
            f"passage {index}: {passage.conditions['seconds']} s, "
            f"dropped D={rows[-1]['dropped_vs_oracle']['deletions']}, "
            f"repaired D={rows[-1]['repaired_vs_oracle']['deletions']}",
            flush=True,
        )
    return {"rows": rows, "summary": summarize(rows)}


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Totals across passages."""

    def total(key: str, field_name: str) -> int:
        return sum(row[key][field_name] for row in rows)

    reference = total("repaired_vs_oracle", "reference_words")
    return {
        "reference_words": reference,
        "control_differences": sum(
            total("no_drop_with_repair_vs_oracle", f)
            for f in ("substitutions", "deletions", "insertions")
        ),
        "dropped": {
            f: total("dropped_vs_oracle", f) for f in ("substitutions", "deletions", "insertions")
        },
        "repaired": {
            f: total("repaired_vs_oracle", f) for f in ("substitutions", "deletions", "insertions")
        },
    }


def run_parakeet(
    passages: list[Passage], args: argparse.Namespace, windows: Any, repair: Any
) -> dict[str, Any]:  # noqa: ANN401
    """Score the real model with and without repair against the synthesized text."""
    from whisperer_api.inference import load_onnx_asr
    from whisperer_api.model_store import CATALOG

    recognizer = load_onnx_asr(CATALOG["istupakov/parakeet-tdt-0.6b-v3-onnx"], Path(args.model_dir))
    timestamped = recognizer.with_timestamps()
    model = lambda samples: timestamped.recognize(samples, sample_rate=RATE)  # noqa: E731
    rows = []
    for index, passage in enumerate(passages):
        parts = windows(passage.samples, args.window)
        plain = " ".join(model(part).text.strip() for part in parts)
        repaired = " ".join(repair(model, part) for part in parts)
        rows.append(
            {
                "passage": index,
                **passage.conditions,
                "plain_vs_text": align(words(passage.text), words(plain)),
                "repaired_vs_text": align(words(passage.text), words(repaired)),
            }
        )
        print(
            f"passage {index}: plain D={rows[-1]['plain_vs_text']['deletions']}, repaired D={rows[-1]['repaired_vs_text']['deletions']}",
            flush=True,
        )
    return {"rows": rows}


def main() -> None:
    """Build the passages, run the chosen engine and write the results file."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--api-src", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--engine", choices=["pocketsphinx", "parakeet"], default="pocketsphinx")
    parser.add_argument("--model-dir")
    parser.add_argument("--passages", type=int, default=16)
    parser.add_argument("--sentences", type=int, default=24)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--window", type=float, default=30.0)
    parser.add_argument(
        "--short-drop", type=float, default=0.0, help="Drop chance in re-recognized segments."
    )
    args = parser.parse_args()
    sys.path.insert(0, str(args.api_src))
    from whisperer_api.inference import _windows
    from whisperer_api.speech_repair import REPAIR_CHUNK_SECONDS, recognize_with_repair

    def repair(model: Any, samples: np.ndarray) -> str:  # noqa: ANN401
        """The shipped repair, with the same gap chunking the provider uses."""
        return recognize_with_repair(model, samples, lambda x: _windows(x, REPAIR_CHUNK_SECONDS))

    rng = random.Random(args.seed)
    started = time.perf_counter()
    passages = [make_passage(rng, args.sentences) for _ in range(args.passages)]
    engine = run_parakeet if args.engine == "parakeet" else run_pocketsphinx
    results = engine(passages, args, _windows, repair)
    results["arguments"] = {k: str(v) for k, v in vars(args).items()}
    results["seconds"] = round(time.perf_counter() - started, 1)
    args.out.write_text(json.dumps(results, indent=2))
    print(json.dumps(results.get("summary", {}), indent=2))


if __name__ == "__main__":
    main()
