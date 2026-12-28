"""Protocol for KAKU compatible devices.

Pulse Position Modulation with 32 or 36 symbols, used by self-learning
Intertechno-type sockets and compatible devices (for example some Hama models).

Symbols use a time base ``T``:

             ____      ____
Bit 0    : _|    |____|    |____________________
            |<1T>|<1T>|<1T>|<--------5T-------->|

             ____                      ____
Bit 1    : _|    |____________________|    |____
            |<1T>|<--------5T-------->|<1T>|<1T>|

             ____      ____
Bit X    : _|    |____|    |____
            |<1T>|<1T>|<1T>|<1T>|

             ____
Sync     : _|    |_________ _ _ _ ________
            |<1T>|<----------11T--------->|

             ____
Pause    : _|    |___________ _ _ _ ____________
            |<1T>|<-----------39T-------------->|

Telegram layout:
- Sync
- 32 or 36 symbols
- Pause

Each transmission is typically repeated four times.

Common bit assignment for KAKU-style devices:
- 26 bits system code
- 1 bit group (0=single, 1=group)
- 1 bit on/off
- 4 bits channel

Dimming commands:
- 26 bits system code
- 1 bit group (0=single, 1=group)
- 1 bit X
- 4 bits channel
- 4 bits dim level (0-15)

Manufacturer-specific notes from the reference:
- Intertechno (self-learning): step duration around 275 us
- Hama 00121938: similar format, step duration around 250 us, inverted channel bits

Reference chapter:
https://www.seegel-systeme.de/2015/09/05/funksteckdosen-mit-dem-raspberry-pi-steuern/
"""

from __future__ import annotations

from collections.abc import Sequence
from statistics import median
from typing import Self, override

from . import ModulationType, RadioFrequencyCommand

_DEFAULT_FREQUENCY = 433_920_000
_DEFAULT_REPEATS = 4
_DEFAULT_TIMEBASE_US = 275

_ON_OFF_FRAME_SYMBOL_COUNT = 32
_DIM_FRAME_SYMBOL_COUNT = 36
_DURATIONS_PER_SYMBOL = 4
_ON_OFF_SYMBOL_INDEX = 27
_LONG_DURATION_THRESHOLD_T = 2.5
_MIN_SYNC_SPACE_T = 6


def _normalize(timings: Sequence[int]) -> list[int]:
    """Return absolute durations that alternate pulse/space, starting with a pulse."""
    durations: list[int] = []
    last_positive: bool | None = None
    for timing in timings:
        if timing == 0:
            continue
        positive = timing > 0
        if positive == last_positive:
            durations[-1] += abs(timing)
            continue
        if not durations and not positive:
            continue
        durations.append(abs(timing))
        last_positive = positive
    return durations


def _decode_symbols(durations: list[int], start: int) -> str | None:
    """Decode symbols of a frame.

    Returns "0", "1" and "X", or None if it is not a KAKU frame.
    """
    sync_space_us = durations[start + 1]
    data_durations_us = durations[
        start + 2 : start + 2 + _DIM_FRAME_SYMBOL_COUNT * _DURATIONS_PER_SYMBOL
    ]
    on_off_frame_duration_count = _ON_OFF_FRAME_SYMBOL_COUNT * _DURATIONS_PER_SYMBOL
    # The capture ended before the space of the last symbol.
    if len(data_durations_us) < on_off_frame_duration_count - 1:
        return None

    # 3 of the 4 durations of each symbol are 1T.
    # Receivers shorten pulses and lengthen spaces, measure T per frame.
    timebase_us = median(data_durations_us[:on_off_frame_duration_count])
    if sync_space_us < _MIN_SYNC_SPACE_T * timebase_us:
        return None
    long_duration_threshold_us = _LONG_DURATION_THRESHOLD_T * timebase_us

    symbols: list[str] = []
    expected_symbol_count = _ON_OFF_FRAME_SYMBOL_COUNT
    while len(symbols) < expected_symbol_count:
        first = len(symbols) * _DURATIONS_PER_SYMBOL
        symbol_durations_us = data_durations_us[first : first + _DURATIONS_PER_SYMBOL]
        if len(symbol_durations_us) < _DURATIONS_PER_SYMBOL - 1:
            return None
        is_long = [
            duration_us > long_duration_threshold_us
            for duration_us in symbol_durations_us
        ]
        # A missing last space is the silence after the frame.
        if len(is_long) == _DURATIONS_PER_SYMBOL - 1:
            is_long.append(True)

        pulse_1_long, space_1_long, pulse_2_long, space_2_long = is_long

        if pulse_1_long or pulse_2_long:
            return None
        if not space_1_long and space_2_long:
            symbols.append("0")
        elif space_1_long and not space_2_long:
            symbols.append("1")
        elif (
            not space_1_long
            and not space_2_long
            and len(symbols) == _ON_OFF_SYMBOL_INDEX
        ):
            symbols.append("X")
            expected_symbol_count = _DIM_FRAME_SYMBOL_COUNT
        else:
            return None

    return "".join(symbols)


class KakuCommand(RadioFrequencyCommand):
    """Encode a KAKU-compatible PPM frame.

    Data layout is either:
    - 32 symbols: 26-bit id, group bit, on/off bit, 4-bit channel
    - 36 symbols: 26-bit id, group bit, X symbol, 4-bit channel, 4-bit dim level
    """

    id: int
    group: bool
    channel: int
    on: bool | None
    dimlevel: int | None
    timebase_us: int

    def __init__(
        self,
        *,
        id: int,
        group: bool,
        channel: int | None = None,
        on: bool | None = None,
        dimlevel: int | None = None,
        frame_repeats: int = _DEFAULT_REPEATS,
        frequency: int = _DEFAULT_FREQUENCY,
        timebase_us: int = _DEFAULT_TIMEBASE_US,
    ) -> None:
        """Initialize the KAKU command."""

        if id < 0 or id >= (1 << 26):
            raise ValueError("id must be in range 0..67108863 (26-bit)")
        if channel is None:
            if not group:
                raise ValueError("channel is required when group is False")
            channel = 1
        if channel < 1 or channel > 16:
            raise ValueError("channel must be in range 1..16")
        if (on is None) == (dimlevel is None):
            raise ValueError("provide exactly one of 'on' or 'dimlevel'")
        if dimlevel is not None and (dimlevel < 0 or dimlevel > 100):
            raise ValueError("dimlevel must be in range 0..100")

        super().__init__(
            frequency=frequency,
            modulation=ModulationType.OOK,
            repeat_count=frame_repeats,
        )
        self.id = id
        self.group = group
        self.channel = channel
        self.on = on
        self.dimlevel = dimlevel
        self.timebase_us = timebase_us

    @classmethod
    def from_raw_timings(cls, timings: Sequence[int]) -> Self | None:
        """Decode the first found KAKU frame in the timings."""
        durations = _normalize(timings)
        for start in range(0, len(durations) - 1, 2):
            sync_pulse_us, sync_space_us = durations[start], durations[start + 1]
            # The sync pulse is 1T, so a shorter space cannot be the sync.
            if sync_space_us < _MIN_SYNC_SPACE_T * sync_pulse_us:
                continue
            if (symbols := _decode_symbols(durations, start)) is None:
                continue

            channel = int(symbols[28:32], 2) + 1
            group = symbols[26] == "1"
            if symbols[_ON_OFF_SYMBOL_INDEX] == "X":
                dim_steps = int(symbols[32:36], 2)
                return cls(
                    id=int(symbols[:26], 2),
                    group=group,
                    channel=channel,
                    dimlevel=round(dim_steps * 100 / 15),
                )
            return cls(
                id=int(symbols[:26], 2),
                group=group,
                channel=channel,
                on=symbols[_ON_OFF_SYMBOL_INDEX] == "1",
            )
        return None

    @override
    def get_raw_timings(self) -> list[int]:
        """Compute KAKU PPM frame timings."""
        _symbols = {
            "0": [
                self.timebase_us,
                -self.timebase_us,
                self.timebase_us,
                -5 * self.timebase_us,
            ],
            "1": [
                self.timebase_us,
                -5 * self.timebase_us,
                self.timebase_us,
                -self.timebase_us,
            ],
            "X": [
                self.timebase_us,
                -self.timebase_us,
                self.timebase_us,
                -self.timebase_us,
            ],
            "sync": [self.timebase_us, -11 * self.timebase_us],
            "pause": [self.timebase_us, -39 * self.timebase_us],
        }

        # add ID and group bit
        symstr: list[str] = [*format(self.id, "026b"), "1" if self.group else "0"]

        if self.dimlevel is None:
            # add on/off bit
            symstr.append("1" if self.on else "0")
        else:
            # add X symbol
            symstr.append("X")

        symstr.extend(format(self.channel - 1, "04b"))
        if self.dimlevel is not None:
            dim_steps = round(self.dimlevel * 15 / 100)
            symstr.extend(format(dim_steps, "04b"))

        timings: list[int] = []
        timings.extend(_symbols["sync"])
        for s in symstr:
            timings.extend(_symbols[s])
        timings.extend(_symbols["pause"])

        return timings
