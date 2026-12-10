package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;

import org.junit.Test;

/** AN-4: how a photo's turn is found when it names no camera in its PNG metadata. */
public class PhotoOrientationTest {
    @Test
    public void exifOrientationMapsToClockwiseDegrees() {
        assertEquals(0, PhotoOrientation.exifTurn(1));   // ORIENTATION_NORMAL
        assertEquals(180, PhotoOrientation.exifTurn(3)); // ORIENTATION_ROTATE_180
        assertEquals(90, PhotoOrientation.exifTurn(6));  // ORIENTATION_ROTATE_90
        assertEquals(270, PhotoOrientation.exifTurn(8)); // ORIENTATION_ROTATE_270
        assertEquals(0, PhotoOrientation.exifTurn(0));   // ORIENTATION_UNDEFINED
        assertEquals(0, PhotoOrientation.exifTurn(2));   // a flip is not a rotation: no turn from EXIF
    }

    @Test
    public void reportCameraIdReadsTheRunReport() {
        assertEquals("2", PhotoOrientation.reportCameraId(
                "{\"schema\":\"holoscope.report/1\",\"camera\":{\"id\":\"2\",\"preview\":\"640x480\"}}"));
        assertNull(PhotoOrientation.reportCameraId("{\"schema\":\"holoscope.report/1\"}"));
        assertNull(PhotoOrientation.reportCameraId("{\"camera\":{}}"));
        assertNull(PhotoOrientation.reportCameraId("not json"));
        assertNull(PhotoOrientation.reportCameraId(""));
    }
}
