"""Tests for KAKU PPM command encoding."""

import pytest

from rf_protocols import ModulationType, RadioFrequencyCommand
from rf_protocols.commands.kaku import KakuCommand


def test_kaku_command_rf_parameters() -> None:
    """KakuCommand stores expected RF command metadata."""
    cmd = KakuCommand(id=47113, group=False, channel=1, on=True, timebase_us=275)
    assert cmd.frequency == 433_920_000
    assert cmd.modulation == ModulationType.OOK
    assert cmd.repeat_count == 4
    assert cmd.symbol_rate is None
    assert cmd.output_power is None


def test_kaku_command_is_radio_frequency_command() -> None:
    """KakuCommand is a RadioFrequencyCommand subclass."""
    cmd = KakuCommand(id=47113, group=False, channel=1, on=True, timebase_us=275)
    assert isinstance(cmd, RadioFrequencyCommand)


def test_kaku_command_stores_parameters() -> None:
    """Constructor parameters are stored on the command."""
    cmd = KakuCommand(id=123, group=True, channel=16, on=False)
    assert cmd.id == 123
    assert cmd.group is True
    assert cmd.channel == 16
    assert cmd.on is False
    assert cmd.dimlevel is None


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"id": -1, "group": False, "channel": 1, "on": True}, "id"),
        ({"id": 1 << 26, "group": False, "channel": 1, "on": True}, "id"),
        ({"id": 1, "group": False, "channel": 0, "on": True}, "channel"),
        ({"id": 1, "group": False, "channel": 17, "on": True}, "channel"),
        ({"id": 1, "group": False, "channel": 1}, "exactly one"),
        ({"id": 1, "group": False, "channel": 1, "on": True, "dimlevel": 50}, "exactly one"),
        ({"id": 1, "group": False, "channel": 1, "dimlevel": -1}, "dimlevel"),
        ({"id": 1, "group": False, "channel": 1, "dimlevel": 101}, "dimlevel"),
        ({"id": 1, "group": False, "on": True}, "channel"),
    ],
)
def test_kaku_command_rejects_invalid_parameters(
    kwargs: dict[str, object],
    message: str,
) -> None:
    """Constructor rejects invalid ranges and mode combinations."""
    with pytest.raises(ValueError, match=message):
        KakuCommand(**kwargs)  # pyright: ignore[reportArgumentType]


def test_kaku_command_on_off_frame_length() -> None:
    """On/off mode encodes 32 symbols: sync + 32 symbols + pause."""
    cmd = KakuCommand(id=47113, group=False, channel=1, on=True, timebase_us=100)
    timings = cmd.get_raw_timings()
    assert len(timings) == 2 + 32 * 4 + 2
    assert timings[:2] == [100, -1100]
    assert timings[-2:] == [100, -3900]


def test_kaku_command_dim_frame_length() -> None:
    """Dimming mode encodes 36 symbols: sync + 36 symbols + pause."""
    cmd = KakuCommand(id=47113, group=True, channel=16, dimlevel=60, timebase_us=100)
    timings = cmd.get_raw_timings()
    assert len(timings) == 2 + 36 * 4 + 2
    assert timings[:2] == [100, -1100]
    assert timings[-2:] == [100, -3900]


def test_kaku_command_dimlevel_affects_timings() -> None:
    """Different dim levels produce different encoded payload symbols."""
    base = {"id": 47113, "group": False, "channel": 2}
    low = KakuCommand(**base, dimlevel=20).get_raw_timings()
    high = KakuCommand(**base, dimlevel=80).get_raw_timings()
    assert low != high


def test_kaku_command_on_off_affects_timings() -> None:
    """On and off commands differ when all other parameters are equal."""
    base = {"id": 47113, "group": False, "channel": 2}
    on_timings = KakuCommand(**base, on=True).get_raw_timings()
    off_timings = KakuCommand(**base, on=False).get_raw_timings()
    assert on_timings != off_timings


def test_kaku_command_group_without_channel_defaults_to_channel_1() -> None:
    """When group=True and channel is omitted, channel defaults to 1."""
    cmd = KakuCommand(id=123, group=True, on=True)
    assert cmd.channel == 1


def test_kaku_command_group_without_channel_matches_explicit_channel_1() -> None:
    """Group command without channel produces same timings as channel=1."""
    implicit = KakuCommand(id=123, group=True, on=True).get_raw_timings()
    explicit = KakuCommand(id=123, group=True, channel=1, on=True).get_raw_timings()
    assert implicit == explicit


@pytest.mark.parametrize(
    "kwargs",
    [
        pytest.param({"id": 47113, "group": False, "channel": 3, "on": True}, id="on"),
        pytest.param({"id": 0, "group": False, "channel": 1, "on": False}, id="off"),
        pytest.param(
            {"id": (1 << 26) - 1, "group": True, "channel": 16, "on": False},
            id="group",
        ),
        pytest.param(
            {"id": 47113, "group": False, "channel": 2, "dimlevel": 60}, id="dim"
        ),
        pytest.param(
            {"id": 47113, "group": True, "channel": 1, "dimlevel": 100},
            id="group_dim",
        ),
    ],
)
def test_kaku_command_from_raw_timings_round_trip(kwargs: dict[str, object]) -> None:
    """Decoding encoded timings gives back the command parameters."""
    timings = KakuCommand(**kwargs).get_raw_timings()  # pyright: ignore[reportArgumentType]

    decoded = KakuCommand.from_raw_timings(timings)

    assert decoded is not None
    assert decoded.id == kwargs["id"]
    assert decoded.group == kwargs["group"]
    assert decoded.channel == kwargs["channel"]
    assert decoded.on == kwargs.get("on")
    assert decoded.dimlevel == kwargs.get("dimlevel")


def test_kaku_command_from_raw_timings_receiver_distortion() -> None:
    """A frame with shortened pulses and stretched spaces decodes.

    Receivers report pulses shorter and spaces longer than sent.
    """
    timings = KakuCommand(
        id=0xCAC142, group=False, channel=1, on=False
    ).get_raw_timings()
    distorted = [
        timing - 125 if timing > 0 else timing - 75 + (index % 3) * 25
        for index, timing in enumerate(timings)
    ]

    decoded = KakuCommand.from_raw_timings(distorted)

    assert decoded is not None
    assert decoded.id == 0xCAC142
    assert decoded.group is False
    assert decoded.channel == 1
    assert decoded.on is False


@pytest.mark.parametrize("timebase_us", [250, 275, 375])
def test_kaku_command_from_raw_timings_timebase(timebase_us: int) -> None:
    """Frames with a different time base decode."""
    timings = KakuCommand(
        id=47113, group=False, channel=5, on=True, timebase_us=timebase_us
    ).get_raw_timings()

    decoded = KakuCommand.from_raw_timings(timings)

    assert decoded is not None
    assert decoded.channel == 5
    assert decoded.timebase_us == 275


def test_kaku_command_from_raw_timings_repeats_and_noise() -> None:
    """The frame is found after noise and in a capture of several repeats."""
    frame = KakuCommand(id=47113, group=False, channel=4, on=True).get_raw_timings()
    noise = [300, -900, 900, -300, 300, -9000]

    decoded = KakuCommand.from_raw_timings([*noise, *frame, *frame, *frame])

    assert decoded is not None
    assert decoded.id == 47113
    assert decoded.channel == 4


def test_kaku_command_from_raw_timings_starts_mid_frame() -> None:
    """A capture that starts within a frame decodes the next repeat."""
    frame = KakuCommand(id=47113, group=False, channel=4, on=False).get_raw_timings()

    decoded = KakuCommand.from_raw_timings([*frame[41:], *frame])

    assert decoded is not None
    assert decoded.on is False


def test_kaku_command_from_raw_timings_merges_same_sign() -> None:
    """Spaces split in two and leading spaces do not break decoding."""
    frame = KakuCommand(id=47113, group=False, channel=4, on=True).get_raw_timings()
    split = [-500, frame[0], frame[1] // 2, frame[1] - frame[1] // 2, *frame[2:]]

    decoded = KakuCommand.from_raw_timings(split)

    assert decoded is not None
    assert decoded.id == 47113


def test_kaku_command_from_raw_timings_without_final_space() -> None:
    """A capture that ends on the last pulse of a frame decodes."""
    frame = KakuCommand(id=47113, group=False, channel=1, on=False).get_raw_timings()

    decoded = KakuCommand.from_raw_timings(frame[:-3])

    assert decoded is not None
    assert decoded.on is False


@pytest.mark.parametrize(
    "timings",
    [
        pytest.param([], id="empty"),
        pytest.param([275, -3025], id="sync_only"),
        pytest.param(
            KakuCommand(id=1, group=False, channel=1, on=True).get_raw_timings()[:60],
            id="truncated",
        ),
        pytest.param([350, -1050, 1050, -350] * 24 + [350, -10850], id="other_protocol"),
        pytest.param(
            [
                *KakuCommand(id=1, group=False, channel=1, on=True).get_raw_timings()[
                    :20
                ],
                275,
                -275,
                275,
                -275,
                *KakuCommand(id=1, group=False, channel=1, on=True).get_raw_timings()[
                    24:
                ],
            ],
            id="x_symbol_outside_on_off_position",
        ),
    ],
)
def test_kaku_command_from_raw_timings_invalid(timings: list[int]) -> None:
    """Timings without a valid KAKU frame decode to None."""
    assert KakuCommand.from_raw_timings(timings) is None
