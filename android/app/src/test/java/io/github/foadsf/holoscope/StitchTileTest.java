package io.github.foadsf.holoscope;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertNull;

import org.junit.Test;

/** AN-3: a JPEG-only stitch tile whose JPEG cannot be decoded (or is under 2 px) must fail the tile, not NPE. */
public class StitchTileTest {
    @Test
    public void normalSizesAreHalvedToEven() {
        assertArrayEquals(new int[]{640, 478}, StitchSession.tileDims(640, 479));
        assertArrayEquals(new int[]{2, 2}, StitchSession.tileDims(3, 2));
    }

    @Test
    public void undecodableOrTinyBitmapsHaveNoTileSize() {
        assertNull(StitchSession.tileDims(0, 0));   // BitmapFactory.decodeByteArray returned null
        assertNull(StitchSession.tileDims(1, 480)); // was: w = 0 after the & ~1 mask, then getPixels threw
        assertNull(StitchSession.tileDims(640, 1));
    }
}
