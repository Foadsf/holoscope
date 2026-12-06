package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertArrayEquals;

import org.junit.Test;

/**
 * Edge to edge (issue #122). From targetSdk 35, Android 15 draws every window under the system bars and the display
 * cutout. Each activity's root is padded by the safe area: per side, the larger of the visible system bars' inset and
 * the cutout's safe inset (API 28-29 report them separately; API 30+ in one call).
 */
public class SafeInsetsTest {
    @Test
    public void perSideTheLargerOfBarsAndCutout() {
        // a 3-button nav bar at the bottom, a punch-hole cutout at the top, status bar hidden (full-screen theme)
        assertArrayEquals(new int[]{0, 96, 0, 144}, SafeInsets.combine(new int[]{0, 0, 0, 144}, new int[]{0, 96, 0, 0}));
        // a landscape nav bar on the right and a cutout on the left
        assertArrayEquals(new int[]{80, 0, 126, 0}, SafeInsets.combine(new int[]{0, 0, 126, 0}, new int[]{80, 0, 0, 0}));
        // a status bar taller than the cutout under it
        assertArrayEquals(new int[]{0, 120, 0, 0}, SafeInsets.combine(new int[]{0, 120, 0, 0}, new int[]{0, 90, 0, 0}));
    }

    @Test
    public void noCutoutIsTheBarsAlone() {
        assertArrayEquals(new int[]{0, 0, 0, 144}, SafeInsets.combine(new int[]{0, 0, 0, 144}, null));
    }
}
