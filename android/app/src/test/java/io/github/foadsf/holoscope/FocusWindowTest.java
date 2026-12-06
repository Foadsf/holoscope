package io.github.foadsf.holoscope;

import static org.junit.Assert.assertArrayEquals;

import org.junit.Test;

/**
 * The focus window (issue #113 part 1, G-SCALE-2 prerequisite 1): a square box centred at (bx, by), side `size`,
 * normalised to the analysis buffer. The focus score covers that box. The size is clamped to [0.05, 1] and the
 * centre so the box stays inside the frame. python/tests/test_twin_focus_window.py checks the twin against the same
 * table.
 */
public class FocusWindowTest {
    @Test
    public void clampKeepsTheBoxInsideTheFrame() {
        assertArrayEquals(new float[]{0.5f, 0.5f, 0.25f}, CameraController.clampRegion(0.5f, 0.5f, 0.25f), 1e-6f);
        assertArrayEquals(new float[]{0.1f, 0.9f, 0.2f}, CameraController.clampRegion(0.05f, 0.95f, 0.2f), 1e-6f);
        assertArrayEquals(new float[]{0.3f, 0.6f, 0.05f}, CameraController.clampRegion(0.3f, 0.6f, 0.01f), 1e-6f);
        assertArrayEquals(new float[]{0.5f, 0.5f, 1f}, CameraController.clampRegion(0f, 1f, 3f), 1e-6f);
    }

    @Test
    public void boxInPixels() {
        assertArrayEquals(new int[]{240, 180, 400, 300}, CameraController.focusBox(0.5f, 0.5f, 0.25f, 640, 480));
        assertArrayEquals(new int[]{0, 384, 128, 480}, CameraController.focusBox(0.1f, 0.9f, 0.2f, 640, 480));
        assertArrayEquals(new int[]{176, 276, 208, 300}, CameraController.focusBox(0.3f, 0.6f, 0.05f, 640, 480));
        assertArrayEquals(new int[]{0, 0, 640, 480}, CameraController.focusBox(0.5f, 0.5f, 1f, 640, 480));
    }

    @Test
    public void defaultIsTheCentreBox() {
        assertArrayEquals(new float[]{0.5f, 0.5f, 0.25f}, CameraController.DEFAULT_FOCUS_REGION, 0f);
    }
}
