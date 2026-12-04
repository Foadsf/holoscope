package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

/** Preview rotation for each display rotation (portrait and landscape UI, G-UX-4). */
public class RotationTest {
    @Test
    public void backCamera() {
        assertEquals(90, MainActivity.bufferRotation(90, false, 0));
        assertEquals(0, MainActivity.bufferRotation(90, false, 90));
        assertEquals(270, MainActivity.bufferRotation(90, false, 180));
        assertEquals(180, MainActivity.bufferRotation(90, false, 270));
    }

    @Test
    public void frontCameraKeepsThePortraitRule() {
        // Display at 0°: the earlier portrait-only code used (360 - orientation) % 360.
        assertEquals(90, MainActivity.bufferRotation(270, true, 0));
        assertEquals(0, MainActivity.bufferRotation(270, true, 90));
    }

    /**
     * The SurfaceTexture matrix already holds the sensor turn, so the quad only undoes the display rotation; at the
     * natural orientation it turns nothing (the old code turned 90° more, which put the picture 90° off on the glass).
     */
    @Test
    public void quadTurnLeavesSensorTurnToTheTextureMatrix() {
        int[] disp = {0, 90, 180, 270}, back = {0, 270, 180, 90};
        for (int i = 0; i < 4; i++) {
            assertEquals(back[i], MainActivity.textureTurn(90, false, disp[i]));
            assertEquals(back[i], MainActivity.textureTurn(270, false, disp[i]));
            assertEquals(back[i], MainActivity.textureTurn(270, true, disp[i]));
        }
    }
}
