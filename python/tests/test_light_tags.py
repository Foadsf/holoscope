"""Frame tags of a heart-rate LED interleave from the app's switch log."""
from holoscope.light_tags import LIT, TRANSITION, UNLIT, frame_tag, on_intervals, tags

MS = 1_000_000


def test_intervals_pair_on_with_next_off_and_ignore_first_event_rows():
    sw = [(100 * MS, 1), (130 * MS, 2), (600 * MS, 0), (1100 * MS, 1)]
    assert on_intervals(sw) == [(100 * MS, 600 * MS), (1100 * MS, 2 ** 62)]


def test_frame_tags_inside_outside_and_across_a_switch():
    iv = on_intervals([(100 * MS, 1), (600 * MS, 0)])
    assert frame_tag(200 * MS, 240 * MS, iv) == LIT
    assert frame_tag(0, 40 * MS, iv) == UNLIT              # before the first "on"
    assert frame_tag(700 * MS, 740 * MS, iv) == UNLIT
    assert frame_tag(80 * MS, 120 * MS, iv) == TRANSITION   # straddles the "on"
    assert frame_tag(590 * MS, 630 * MS, iv) == TRANSITION  # straddles the "off"
    assert frame_tag(560 * MS, 600 * MS, iv) == TRANSITION  # ends exactly at the "off": the LED may be going out


def test_tags_use_exposure_and_skew():
    sw = [(100 * MS, 1), (600 * MS, 0)]
    # exposure 5 ms, skew 26 ms: a frame starting at 560 ms ends at 591 ms (lit); one starting at 570 ms ends at 601 ms,
    # past the off (transition), though its first row alone would have been lit
    out = tags([(560 * MS, 5 * MS, 26 * MS), (570 * MS, 5 * MS, 26 * MS)], sw)
    assert out == [LIT, TRANSITION]
