"""Capture from the selected native receiver and replay catalog commands."""

import asyncio

from infrared_protocols.commands.samsung36 import Samsung36Command

from homeassistant.components.infrared import (
    InfraredCommand,
    InfraredReceivedSignal,
    async_subscribe_receiver,
)
from homeassistant.core import HomeAssistant, callback


async def capture_frame(hass: HomeAssistant, receiver: str, timeout: float = 25) -> list[int]:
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
        result.set_result(timings)
        return True

    unsubscribe = async_subscribe_receiver(hass, receiver, receive)
    try:
        async with asyncio.timeout(timeout):
            return await result
    finally:
        unsubscribe()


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
        period = carrier * 0.241246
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
