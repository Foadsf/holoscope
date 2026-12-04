"""LED gloss from lit/unlit frames on a rendered scene (twin): diffuse print plus a mirror-like metal strip.

The scene: printed albedo under an ambient light field with a gradient, plus an LED whose irradiance falls off from a
point near the centre. The metal strip reflects the ambient field (a mirror sees the room) but almost none of the LED
(tilted, so the LED's reflection misses the lens), and one spot catches the LED (a saturated highlight).
"""
import numpy as np

from holoscope.topo import led


def scene(seed=0, h=480, w=640):
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w]
    albedo = np.clip(0.55 + 0.25 * rng.standard_normal((h // 8, w // 8)).repeat(8, 0).repeat(8, 1), 0.1, 0.95)
    ambient = 60 + 40 * xx / w
    led_irr = 120 * np.exp(-(((xx - 0.45 * w) / (0.6 * w)) ** 2 + ((yy - 0.55 * h) / (0.6 * h)) ** 2))
    metal = (xx > 0.15 * w) & (xx < 0.35 * w) & (yy > 0.2 * h) & (yy < 0.8 * h)
    unlit = albedo * ambient
    lit = albedo * (ambient + led_irr)
    unlit[metal] = 0.9 * ambient[metal] * (0.6 + 0.4 * np.sin(yy[metal] / 9.0) ** 2)  # mirrored room
    lit[metal] = unlit[metal] + 2.0  # almost no LED light reaches the lens
    spot = (xx - 0.25 * w) ** 2 + (yy - 0.3 * h) ** 2 < 15 ** 2
    lit[spot] = 255
    noise = lambda a: np.clip(np.rint(a + rng.standard_normal(a.shape)), 0, 255).astype(np.uint8)  # noqa: E731
    diffuse = ~metal
    return noise(lit), noise(unlit), metal, diffuse


def test_gloss_separates_metal_from_print():
    lit, unlit, metal, diffuse = scene()
    g = led.gloss_map(lit, unlit, cell=32)
    s = led.score_mask(g, metal, diffuse)
    assert s["cells_metal"] > 10 and s["cells_diffuse"] > 100
    assert s["pass"], s


def test_negative_control_swapped_labels_fail():
    lit, unlit, metal, diffuse = scene(seed=1)
    g = led.gloss_map(lit, unlit, cell=32)
    assert not led.score_mask(g, diffuse, metal)["pass"]


def test_negative_control_all_diffuse_map_fails():
    """A map that calls every cell diffuse scores high overall accuracy (diffuse cells dominate) but must fail."""
    lit, unlit, metal, diffuse = scene(seed=3)
    g = led.gloss_map(lit, unlit, cell=32)
    g.glossy[:] = False
    s = led.score_mask(g, metal, diffuse)
    assert s["accuracy"] > 0.8 and s["metal_correct"] == 0.0
    assert not s["pass"]


def test_albedo_does_not_make_gloss():
    """A purely diffuse scene with strong albedo contrast has (almost) no glossy cells."""
    lit, unlit, metal, _ = scene(seed=2)
    rng = np.random.default_rng(5)
    alb = np.clip(0.5 + 0.3 * rng.standard_normal(lit.shape), 0.1, 1.0)
    h, w = lit.shape
    xx = np.mgrid[0:h, 0:w][1]
    unlit2 = np.clip(np.rint(alb * (60 + 40 * xx / w)), 0, 255).astype(np.uint8)
    lit2 = np.clip(np.rint(alb * (60 + 40 * xx / w + 80)), 0, 255).astype(np.uint8)
    g = led.gloss_map(lit2, unlit2, cell=32)
    assert g.glossy.mean() < 0.02
