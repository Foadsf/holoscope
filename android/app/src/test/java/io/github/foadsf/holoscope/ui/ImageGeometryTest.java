package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;

import org.junit.Test;

/** Screen ↔ preview-buffer mapping, the inverse of PreviewRenderer.bufferUv (with the texture's y flip). */
public class ImageGeometryTest {
    @Test
    public void letterboxPortrait() {
        // 1440x1080 buffer turned 90° in a 1440x2960 view: the upright image is 1080 wide, scaled to 1440 x 1920.
        ImageGeometry g = new ImageGeometry(1440, 2960, 1440, 1080, 90);
        assertEquals(1440f, g.width, 1e-3);
        assertEquals(1920f, g.height, 1e-3);
        assertEquals(520f, g.top, 1e-3);
        assertEquals(0f, g.left, 1e-3);
        assertEquals(1440f / 1080f, g.scale(), 1e-5);
    }

    @Test
    public void roundTripEveryRotation() {
        for (int rot : new int[]{0, 90, 180, 270}) {
            ImageGeometry g = new ImageGeometry(1000, 2000, 640, 480, rot);
            for (float[] p : new float[][]{{0.1f, 0.2f}, {0.5f, 0.5f}, {0.9f, 0.3f}}) {
                float[] v = g.toView(p[0], p[1]);
                assertArrayEquals("rot " + rot, p, g.toBuffer(v[0], v[1]), 1e-4f);
            }
        }
    }

    @Test
    public void sensorOrientation90PutsBufferTopOnTheRight() {
        // Back camera, sensor orientation 90, portrait display: the buffer's top row (by = 0) shows at the right edge.
        float[] b = ImageGeometry.displayToBuffer(1f, 0.5f, 90);
        assertArrayEquals(new float[]{0.5f, 0f}, b, 1e-6f);
        // and the buffer's left column (bx = 0) at the top of the screen
        assertArrayEquals(new float[]{0f, 0.5f}, ImageGeometry.displayToBuffer(0.5f, 0f, 90), 1e-6f);
    }
}
