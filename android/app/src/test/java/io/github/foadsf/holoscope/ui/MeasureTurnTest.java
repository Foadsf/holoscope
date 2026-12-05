package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertArrayEquals;

import org.junit.Test;

/** The Measure readout sits at the middle of the viewer's top edge at every turn, its margin below that edge. */
public class MeasureTurnTest {
    private static final float OW = 1440, OH = 2294, W = 900, H = 200, M = 224;

    @Test
    public void portraitIsTheTopCentre() {
        assertArrayEquals(new float[]{720, 324}, MeasureOverlay.readoutCentre(0, OW, OH, W, H, M), 1e-3f);
    }

    @Test
    public void turnedReadoutHugsTheViewersTopEdge() {
        // pin 90: the viewer's top is the screen's right edge; pin 270, its left; pin 180, its bottom
        assertArrayEquals(new float[]{1116, 1147}, MeasureOverlay.readoutCentre(90, OW, OH, W, H, M), 1e-3f);
        assertArrayEquals(new float[]{324, 1147}, MeasureOverlay.readoutCentre(270, OW, OH, W, H, M), 1e-3f);
        assertArrayEquals(new float[]{720, 1970}, MeasureOverlay.readoutCentre(180, OW, OH, W, H, M), 1e-3f);
    }
}
