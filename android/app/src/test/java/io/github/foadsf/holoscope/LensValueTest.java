package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

/**
 * Per-frame optics (issue #113 part 3). The lens's focal length and f-number come from the newest capture result
 * (LENS_FOCAL_LENGTH, LENS_APERTURE) when it has them, since a zoom lens or a variable aperture changes them from frame
 * to frame. Otherwise they come from the characteristics' first listed value, and failing that from a default.
 */
public class LensValueTest {
    @Test
    public void theFramesValueWinsOverTheFirstListed() {
        assertEquals(2.4, CameraController.lensValue(2.4f, new float[]{1.5f, 2.4f}, 1.7), 1e-6);  // variable aperture
        assertEquals(6.0, CameraController.lensValue(6.0f, new float[]{4.3f, 6.0f}, 4.3), 1e-6);  // second lens
    }

    @Test
    public void withoutAFrameValueTheFirstListed() {
        assertEquals(1.5, CameraController.lensValue(null, new float[]{1.5f, 2.4f}, 1.7), 1e-6);
        assertEquals(4.3, CameraController.lensValue(0f, new float[]{4.3f}, 9.9), 1e-6);
        assertEquals(4.3, CameraController.lensValue(Float.NaN, new float[]{4.3f}, 9.9), 1e-6);
    }

    @Test
    public void withNeitherTheDefault() {
        assertEquals(1.7, CameraController.lensValue(null, null, 1.7), 1e-6);
        assertEquals(1.7, CameraController.lensValue(null, new float[0], 1.7), 1e-6);
        assertEquals(Double.NaN, CameraController.lensValue(null, new float[]{0f}, Double.NaN), 0);
    }
}
