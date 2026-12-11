"""Microphone loudness -> mouth opening, for when the camera can't see you.

Deliberately simple: an envelope follower, not phoneme recognition.
Loudness already rises and falls with syllables, which reads as talking.
Two cheap tricks keep other sounds out:

- only the voice band (about 120-3500 Hz) counts, so hiss, hum and the sharp
  top end of a key click weigh little;
- a sound must last a moment (60 ms) before the mouth opens: a keyboard click
  is over in 10-30 ms, a syllable isn't. Once talking, short pauses between
  syllables don't close the gate again.

Audio is analysed in memory and never stored.
"""

from __future__ import annotations

import logging
import math

import numpy as np

log = logging.getLogger(__name__)

VOICE_BAND_HZ = (120.0, 3500.0)


class VoiceMeter:
    """Blocks of samples in, mouth openness (0..1) out. No audio device: testable."""

    def __init__(
        self,
        floor_db: float = -42.0,
        range_db: float = 28.0,
        attack_s: float = 0.03,
        release_s: float = 0.12,
        samplerate: int = 16000,
        blocksize: int = 320,  # 20 ms
        min_voice_s: float = 0.06,  # shorter sounds (key clicks) don't open the mouth
        hangover_s: float = 0.25,  # pauses shorter than this keep talking going
    ) -> None:
        self.floor_db = floor_db
        self.range_db = range_db
        block_s = blocksize / samplerate
        self._a_att = 1.0 - math.exp(-block_s / attack_s)
        self._a_rel = 1.0 - math.exp(-block_s / release_s)
        self._need = max(1, math.ceil(min_voice_s / block_s - 1e-9))
        self._hang = max(1, math.ceil(hangover_s / block_s - 1e-9))
        self._above = 0  # consecutive blocks above the floor
        self._quiet = self._hang  # consecutive blocks below it
        self._talking = False
        self._env = 0.0
        self.db = -120.0  # loudness of the last block, for level meters
        self._window = np.hanning(blocksize).astype(np.float32)
        freqs = np.fft.rfftfreq(blocksize, 1.0 / samplerate)
        self._band = (freqs >= VOICE_BAND_HZ[0]) & (freqs <= VOICE_BAND_HZ[1])
        # Mean power of the windowed block, one-sided spectrum (Parseval).
        self._scale = 2.0 / (blocksize * float(np.sum(self._window**2)))

    def level_db(self, block: np.ndarray) -> float:
        """Loudness of the voice band, in dB like an RMS (a full-scale sine is about -3)."""
        x = np.asarray(block, np.float32).reshape(-1)
        if x.shape[0] != self._window.shape[0]:  # a short block: plain RMS
            return 10.0 * math.log10(float(np.mean(np.square(x))) + 1e-12)
        spec = np.fft.rfft(x * self._window)
        power = float(np.sum(np.abs(spec[self._band]) ** 2)) * self._scale * len(x)
        return 10.0 * math.log10(power / len(x) + 1e-12)

    def feed(self, block: np.ndarray) -> float:
        self.db = self.level_db(block)
        level = min(max((self.db - self.floor_db) / self.range_db, 0.0), 1.0)
        if level > 0.0:
            self._above += 1
            self._quiet = 0
        else:
            self._above = 0
            self._quiet += 1
        if self._above >= self._need:
            self._talking = True  # lasted long enough: a voice, not a click
        elif self._quiet >= self._hang:
            self._talking = False  # a real pause, not the gap between two syllables
        target = level if self._talking else 0.0
        a = self._a_att if target > self._env else self._a_rel
        self._env += a * (target - self._env)
        return self._env

    @property
    def mouth(self) -> float:
        return self._env


class MicLevel:
    def __init__(
        self,
        floor_db: float = -42.0,
        samplerate: int = 16000,
        blocksize: int = 320,  # 20 ms
        device: int | str | None = None,
        **meter_options,
    ) -> None:
        import sounddevice as sd  # optional at runtime; ships with mediapipe

        self.meter = VoiceMeter(floor_db=floor_db, samplerate=samplerate, blocksize=blocksize,
                                **meter_options)
        self._stream = sd.InputStream(
            samplerate=samplerate,
            blocksize=blocksize,
            channels=1,
            dtype="float32",
            device=device,
            callback=self._callback,
        )

    def _callback(self, indata, frames, time_info, status) -> None:  # noqa: ARG002
        self.meter.feed(indata[:, 0])

    def mouth(self) -> float:
        return self.meter.mouth

    def db(self) -> float:
        """Loudness of the voice band right now, in dB (compare with the threshold)."""
        return self.meter.db

    def start(self) -> MicLevel:
        self._stream.start()
        return self

    def stop(self) -> None:
        self._stream.stop()
        self._stream.close()


def mic_device(setting: str) -> int | str | None:
    """The ``mic_device`` setting for sounddevice: "" = default, "2" = index, else a name."""
    setting = setting.strip()
    if not setting:
        return None
    return int(setting) if setting.isdigit() else setting


def list_mic_devices() -> list[dict]:
    """Input devices: [{"index": 1, "name": "...", "default": True}, ...]."""
    import sounddevice as sd

    default = sd.default.device[0]  # (input, output) pair
    return [{"index": i, "name": dev["name"], "default": i == default}
            for i, dev in enumerate(sd.query_devices()) if dev["max_input_channels"] > 0]


def list_mics() -> list[str]:
    return [f"{'*' if d['default'] else ' '} {d['index']:2}  {d['name']}" for d in list_mic_devices()]


def try_open_mic(**kwargs) -> MicLevel | None:
    try:
        return MicLevel(**kwargs).start()
    except Exception as exc:  # no device, no permission, no PortAudio...
        log.warning("Microphone disabled: %s", exc)
        return None
