"""Digital send levels before Windows and voice-chat processing."""

import math
from collections import deque

from .mix import audioop


def dbfs(rms):
    return 20 * math.log10(max(1e-5, rms))


class PcmLevel:
    """Keep three seconds of block energies, without keeping any audio."""

    def __init__(self):
        self.blocks = deque()
        self.frames = self.energy = 0
        self.db = None

    def push(self, data, frames, rate):
        power = audioop.rms(data, 2) ** 2 * frames
        self.blocks.append((frames, power))
        self.energy += power
        self.frames += frames
        while self.frames - self.blocks[0][0] >= rate * 3:
            count, old = self.blocks.popleft()
            self.frames -= count
            self.energy -= old
        self.db = dbfs(math.sqrt(self.energy / self.frames) / 32768)
