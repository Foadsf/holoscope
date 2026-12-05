package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

import java.util.Arrays;
import java.util.Collections;

/** The gallery's user/automated split (CaptureSource). */
public class CaptureSourceTest {
    @Test
    public void theFieldDecidesWhereItIsPresent() {
        // a shutter-pattern name with an automated report is automated, an intent's name with a user field is user
        assertFalse(CaptureSource.isUser("photo_20261205-121937.png", null, "automated"));
        assertTrue(CaptureSource.isUser("photo_grav_start.png", null, "user"));
        // the image's own metadata comes before the report
        assertTrue(CaptureSource.isUser("photo_x.png", "user", "automated"));
        assertFalse(CaptureSource.isUser("photo_20261205-121937.png", "automated", "user"));
    }

    @Test
    public void withoutAFieldOnlyTheShuttersNamesAreUser() {
        assertTrue(CaptureSource.isUser("photo_20261205-121937.png", null, null));
        assertTrue(CaptureSource.isUser("photo_20261205-121937.jpg", null, null));
        assertTrue(CaptureSource.isUser("photo_20261205-130333_hdr.png", null, null));
        assertTrue(CaptureSource.isUser("photo_20261205-130333_height.png", null, null));
        assertTrue(CaptureSource.isUser("stitch_20261205-124603.png", null, null));
        assertFalse(CaptureSource.isUser("photo_grav_start.png", null, null));
        assertFalse(CaptureSource.isUser("photo_flick.png", null, null));
        assertFalse(CaptureSource.isUser("photo_20261205-1219.png", null, null));
        assertFalse(CaptureSource.isUser("photo_20261205-121937_g0.dng", null, null));
        assertFalse(CaptureSource.isUser("merged_20261205-121937_g0.png", null, null));
    }

    @Test
    public void previewsAndDerivedImagesFindTheirParentRun() {
        assertEquals(Arrays.asList("20261205-130333_hdr", "20261205-130333"),
                CaptureSource.runCandidates("photo_20261205-130333_hdr.png"));
        assertEquals(Arrays.asList("grav_start", "grav"), CaptureSource.runCandidates("photo_grav_start.png"));
        assertEquals(Collections.singletonList("20261205-124603"),
                CaptureSource.runCandidates("stitch_20261205-124603.png"));
        assertTrue(CaptureSource.runCandidates("report_x.json").isEmpty());
    }
}
