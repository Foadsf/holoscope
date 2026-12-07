package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertEquals;

import io.github.foadsf.holoscope.ui.BackOrder.Target;

import org.junit.Test;

/**
 * Issue #124: Back with the settings sheet (or the scale card, the calibration panel, a stitch session) open left the
 * app. It closes what is open, the layer on top first, and leaves only when nothing is.
 */
public class BackOrderTest {
    @Test
    public void nothingOpenLeaves() {
        assertEquals(Target.LEAVE, BackOrder.first(false, false, false, false));
    }

    @Test
    public void eachOpenLayerAloneIsClosed() {
        assertEquals(Target.SCALE_CARD, BackOrder.first(true, false, false, false));
        assertEquals(Target.CALIBRATION_PANEL, BackOrder.first(false, true, false, false));
        assertEquals(Target.SHEET, BackOrder.first(false, false, true, false));
        assertEquals(Target.STITCH, BackOrder.first(false, false, false, true));
    }

    @Test
    public void theLayerOnTopGoesFirst() {
        // the card floats over everything; the panel replaces the dock the sheet sits on; a session runs under them all
        assertEquals(Target.SCALE_CARD, BackOrder.first(true, true, true, true));
        assertEquals(Target.CALIBRATION_PANEL, BackOrder.first(false, true, true, true));
        assertEquals(Target.SHEET, BackOrder.first(false, false, true, true));
    }
}
