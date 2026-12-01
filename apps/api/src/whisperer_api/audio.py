"""Decode uploaded recordings to 16 kHz mono samples for on-device speech models.

PyAV (the ``local`` extra) bundles its own FFmpeg libraries, so decoding needs no
system ffmpeg. It is imported only when on-device speech is used.
"""

from __future__ import annotations

import io
from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

SAMPLE_RATE = 16_000
_DEFAULT_MAX_SECONDS = 2 * 60 * 60
# Pin the demuxer from the declared media type so FFmpeg never probes for
# playlist or concatenation formats that can reference other files or URLs.
_DEMUXERS = {
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/wave": "wav",
    "audio/webm": "matroska",
    "video/webm": "matroska",
    "audio/ogg": "ogg",
    "application/ogg": "ogg",
    "audio/mpeg": "mp3",
    "audio/mp4": "mov",
    "audio/flac": "flac",
    "audio/aac": "aac",
}


WEBM_MAGIC = b"\x1a\x45\xdf\xa3"
"""The EBML header that starts every WebM (Matroska) file."""


def _mpeg_frame(data: bytes) -> bool:
    """Recognise an MPEG audio or ADTS frame sync: eleven set bits.

    Args:
        data: The first bytes of an upload.

    Returns:
        Whether the bytes start with a frame sync.
    """
    return len(data) >= 2 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0


_SIGNATURES: dict[str, Callable[[bytes], bool]] = {
    "wav": lambda data: data[:4] == b"RIFF" and data[8:12] == b"WAVE",
    "matroska": lambda data: data[:4] == WEBM_MAGIC,
    "ogg": lambda data: data[:4] == b"OggS",
    "mp3": lambda data: data[:3] == b"ID3" or _mpeg_frame(data),
    "mov": lambda data: data[4:8] == b"ftyp",
    "flac": lambda data: data[:4] == b"fLaC",
    "aac": lambda data: data[:3] == b"ID3" or _mpeg_frame(data),
}


def audio_bytes_match(data: bytes, content_type: str) -> bool:
    """Check that an upload's first bytes match its declared, accepted audio type.

    A declared ``audio/*`` type alone is not trusted: the bytes must carry that format's
    signature, so another kind of file is refused before it reaches any speech provider.

    Args:
        data: The upload, or at least its first 16 bytes.
        content_type: Declared media type, parameters allowed.

    Returns:
        Whether the type is accepted and the bytes look like it.
    """
    demuxer = _DEMUXERS.get(content_type.lower().split(";", 1)[0].strip())
    return demuxer is not None and _SIGNATURES[demuxer](data[:16])


class AudioDecodeError(ValueError):
    """Signal an upload that is not decodable audio within the configured bounds.

    Args:
        message: Safe explanation without audio content.
    """


def decode_audio(
    data: bytes, content_type: str, *, max_seconds: float = _DEFAULT_MAX_SECONDS
) -> Any:  # noqa: ANN401 - NumPy is an optional dependency
    """Decode one audio upload to a float32 mono 16 kHz NumPy array.

    Args:
        data: Complete uploaded audio bytes.
        content_type: Declared media type; selects an allowlisted demuxer.
        max_seconds: Largest decoded duration accepted before aborting.

    Returns:
        One-dimensional float32 samples in the range -1.0 to 1.0.

    Raises:
        AudioDecodeError: If the format is unsupported, undecodable, silent of
            samples, or longer than ``max_seconds``.
    """
    demuxer = _DEMUXERS.get(content_type.lower().split(";", 1)[0].strip())
    if demuxer is None:
        raise AudioDecodeError("This audio format is not supported on this device.")
    av = import_module("av")
    numpy = import_module("numpy")
    limit = int(max_seconds * SAMPLE_RATE)
    chunks: list[Any] = []
    total = 0
    try:
        with av.open(io.BytesIO(data), mode="r", format=demuxer) as container:
            if not container.streams.audio:
                raise AudioDecodeError("The recording contains no audio.")
            stream = container.streams.audio[0]
            resampler = av.AudioResampler(format="flt", layout="mono", rate=SAMPLE_RATE)
            for frame in container.decode(stream):
                for converted in resampler.resample(frame):
                    total = _append(chunks, converted, total, limit)
            for converted in resampler.resample(None):
                total = _append(chunks, converted, total, limit)
    except AudioDecodeError:
        raise
    except (av.FFmpegError, ValueError, OSError, IndexError) as error:
        raise AudioDecodeError("The recording could not be decoded.") from error
    if total == 0:
        raise AudioDecodeError("The recording contains no audio.")
    samples = numpy.concatenate(chunks).astype(numpy.float32, copy=False)
    return numpy.clip(samples, -1.0, 1.0)


def _append(chunks: list[Any], frame: Any, total: int, limit: int) -> int:  # noqa: ANN401
    """Append one resampled frame while enforcing the decoded duration bound.

    Args:
        chunks: Accumulated sample arrays.
        frame: Resampled packed float mono audio frame.
        total: Samples accumulated so far.
        limit: Maximum accepted sample count.

    Returns:
        Updated sample count.

    Raises:
        AudioDecodeError: If the bound is exceeded.
    """
    samples = frame.to_ndarray().reshape(-1)
    total += int(samples.shape[0])
    if total > limit:
        raise AudioDecodeError("The recording is longer than this device accepts.")
    chunks.append(samples)
    return total
