package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;

import org.junit.Test;

/**
 * Issue #104: the gallery opened a *_height.png in the Surface viewer by cutting "photo_" and "_height.png" off the name
 * after checking only the suffix; sr_height.png made substring(6, 2) throw.
 */
public class GalleryHeightRunTest {
    @Test
    public void aSurfaceHeightMapNamesItsRun() {
        assertEquals("20261206-191725", GalleryActivity.heightRun("photo_20261206-191725_height.png"));
        assertEquals("a", GalleryActivity.heightRun("photo_a_height.png"));
    }

    @Test
    public void otherNamesAreNotHeightMapsAndDoNotThrow() {
        assertNull(GalleryActivity.heightRun("sr_height.png"));
        assertNull(GalleryActivity.heightRun("_height.png"));
        assertNull(GalleryActivity.heightRun("photo__height.png"));
        assertNull(GalleryActivity.heightRun("photo_height.png"));
        assertNull(GalleryActivity.heightRun("sr_20261206-191725_height.png"));
        assertNull(GalleryActivity.heightRun("photo_20261206-191725.png"));
    }
}
