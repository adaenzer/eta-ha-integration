"""Tests for frame building and parsing."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from custom_components.eta_heater.const import strip_unit, unit_from_name
from custom_components.eta_heater.protocol import (
    KEY_YES,
    DisplayContent,
    Frame,
    FrameParser,
    MonitorEntry,
    build_frame,
    build_monitor_list,
    clean_display_text,
    display_mirror_request,
    key_request,
    parse_display,
    parse_display_tail,
    parse_monitor_entry,
    parse_values,
    readable,
    sms_command_request,
    subscribe_request,
    to_signed,
)


def _parse(*chunks: bytes) -> list[Frame]:
    frames: list[Frame] = []
    parser = FrameParser(frames.append)
    for chunk in chunks:
        parser.feed(chunk)
    return frames


def test_build_frame() -> None:
    """Frames carry length and checksum of the payload."""
    assert build_frame("ME") == b"{ME\x00\x00}"
    assert build_frame("MA", b"\x02\x01") == b"{MA\x02\x03\x02\x01}"


def test_subscribe_request() -> None:
    """Subscriptions list node and big endian index per value."""
    frame = subscribe_request(30, [(8, 1), (9, 300)])
    assert frame[5:-1] == bytes([30, 8, 0, 1, 9, 1, 44])


def test_parse_chunked_and_concatenated() -> None:
    """Frames are reassembled across chunks and split when concatenated."""
    md = build_frame("MD", bytes([8, 0, 1, 2, 140]))
    err = build_frame("IM", "Störung Saugzug".encode("latin-1"))
    frames = _parse(md[:3], md[3:] + err[:7], err[7:])
    assert [f.service for f in frames] == ["MD", "IM"]
    assert frames[1].text == "Störung Saugzug"
    assert frames[1].is_error


def test_resync_after_garbage() -> None:
    """Bytes before a frame start are discarded."""
    frames = _parse(b"\x00xx}" + build_frame("ME") + b"zz{", b"MD\x00\x00}")
    assert [f.service for f in frames] == ["ME", "MD"]


def test_bad_checksum() -> None:
    """Bad checksums drop normal frames but keep error frames."""
    bad_md = b"{MD\x05\x00" + bytes([8, 0, 1, 2, 140]) + b"}"
    for service in ("IM", "SE", "SS"):
        bad_err = b"{" + service.encode() + b"\x03\x00abc}"
        frames = _parse(bad_md + bad_err)
        assert [(f.service, f.checksum_ok) for f in frames] == [(service, False)]


def test_values_and_entries() -> None:
    """Values are signed and scaled by the entry's divider."""
    assert to_signed(0xFFF6) == -10
    assert to_signed(0x7FFF) == 0x7FFF
    assert parse_values(bytes([8, 0, 1, 2, 140, 9, 1, 44, 0, 1])) == {
        (8, 1): 652,
        (9, 300): 1,
    }
    assert parse_values(b"\x01\x02") is None

    entry = parse_monitor_entry(bytes([8, 0, 1, 0, 176, 0, 0, 10, 0]) + b" Kessel ")
    assert entry is not None
    assert (entry.key, entry.value_type, entry.name) == ((8, 1), 176, "Kessel")
    assert entry.scale(652) == 65.2
    assert entry.scale(0xFFF6) == -1.0
    assert MonitorEntry.from_dict(entry.as_dict()) == entry
    assert parse_monitor_entry(b"") is None


def test_divider_is_16_bit() -> None:
    """The divider spans header bytes 6 and 7."""
    entry = parse_monitor_entry(bytes([40, 0, 19, 0, 65, 2, 3, 232, 2]) + b"Strom")
    assert entry is not None
    assert entry.divider == 1000
    assert entry.scale(1500) == 1.5


def test_stale_fragment_dropped() -> None:
    """An incomplete frame does not swallow a frame arriving much later."""
    frames: list[Frame] = []
    parser = FrameParser(frames.append)
    md = build_frame("MD", bytes([8, 0, 1, 2, 140]))
    with patch("custom_components.eta_heater.protocol.monotonic", return_value=10.0):
        parser.feed(md[:6])
    with patch("custom_components.eta_heater.protocol.monotonic", return_value=11.0):
        parser.feed(md[6:])
    assert [f.service for f in frames] == ["MD"]

    with patch("custom_components.eta_heater.protocol.monotonic", return_value=20.0):
        parser.feed(md[:6])
    with patch("custom_components.eta_heater.protocol.monotonic", return_value=25.0):
        parser.feed(md)
    assert [f.service for f in frames] == ["MD", "MD"]


def test_build_monitor_list() -> None:
    """Headings are dropped, duplicates merged and context recorded."""

    def entry(node: int, index: int, value_type: int, name: str, level: int = 0):
        header = (node, index // 256, index % 256, 0, value_type, 0, 0, 1, 0)
        return MonitorEntry.from_header(header, name, level)

    entries = build_monitor_list(
        [
            entry(0, 0, 0, "HACKGUTSTEUERUNG"),
            entry(40, 22, 5, "STOKERSCHNECKE"),
            entry(40, 19, 65, "Stoker Strom"),
            entry(40, 33, 37, "Erwärmung"),
            entry(40, 23, 5, "AUSTRAGUNG"),
            entry(40, 34, 37, "Erwärmung"),
            entry(40, 33, 37, "Erwärmung Stoker", level=1),
            entry(9, 1, 176, "Vorlauf", level=1),
        ],
        lambda e: e.value_type == 5,
    )
    by_key = {e.key: e for e in entries}
    assert list(by_key) == [(40, 22), (40, 19), (40, 33), (40, 23), (40, 34), (9, 1)]
    assert by_key[(40, 33)].name == "Erwärmung"  # first one found wins
    assert (by_key[(40, 33)].group, by_key[(40, 34)].group) == (
        "STOKERSCHNECKE",
        "AUSTRAGUNG",
    )
    assert by_key[(40, 22)].group == "HACKGUTSTEUERUNG"
    assert by_key[(40, 33)].previous == "Stoker Strom"
    assert by_key[(40, 33)].section == "HACKGUTSTEUERUNG"
    # context starts over with each level
    assert by_key[(9, 1)].section == by_key[(9, 1)].group == ""
    assert MonitorEntry.from_dict(by_key[(40, 34)].as_dict()) == by_key[(40, 34)]


@pytest.mark.parametrize(
    ("name", "unit"),
    [
        ("kg seit letzter  Küb", "kg"),
        ("Pelletsvorrat [kg]", "kg"),
        ("Netzfreq. [Hz]", "Hz"),
        ("Lam.Sig.[mV]", "mV"),
        ("Strom [ A ]", "A"),
        ("Leistung kW", "kW"),
        ("Druck bar", "bar"),
        ("Laufzeit [min]", "min"),
        ("Vorlauf [°C]", "°C"),
        ("Austrag. A", None),  # single letters only count in brackets
        ("Kessel", None),
        ("Bargeld", None),  # no unit inside words
        ("Wert [xyz]", None),
    ],
)
def test_unit_from_name(name: str, unit: str | None) -> None:
    """Units are recognized by the form of the name, not by specific names."""
    found = unit_from_name(name)
    assert (found.unit if found else None) == unit


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Netzfreq. [Hz]", "Netzfreq."),
        ("Lam.Sig.[mV]", "Lam.Sig."),
        ("Vorlauf [°C] MK1", "Vorlauf MK1"),
        ("kg seit letzter Ent", "kg seit letzter Ent"),  # words stay
        ("Wert [xyz]", "Wert [xyz]"),  # unknown brackets stay
        ("[Hz]", "[Hz]"),  # never an empty name
    ],
)
def test_strip_unit(name: str, expected: str) -> None:
    """Units in brackets are removed from names, other text is kept."""
    assert strip_unit(name) == expected


def test_sms_command_request() -> None:
    """Commands use service IH with the command in the first data byte."""
    # as documented in the Symcon thread for "Kessel Ein"
    assert sms_command_request(0x10) == bytes.fromhex("7B 49 48 02 10 10 00 7D")


def test_clean_display_text() -> None:
    """Display lines are joined, hyphenated words put together again."""
    text = "** FEHLER ** \nAustragung 0\nWartungsdeckel Fall-\nschacht offen!\n(16:44:12 23.10.26)"
    assert clean_display_text(text) == (
        "** FEHLER ** Austragung 0 Wartungsdeckel Fallschacht offen! (16:44:12 23.10.26)"
    )
    # a hyphen before an upper case word is kept, e.g. "Pellets-" "Austragung"
    assert clean_display_text("Pellets-\nAustragung") == "Pellets- Austragung"
    assert clean_display_text("one line") == "one line"


def test_parse_display() -> None:
    """Display frames hold 4 lines of 20 characters and 9 flags."""
    payload = (
        b"Hackgutsteuerung 0  "
        + b"        INFO        "
        + b"\xa0Kessel wurde per   "
        + b" SMS EIN geschaltet "
        + b"000000010"
    )
    display = parse_display(payload)
    assert display is not None
    assert display.lines == (
        "Hackgutsteuerung 0",
        "INFO",
        "Kessel wurde per",
        "SMS EIN geschaltet",
    )
    assert (
        display.text
        == "Hackgutsteuerung 0 | INFO | Kessel wurde per | SMS EIN geschaltet"
    )
    assert display.led_red and not display.boiler_key_light
    assert parse_display(b"too short") is None
    assert display_mirror_request(True) == bytes.fromhex("7B 49 49 01 31 31 7D")
    assert display_mirror_request(False) == bytes.fromhex("7B 49 49 01 30 30 7D")


def test_parse_display_tail() -> None:
    """The end of a display frame gives the flags and part of the text."""
    tail = parse_display_tail(b"SMS EIN geschaltet 000000010}")
    assert tail is not None
    assert not tail.complete
    assert tail.flags == "000000010"
    assert tail.led_red
    assert tail.text == "… SMS EIN geschaltet"
    assert parse_display_tail(b"{MD\x05...") is None
    assert parse_display_tail(b"no flags here") is None


def test_key_request_and_messages() -> None:
    """Key frames are sent like ETA's display simulator; messages are recognized."""
    assert key_request(KEY_YES) == bytes.fromhex("7B 49 54 01 31 01 7D")
    lines = ("Austragung 0", "** FEHLER **", "Wartungsdeckel Fall-", "schacht offen!")
    assert DisplayContent(lines, "000000000").shows_message
    assert DisplayContent(("x", "INFO", "y", "z"), "000000000").shows_message
    assert DisplayContent(("x", "[i]", "y", "z"), "000000000").shows_message
    main = ("20:29:59", "TEMPERATURANZEIGEN", "HACK.KES Bereit", "PUFFER Geladen")
    assert not DisplayContent(main, "000001000").shows_message
    # red LED: a fault is pending, also when only the flags arrived
    assert DisplayContent(("", "", "", "x"), "000000010", complete=False).shows_message
    assert not DisplayContent(
        ("", "", "", "INFO"), "000000000", complete=False
    ).shows_message


def test_readable() -> None:
    """Logged bytes keep text readable and escape everything else."""
    assert readable(b"{MD\x14S\x18\x00p}") == "{MD\\x14S\\x18\\x00p}"
    assert readable("HACK.KES\xb3Heizt".encode("latin-1")) == "HACK.KES³Heizt"
    # invisible or ambiguous characters are escaped
    assert readable(b"a\\b\xa0") == "a\\x5cb\\xa0"
