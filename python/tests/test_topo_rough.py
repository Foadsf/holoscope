"""Roughness cues and the leave-one-out mapping on rendered turned surfaces (G-TOPO-TWIN-3, twin only).

The twin uses one tool nose radius for every specimen, so Ra ~ f^2 holds by construction and the period cue maps
perfectly: this tests the code (period estimation, the monotone law, leave-one-out, the tolerance band), not the real
plate. test_stress_mixed_tool_radius shows how the period cue alone fails when the radius differs between specimens.
"""
import numpy as np

from holoscope.topo import rough as R

NOMINAL = np.array([6.3, 3.2, 1.6, 0.8])


def feed_mm(ra_um, r_mm):
    return np.sqrt(32 * r_mm * 1e-3 * ra_um * 1e-6) * 1e3


def period_cues(r_mm, seed=0, angles=(0.0, 7.0, -12.0)):
    rng = np.random.default_rng(seed)
    cues = []
    for ra, r in zip(NOMINAL, np.broadcast_to(r_mm, NOMINAL.shape)):
        ps = [R.lay_period(R.render_turned(feed_mm(ra, r), r, rng, angle_deg=a, jitter_um=0.05 * ra)[0]).period_px
              for a in angles]
        cues.append(np.mean(ps) * 0.0312)
    return np.array(cues)


def test_lay_period_recovers_feed_and_direction():
    rng = np.random.default_rng(1)
    img, _ = R.render_turned(0.2024, 0.8, rng, angle_deg=20.0)
    lp = R.lay_period(img)
    assert abs(lp.period_px * 0.0312 - 0.2024) < 0.002
    assert abs(abs(lp.angle_deg) - 20.0) < 1.0
    assert lp.strength > 100


def test_ra_of_ideal_profile_follows_f2_over_32r():
    """The textbook law is a small-feed approximation: within 5 % for f/r <= 0.5 (it is 8 % off at f/r = 1)."""
    rng = np.random.default_rng(0)
    x = np.arange(0, 20, 0.0005)
    for f, r in ((0.2, 0.8), (0.2, 0.4)):
        ra = R.ra_of(R.turned_profile(x, f, r, rng))
        assert abs(ra / (f * f / (32 * r) * 1000) - 1) < 0.05


def test_g_topo_twin_3_ideal_plate():
    cues = period_cues(0.8)
    assert R.spearman(cues, NOMINAL) == 1.0
    loo = R.leave_one_out(cues, NOMINAL, sign=+1)
    assert all(e["pass"] for e in loo), loo
    assert all(1.5 < e["b"] < 2.5 for e in loo)  # Ra ~ f^2


def test_negative_control_shuffled_cues_fail():
    cues = period_cues(0.8)[[2, 0, 3, 1]]
    assert R.spearman(cues, NOMINAL) < 1.0
    assert not all(e["pass"] for e in R.leave_one_out(cues, NOMINAL, sign=+1))


def test_stress_mixed_tool_radius():
    """Specimens cut with different nose radii: the period alone no longer predicts Ra within the band."""
    cues = period_cues(np.array([0.4, 0.8, 0.4, 0.8]))
    loo = R.leave_one_out(cues, NOMINAL, sign=+1)
    assert not all(e["pass"] for e in loo)


def test_lobe_width_of_a_gaussian():
    t = np.linspace(-10, 10, 201)
    v = 5 + 100 * np.exp(-0.5 * ((t - 1.5) / 2.0) ** 2)
    peak, fwhm = R.lobe_width(t, v)
    assert abs(peak - 1.5) < 0.11 and abs(fwhm - 2.0 * 2.3548) < 0.1


def test_power_law_sign_constraint():
    law = R.PowerLaw.fit(np.array([1.0, 2.0, 4.0]), np.array([4.0, 2.0, 1.0]), sign=+1)
    assert law.b == 0.0  # data contradict the physical sign: no slope is taken from them
