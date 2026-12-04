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
}
