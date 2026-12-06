"""Translate between Tasmota MQTT payloads and native infrared timings."""

import json
import re

MAX_DURATION = 65535
MAX_TIMINGS = 512
_COMPACT_TOKEN = re.compile(r"[+-][0-9]{1,5}|[A-Za-z]")


def _signed_durations(durations: list[int]) -> list[int]:
    if not durations or len(durations) > MAX_TIMINGS or any(
        type(item) is not int or not 1 <= item <= MAX_DURATION for item in durations
    ):
        raise ValueError("Invalid raw IR durations")
    return [duration if index % 2 == 0 else -duration for index, duration in enumerate(durations)]


def _expand_compact(raw: str) -> list[int]:
    if len(raw) > MAX_TIMINGS * 6:
        raise ValueError("Too many raw IR timings")

    durations: list[int] = []
    dictionary: list[int] = []
    end = 0
    for match in _COMPACT_TOKEN.finditer(raw):
        token = match[0]
        if match.start() != end or len(durations) >= MAX_TIMINGS:
            raise ValueError("Invalid compact IR data")
        end = match.end()
        if token[0] in "+-":
            value = int(token)
            duration = abs(value)
            if duration not in dictionary and len(dictionary) < 26:
                dictionary.append(duration)
        else:
            index = ord(token.upper()) - ord("A")
            if index >= len(dictionary):
                raise ValueError("Unknown compact IR timing")
            duration = dictionary[index]
            value = duration if token.isupper() else -duration

        if not value or (value > 0) != (len(durations) % 2 == 0):
            raise ValueError("Invalid raw IR polarity")
        durations.append(duration)

    if end != len(raw):
        raise ValueError("Invalid compact IR data")
    return _signed_durations(durations)


def decode_result(payload: str) -> list[int] | None:
    """Decode a fresh IrReceived frame with complete raw timings."""
    try:
        message = json.loads(payload)
        if not isinstance(message, dict):
            return None
        signal = message.get("IrReceived")
        if not isinstance(signal, dict) or signal.get("Repeat", 0):
            return None
        raw = signal.get("RawData", message.get("RawData"))
        info = signal.get("RawDataInfo", message.get("RawDataInfo"))
        if isinstance(info, list) and len(info) >= 3 and (info[0] != info[1] or info[2]):
            return None

        if isinstance(raw, list):
            timings = _signed_durations(raw)
        elif isinstance(raw, str):
            timings = _expand_compact(raw)
        else:
            return None
        return timings if len(timings) >= 7 else None
    except (ValueError, RecursionError):
        return None


def encode_irsend(timings: list[int], modulation: int) -> str:
    """Encode signed timings and a carrier in Hz for Tasmota's raw sender."""
    carrier = round(modulation / 1000)
    if not 1 <= carrier <= 1000:
        raise ValueError("Invalid IR carrier")
    durations = [abs(timing) for timing in timings]
    if _signed_durations(durations) != timings:
        raise ValueError("Invalid raw IR polarity")
    return ",".join(str(item) for item in (carrier, *durations))
