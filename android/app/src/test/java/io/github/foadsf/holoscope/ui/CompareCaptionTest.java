package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

/** Issue #128: the super-res comparison switch changes the caption's label and keeps the rest of the caption. */
public class CompareCaptionTest {
    private static final String SR = "Super-res 2×", SINGLE = "Single frame 2×";
    private static final String REST = "sr_20261205-114814.png  ·  2026-12-05 11:48:14\nPreview of photo_x.dng";

    @Test
    public void theSwitchKeepsTheTimestampAndTheNote() {
        String shown = SR + "  ·  " + REST;
        String single = GalleryActivity.swapLabel(shown, SR, SINGLE);
        assertEquals(SINGLE + "  ·  " + REST, single);
        assertEquals(shown, GalleryActivity.swapLabel(single, SINGLE, SR));
    }

    @Test
    public void aCaptionWithoutTheLabelGetsIt() {
        assertEquals(SINGLE + "  ·  " + REST, GalleryActivity.swapLabel(REST, SR, SINGLE));
    }
}