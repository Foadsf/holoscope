package io.github.foadsf.holoscope;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/**
 * A camera that accepts only the single-stream set has no preview, so the live view stays black. On a fresh install the
 * test phone's bridged camera 2 ranks first (its characteristics claim a tele sensor) and the released APK showed a
 * black screen; with camera 0 next in rank the live view works.
 */
public class SingleStreamLiveViewTest {
    @Test
    public void rankedCameraWithoutPreviewGivesWayToTheNextLens() {
        assertFalse(CameraController.useSingleStream(false, 0, 3));  // bridged camera ranked first, two lenses left
        assertFalse(CameraController.useSingleStream(false, 1, 3));
    }

    @Test
    public void lastLensKeepsTheSingleStream() {
        assertTrue(CameraController.useSingleStream(false, 2, 3));  // better frames without a preview than no camera
        assertTrue(CameraController.useSingleStream(false, 0, 1));
    }

    @Test
    public void cameraAskedForByIdKeepsTheSingleStream() {
        assertTrue(CameraController.useSingleStream(true, 0, 3));  // the probe's camera=2 runs stay possible
    }
}
