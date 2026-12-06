package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;

import org.junit.Test;

import java.util.HashMap;
import java.util.Map;

/** Photo mode's format choice and the raw_burst settings it sends. */
public class PhotoFormatTest {
    private static Map<String, String> map(String[] kv) {
        Map<String, String> m = new HashMap<>();
        for (int i = 0; i + 1 < kv.length; i += 2) m.put(kv[i], kv[i + 1]);
        assertEquals("pairs", 0, kv.length % 2);
        return m;
    }

    @Test
    public void unknownFormatsAreAPhoto() {
        assertEquals(PhotoFormat.PHOTO, PhotoFormat.clamp(-1));
        assertEquals(PhotoFormat.PHOTO, PhotoFormat.clamp(3));
        assertEquals(PhotoFormat.RAW, PhotoFormat.clamp(PhotoFormat.RAW));
        assertEquals(PhotoFormat.HDR, PhotoFormat.clamp(PhotoFormat.HDR));
    }

    @Test
    public void rawAndHdrNeedARawCamera() {
        assertEquals(PhotoFormat.PHOTO, PhotoFormat.effective(PhotoFormat.RAW, false));
        assertEquals(PhotoFormat.PHOTO, PhotoFormat.effective(PhotoFormat.HDR, false));
        assertEquals(PhotoFormat.HDR, PhotoFormat.effective(PhotoFormat.HDR, true));
        assertEquals(PhotoFormat.PHOTO, PhotoFormat.effective(PhotoFormat.PHOTO, true));
    }

    @Test
    public void rawIsOneMergedBurstWithAPreview() {
        Map<String, String> m = map(PhotoFormat.extras(PhotoFormat.RAW));
        assertEquals("8", m.get("frames"));
        assertNull("no bracket", m.get("ev"));
        assertEquals("true", m.get("merge"));
        assertEquals("true", m.get("preview"));
        assertEquals("true", m.get("photo"));  // the merge is the photo itself (PSF-SHARP)
        assertEquals("false", m.get("dng"));
    }

    @Test
    public void hdrIsOneBracketBelowTheHeldExposure() {
        Map<String, String> m = map(PhotoFormat.extras(PhotoFormat.HDR));
        assertEquals("-4,-2,0", m.get("ev"));
        assertEquals("1", m.get("copies"));
        assertNull("frames come from the bracket", m.get("frames"));
        assertEquals("true", m.get("preview"));
        assertNull(PhotoFormat.extras(PhotoFormat.PHOTO));
        assertNull(m.get("photo"));  // HDR keeps its preview
        assertEquals(PhotoFormat.RAW, PhotoFormat.DEFAULT);
        assertEquals(PhotoFormat.PHOTO, PhotoFormat.effective(PhotoFormat.DEFAULT, false));  // no RAW: Photo
    }
}
