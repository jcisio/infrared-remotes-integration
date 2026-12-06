"""Capture and replay commands using native infrared hardware."""

import asyncio

from infrared_protocols.commands.samsung36 import Samsung36Command

from homeassistant.components.infrared import (
    InfraredCommand,
    InfraredReceivedSignal,
    async_subscribe_receiver,
)
from homeassistant.core import HomeAssistant, callback


_PRONTO_CLOCK_US = 0.241246


async def capture_frame(
    hass: HomeAssistant, receiver: str, timeout: float = 25,
) -> InfraredReceivedSignal:
    """Collect one usable frame; remove the receiver callback on every exit."""
    result = asyncio.get_running_loop().create_future()

    @callback
    def receive(signal: InfraredReceivedSignal) -> bool:
        if result.done():
            return False
        timings = list(signal.timings)
        if len(timings) % 2 == 0 and timings and timings[-1] < 0:
            timings.pop()
        if not 7 <= len(timings) <= 511 or any(
            not 0 < (timing if i % 2 == 0 else -timing) <= 65535
            for i, timing in enumerate(timings)
        ):
            return False
        result.set_result(InfraredReceivedSignal(timings=timings, modulation=signal.modulation))
        return True

    unsubscribe = async_subscribe_receiver(hass, receiver, receive)
    try:
        async with asyncio.timeout(timeout):
            return await result
    finally:
        unsubscribe()


def learned_pronto(signal: InfraredReceivedSignal) -> str:
    """Encode a single press, using 38 kHz when the receiver has no carrier reading."""
    carrier = round(1_000_000 / ((signal.modulation or 38_000) * _PRONTO_CLOCK_US))
    if not 1 <= carrier <= 0xFFFF:
        raise ValueError("Invalid carrier frequency")
    period = carrier * _PRONTO_CLOCK_US
    max_word = min(0xFFFF, int(65535 / period))
    words = [min(max_word, max(1, round(abs(timing) / period))) for timing in signal.timings]
    words.append(1)  # Pronto needs a final space, which ProfileCommand omits.
    return " ".join(f"{word:04X}" for word in (0, carrier, len(words) // 2, 0, *words))


def decode_match_key(timings: list[int]) -> dict[str, int | str] | None:
    """Return a decoded catalog key for a supported capture."""
    if len(timings) == 77 and (decoded := Samsung36Command.from_raw_timings(timings)):
        return {"protocol": "samsung36", "address": decoded.address, "code": decoded.command}
    return None


class ProfileCommand(InfraredCommand):
    """One press from a learned Pronto frame."""

    def __init__(self, pronto: str) -> None:
        words = [int(word, 16) for word in pronto.split()]
        kind, carrier, intro, repeat = words[:4]
        if kind != 0 or not carrier or len(words) != 4 + 2 * (intro + repeat) or not (intro or repeat):
            raise ValueError("Invalid Pronto signal")
        period = carrier * _PRONTO_CLOCK_US
        timings = words[4:4 + 2 * (intro or repeat) - 1]
        if any(not 0 < int(timing * period + 0.5) <= 65535 for timing in timings):
            raise ValueError("Invalid pulse duration")
        self._timings = [
            int(timing * period + 0.5) * (1 if index % 2 == 0 else -1)
            for index, timing in enumerate(timings)
        ]
        super().__init__(modulation=round(1_000_000 / period))

    def get_raw_timings(self) -> list[int]:
        return self._timings.copy()
