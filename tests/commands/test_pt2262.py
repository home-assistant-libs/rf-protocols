"""Tests for PT2262 tristate command encoding."""

import pytest

from rf_protocols import ModulationType, RadioFrequencyCommand
from rf_protocols.commands.pt2262 import (
    BrennenstuhlRCS1000Command,
    ITTristateCommand,
    PT2262Command,
)


def test_pt2262_command_rf_parameters() -> None:
    """PT2262Command stores expected RF command metadata."""
    cmd = PT2262Command(data="000000000FFF", timebase_us=275)
    assert cmd.frequency == 433_920_000
    assert cmd.modulation == ModulationType.OOK
    assert cmd.repeat_count == 5
    assert cmd.symbol_rate is None
    assert cmd.output_power is None


def test_pt2262_command_is_radio_frequency_command() -> None:
    """PT2262Command is a RadioFrequencyCommand subclass."""
    cmd = PT2262Command(data="000000000FFF", timebase_us=275)
    assert isinstance(cmd, RadioFrequencyCommand)


def test_pt2262_command_normalizes_data_to_uppercase() -> None:
    """Lowercase tristate symbols are accepted and normalized."""
    cmd = PT2262Command(data="000000000ffx", timebase_us=275)
    assert cmd.data == "000000000FFX"


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ("0000", "exactly 12"),
        ("0000000000000", "exactly 12"),
        ("00000000000Z", "only symbols"),
    ],
)
def test_pt2262_command_rejects_invalid_data(data: str, message: str) -> None:
    """Data must be exactly 12 tristate symbols from {0, 1, F, X}."""
    with pytest.raises(ValueError, match=message):
        PT2262Command(data=data, timebase_us=275)


def test_pt2262_command_encodes_expected_timings_for_all_zeroes() -> None:
    """12 zero symbols plus sync produce the expected pulse sequence."""
    cmd = PT2262Command(data="000000000000", timebase_us=100)
    short = 100
    long = 300
    expected = ([short, -long, short, -long] * 12) + [short, -3_100]
    assert cmd.get_raw_timings() == expected


@pytest.mark.parametrize(
    ("housecode", "encoded_housecode"),
    [("10000", "0FFFF"), ("00101", "FF0F0")],
)
def test_brennenstuhl_encodes_housecode_msb_first(
    housecode: str, encoded_housecode: str
) -> None:
    """Brennenstuhl house-code bits are transmitted in input order."""
    cmd = BrennenstuhlRCS1000Command(
        housecode=housecode, channel=1, onoff=True
    )

    assert cmd.data[:5] == encoded_housecode
    assert cmd.data[5:] == "0FFFF0F"


@pytest.mark.parametrize(
    ("channel", "encoded_channel"),
    [(1, "0FFF"), (2, "F0FF"), (3, "FF0F"), (4, "FFF0")],
)
def test_brennenstuhl_encodes_channel_lsb_first(
    channel: int, encoded_channel: str
) -> None:
    """Each channel is represented by its corresponding one-hot bit."""
    cmd = BrennenstuhlRCS1000Command(
        housecode="00000", channel=channel, onoff=True
    )

    assert cmd.data == f"FFFFF{encoded_channel}F0F"


@pytest.mark.parametrize(
    ("housecode", "channel", "group", "onoff", "expected"),
    [
        ("B", 2, 3, True, "F000F00F0FFF"),
        ("P", None, 1, False, "FFFFXX000FF0"),
    ],
)
def test_intertechno_encodes_housecode_channel_group_and_state(
    housecode: str,
    channel: int | None,
    group: int | None,
    onoff: bool,
    expected: str,
) -> None:
    """Intertechno fields use least-significant-bit-first encoding."""
    cmd = ITTristateCommand(
        housecode=housecode, channel=channel, group=group, onoff=onoff
    )

    assert cmd.data == expected


def test_pt2262_command_encodes_expected_timings_for_all_symbols() -> None:
    """Symbol encoding follows the protocol definition for 0, 1, F, and X."""
    cmd = PT2262Command(data="01FX01FX01FX", timebase_us=100)
    short = 100
    long = 300
    symbol_map = {
        "0": [short, -long, short, -long],
        "1": [long, -short, long, -short],
        "F": [short, -long, long, -short],
        "X": [short, -long, short, -short],
    }
    expected: list[int] = []
    for symbol in "01FX01FX01FX":
        expected.extend(symbol_map[symbol])
    expected.extend([short, -3_100])
    assert cmd.get_raw_timings() == expected
