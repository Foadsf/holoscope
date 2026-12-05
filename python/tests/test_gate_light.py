"""G-LIGHT judges on synthetic lit/unlit frames."""
from __future__ import annotations

import numpy as np

from holoscope.gates import light


def frames(rng, amp, n=16, shape=(60, 80), spot=(40, 30)):
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]]
    blob = amp * np.exp(-((xx - spot[0]) ** 2 + (yy - spot[1]) ** 2) / 50.0)
    scene = 100 + 20 * np.sin(xx / 7.0)
    lit = [scene + blob + rng.normal(0, 3, shape) for _ in range(n)]
    before = [scene + rng.normal(0, 3, shape) for _ in range(n)]
    after = [scene + rng.normal(0, 3, shape) for _ in range(n)]
    return light.pair_differences(lit, before, after)


def test_detectability_finds_a_weak_source_and_not_noise():
    rng = np.random.default_rng(1)
    assert light.detectability(frames(rng, 8.0))["snr"] > 10
    noise = light.detectability(frames(rng, 0.0))
    assert not noise["usable"]          # the region chosen on one half does not carry noise into the other


def test_emitter_verdicts():
    rng = np.random.default_rng(2)
    a = [(40 + rng.normal(0, 0.2), 30 + rng.normal(0, 0.2)) for _ in range(5)]
    b = [(46 + rng.normal(0, 0.2), 30 + rng.normal(0, 0.2)) for _ in range(5)]
    da, db = frames(rng, 50, spot=(40, 30)).mean(0), frames(rng, 50, spot=(46, 30)).mean(0)
    assert light.emitter_verdict(a, b, da, db, 50, 50)["verdict"] == "two"
    db1 = frames(rng, 50, spot=(40, 30)).mean(0)
    a2 = [(40 + rng.normal(0, 0.2), 30 + rng.normal(0, 0.2)) for _ in range(5)]
    assert light.emitter_verdict(a, a2, da, db1, 50, 50)["verdict"] == "one"
    assert light.emitter_verdict(a, b, da, db, 50, 5)["verdict"] == "undecided"


def test_highlight_centroid():
    d = np.zeros((20, 20))
    d[5, 12] = 10
    assert light.highlight_centroid(d) == (12.0, 5.0)


def test_position_and_tagging():
    rng = np.random.default_rng(3)
    good = [(10 + rng.normal(0, 0.1), 2 + rng.normal(0, 0.1), -1 + rng.normal(0, 0.3)) for _ in range(5)]
    assert light.position_repeatability(good)["pass"]
    bad = [(p[0], p[1], p[2] + 3 * i) for i, p in enumerate(good)]
    assert not light.position_repeatability(bad)["pass"]
    tags = [i % 2 == 0 for i in range(100)]
    assert light.tagging_agreement(tags, tags)["pass"] is False   # every frame follows a switch: none judged
    tags = [(i // 4) % 2 == 0 for i in range(120)]
    meas = list(tags)
    assert light.tagging_agreement(tags, meas)["pass"]
    meas[5] = not meas[5]
    meas[9] = not meas[9]
    assert not light.tagging_agreement(tags, meas)["pass"]
