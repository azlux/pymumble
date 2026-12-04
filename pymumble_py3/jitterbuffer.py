"""编码包重排与有界播放时钟；缺包由调用方的 Opus 解码器隐藏。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Packet:
    audio: bytes
    sequence: int
    samples: int
    target: int
    terminator: bool
    arrival: float


class JitterBuffer:
    MIN_DELAY = 0.040
    MAX_DELAY = 0.100
    MAX_SPAN = 24
    MAX_MISSING = 8
    RESTART_AFTER = 0.200

    def __init__(self):
        self.packets = {}
        self.sequence = None
        self.deadline = None
        self.last_arrival = None
        self.last_transit = None
        self.jitter = 0.0
        self.delay = self.MIN_DELAY
        self.missing = 0
        self.target = None
        self.started = False
        self.reset_decoder = False
        self.played_until = None
        self.stats = dict(received=0, late=0, duplicate=0, concealed=0,
                          resets=0)

    def clear(self):
        self.packets.clear()
        self.sequence = None
        self.deadline = None
        self.started = False
        self.last_transit = None

    def put(self, packet):
        if self.sequence is None:
            if (self.played_until is not None and
                    packet.arrival - self.last_arrival < self.RESTART_AFTER and
                    packet.sequence < self.played_until):
                self.stats['late'] += 1
                return
            self._start(packet)
        elif (packet.target != self.target or
              packet.arrival - self.last_arrival >= self.RESTART_AFTER):
            self._start(packet)
        span = packet.samples // 480
        if not self.started and packet.sequence < self.sequence:
            difference = self.sequence - packet.sequence
            if difference <= self.MAX_SPAN:
                self.sequence = packet.sequence
        if packet.sequence < self.sequence:
            self.stats['late'] += 1
            return
        if packet.sequence - self.sequence + span > self.MAX_SPAN:
            self.stats['late'] += 1
            return
        if packet.sequence in self.packets:
            self.stats['duplicate'] += 1
            return
        if any(packet.sequence < queued.sequence + queued.samples // 480 and
               queued.sequence < packet.sequence + span
               for queued in self.packets.values()):
            self.stats['duplicate'] += 1
            return
        transit = packet.arrival - packet.sequence * 0.01
        if self.last_transit is not None:
            variation = abs(transit - self.last_transit)
            self.jitter += (variation - self.jitter) / 16
        self.last_transit = transit
        self.last_arrival = packet.arrival
        self.packets[packet.sequence] = packet
        self.stats['received'] += 1

    def _start(self, packet):
        self.clear()
        self.delay = min(self.MAX_DELAY, self.MIN_DELAY + 4 * self.jitter)
        self.sequence = packet.sequence
        self.deadline = packet.arrival + self.delay
        self.last_arrival = packet.arrival
        self.target = packet.target
        self.missing = 0
        self.reset_decoder = True
        self.played_until = None

    def pop(self, now):
        if self.sequence is None or now + 1e-9 < self.deadline:
            return None
        if now - self.deadline > self.MAX_SPAN * 0.01:
            self.stats['resets'] += 1
            self.clear()
            return None
        packet = self.packets.pop(self.sequence, None)
        self.started = True
        if packet is not None:
            self.missing = 0
            span = packet.samples // 480
            self.sequence += span
            self.played_until = self.sequence
            self.deadline += span * 0.01
            ending = packet.terminator and not self.packets
            if ending:
                self.clear()
            return packet, ending, False
        self.missing += 1
        self.stats['concealed'] += 1
        packet = Packet(b'', self.sequence, 480, self.target, False, now)
        self.sequence += 1
        self.played_until = self.sequence
        self.deadline += 0.01
        ending = self.missing >= self.MAX_MISSING
        if ending:
            self.clear()
        return packet, ending, True