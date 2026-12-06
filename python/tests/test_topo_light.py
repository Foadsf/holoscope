"""Fast checks of the light-shape pieces that need no render: method B's sign from depth and the depth error models."""
import numpy as np

from holoscope.topo import light as L
from holoscope.topo import light_synth as S


def _one_start(x: int, y: int, direction, shape=(120, 160)) -> dict:
    start = np.zeros(shape, bool)
    start[y, x] = True
    nan = np.full(shape, np.nan)
    return {"src": L.Shadows(nan, np.asarray(direction, float), start, nan.copy(), 1.0)}


def _cells(height_px: np.ndarray, c: int = 8):
    gh, gw = height_px.shape[0] // c, height_px.shape[1] // c
    hc = height_px[:gh * c, :gw * c].reshape(gh, c, gw, c).mean(axis=(1, 3))
    return hc, np.arange(gw) * c + c // 2, np.arange(gh) * c + c // 2


def test_sign_from_depth_follows_the_higher_side_not_the_shadow_side():
    rng = np.random.default_rng(1)
    h = np.zeros((120, 160))
    h[:, :80] = 1e-4  # higher on the left (x < 80)
    h += rng.normal(0, 2e-6, h.shape)
    hc, cx, cy = _cells(h)
    ok = np.ones(hc.shape, bool)
    # source on the left (shadows point +x): the higher side is toward the source
    sh = _one_start(82, 60, (1.0, 0.0))
    r = L.sign_from_depth(sh, hc, cx, cy, ok)
    assert r["decided"] == 1 and sh["src"].toward[60, 82]
    # source on the right (shadows point -x), the case where method A would claim the right side is higher
    sh = _one_start(78, 60, (-1.0, 0.0))
    r = L.sign_from_depth(sh, hc, cx, cy, ok)
    assert r["decided"] == 1 and not sh["src"].toward[60, 78] and r["flipped_from_method_a"] == 1


def test_sign_from_depth_keeps_method_a_when_undecided():
    h = np.random.default_rng(2).normal(0, 1e-5, (120, 160))  # no step, only noise
    hc, cx, cy = _cells(h)
    sh = _one_start(80, 60, (1.0, 0.0))
    r = L.sign_from_depth(sh, hc, cx, cy, np.ones(hc.shape, bool))
    assert r["decided"] == 0 and sh["src"].toward[60, 80]
    sh = _one_start(80, 60, (1.0, 0.0))
    r = L.sign_from_depth(sh, hc, cx, cy, np.zeros(hc.shape, bool))  # no valid cells at all
    assert r["decided"] == 0 and sh["src"].toward[60, 80]


def test_depth_models_have_the_declared_statistics():
    z = np.zeros((480, 640))
    rng = np.random.default_rng(3)
    dff = S.depth_observation(z, rng, "dff", 0.1)
    assert dff["height"].shape == (120, 160)
    assert abs(dff["valid"].mean() - 0.06) < 0.01
    e = dff["height"] / 0.1 ** 2  # back to diopters
    assert abs(np.mean(np.abs(e) > 0.5) - 0.11 * 0.75) < 0.02  # jumps beyond 0.5 D: 11 % x 3/4 of +-2 D
    mv = S.depth_observation(z, rng, "mv", 0.1)
    assert mv["height"].shape == (30, 40)
    assert abs(np.std(mv["height"]) - 6.8e-6) < 1e-6


def test_paper_floor_noise_from_the_unshadowed_half():
    """Issue #102: a shadow lowers q, so r = q / P - 1 is negative there; the noise was taken from the lower half, which
    holds the shadows, so shallow shadows (here 6 sigma, a quarter of the field) passed the trim and pulled the floor
    down. Taken from the upper half, the floor stays on the paper."""
    rng = np.random.default_rng(0)
    s = 0.01
    q = 1.0 + rng.normal(0, s, (192, 192))
    mask = np.zeros(q.shape, bool)
    for x0 in range(0, 192, 8):
        mask[:, x0:x0 + 2] = True
    q[mask] -= 6 * s
    P = L.paper_floor(q)
    assert abs(P[~mask].mean() - 1.0) < 0.3 * s
    assert abs(P[mask].mean() - 1.0) < 0.3 * s
