"""Convert one learned Pronto press for a Tasmota compatibility test."""

import argparse


def encode_press(pronto: str) -> str:
    """Return a raw IRSend payload for one introductory or repeat-only frame."""
    words = pronto.split()
    if any(len(word) != 4 or any(c not in "0123456789abcdefABCDEF" for c in word) for word in words):
        raise ValueError("Pronto input must use four-digit hexadecimal words")

    if len(words) < 4:
        raise ValueError("Pronto input is missing its header")
    kind, divisor, intro_pairs, repeat_pairs = (int(word, 16) for word in words[:4])
    if kind != 0 or divisor == 0:
        raise ValueError("Expected learned Pronto format with a carrier")
    if len(words) != 4 + 2 * (intro_pairs + repeat_pairs) or not (intro_pairs or repeat_pairs):
        raise ValueError("Pronto frame lengths do not match the data")

    period_us = divisor * 0.241246
    frame = words[4 : 4 + 2 * (intro_pairs or repeat_pairs)]
    # The final space is the idle interval after a single press.
    timings_us = [round(int(word, 16) * period_us) for word in frame[:-1]]
    if any(not 0 < timing <= 65535 for timing in timings_us):
        raise ValueError("Pronto frame contains a timing outside Tasmota's raw range")

    carrier_khz = round(1000 / period_us)
    if not 1 <= carrier_khz <= 1000:
        raise ValueError("Pronto carrier cannot be represented in kHz")
    return ",".join(str(value) for value in (carrier_khz, *timings_us))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pronto", help="quoted learned Pronto string")
    args = parser.parse_args()
    try:
        print(encode_press(args.pronto))
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
