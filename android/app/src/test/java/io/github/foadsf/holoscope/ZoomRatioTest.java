package io.github.foadsf.holoscope;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/**
 * Zoom by CONTROL_ZOOM_RATIO (API 30+, issue #113 part 2). The request then carries the ratio and a crop of the whole
 * active array, and the HAL reports its crop in the zoomed field's coordinates: the whole array stands for the
 * centred 1/ratio of the sensor. sensorCrop maps a reported crop back to the sensor, so the object-plane model
 * (PhotoSaver.planeFor) sees the same field as with a crop-region zoom.
 */
public class ZoomRatioTest {
    @Test
    public void ratioOneIsTheReportedCrop() {
        assertArrayEquals(new int[]{100, 50, 2000, 1500}, CameraController.sensorCrop(new int[]{100, 50, 2000, 1500},
                1f, 4032, 3024));
    }

    @Test
    public void wholeArrayAtRatioTwoIsTheCentredHalf() {
        assertArrayEquals(new int[]{1008, 756, 2016, 1512}, CameraController.sensorCrop(new int[]{0, 0, 4032, 3024},
                2f, 4032, 3024));
    }

    @Test
    public void aCropInsideTheZoomedFieldShrinksAboutTheCentre() {
        // a 4:3 crop of a 4032 x 2268 (16:9) array at ratio 2: its left edge at 504 lies 1512 left of centre, so 756
        assertArrayEquals(new int[]{1260, 567, 1512, 1134}, CameraController.sensorCrop(new int[]{504, 0, 3024, 2268},
                2f, 4032, 2268));
    }

    @Test
    public void ratioTwoMatchesTheCropRegionZoom() {
        // the crop-region path's centred crop at zoom 2 (CameraController.cropRegion) is the same field
        int[] byRatio = CameraController.sensorCrop(new int[]{0, 0, 4032, 3024}, 2f, 4032, 3024);
        int w = Math.round(4032 / 2f), h = Math.round(3024 / 2f);
        int x = Math.round((4032 - w) / 2f), y = Math.round((3024 - h) / 2f);
        assertArrayEquals(new int[]{x & ~1, y & ~1, w & ~1, h & ~1}, byRatio);
    }

    @Test
    public void ratioOnlyFromApi30WithARangeAndNoPan() {
        assertTrue(CameraController.zoomByRatio(30, 10f, 0f, 0f));
        assertTrue(CameraController.zoomByRatio(33, 4f, 0f, 0f));
        assertFalse(CameraController.zoomByRatio(29, 10f, 0f, 0f));
        assertFalse(CameraController.zoomByRatio(33, null, 0f, 0f));
        assertFalse(CameraController.zoomByRatio(33, 1f, 0f, 0f));  // a range of [1, 1] zooms nothing
        assertFalse(CameraController.zoomByRatio(33, 10f, 0.5f, 0f));  // a pan needs the crop region (Stitch)
        assertFalse(CameraController.zoomByRatio(33, 10f, 0f, -1f));
    }
}
