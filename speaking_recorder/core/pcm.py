"""Shared 16-bit PCM operations for capture, monitoring and playback."""

import warnings

with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)  # stdlib until 3.12; audioop-lts after
    import audioop


def peak16(data):
    """Absolute peak, ignoring an incomplete trailing sample."""
    return audioop.max(data[:-1] if len(data) % 2 else data, 2)
