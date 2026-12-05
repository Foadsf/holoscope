package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;

import org.junit.Test;

import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.zip.Deflater;

/** G-UX-12: where turned blocks go, and which way a saved photo turns. */
public class PortraitTurnTest {
    private static final int L = 0, T = 0, R = 100, B = 200;

    @Test
    public void viewerPointsMapTheViewersFrame() {
        // a 100 x 200 rectangle at (10, 20); a point 30 to the viewer's right and 5 down from the viewer's top-left
        float l = 10, t = 20, r = 110, b = 220;
        assertArrayEquals(new float[]{40, 25}, MicroscopeScreen.viewerPoint(0, l, t, r, b, 30, 5), 0f);
        assertArrayEquals(new float[]{105, 50}, MicroscopeScreen.viewerPoint(90, l, t, r, b, 30, 5), 0f);
        assertArrayEquals(new float[]{80, 215}, MicroscopeScreen.viewerPoint(180, l, t, r, b, 30, 5), 0f);
        assertArrayEquals(new float[]{15, 190}, MicroscopeScreen.viewerPoint(270, l, t, r, b, 30, 5), 0f);
        // the viewer's bottom-left corner (where the scale bar sits): screen top-left at 90, bottom-right at 270
        assertArrayEquals(new float[]{10, 20}, MicroscopeScreen.viewerPoint(90, l, t, r, b, 0, 100), 0f);
        assertArrayEquals(new float[]{110, 220}, MicroscopeScreen.viewerPoint(270, l, t, r, b, 0, 100), 0f);
        assertArrayEquals(new float[]{200, 100}, MicroscopeScreen.viewerSize(90, 100, 200), 0f);
    }

    @Test
    public void viewerCornersFollowTheTurn() {
        // turn 0: viewer top-left is the screen's top-left
        assertArrayEquals(new int[]{L, T}, MicroscopeScreen.viewerCorner(0, false, L, T, R, B));
        assertArrayEquals(new int[]{R, T}, MicroscopeScreen.viewerCorner(0, true, L, T, R, B));
        // turn 90 (phone's right edge up): the viewer's top is the screen's right edge
        assertArrayEquals(new int[]{R, T}, MicroscopeScreen.viewerCorner(90, false, L, T, R, B));
        assertArrayEquals(new int[]{R, B}, MicroscopeScreen.viewerCorner(90, true, L, T, R, B));
        assertArrayEquals(new int[]{R, B}, MicroscopeScreen.viewerCorner(180, false, L, T, R, B));
        assertArrayEquals(new int[]{L, B}, MicroscopeScreen.viewerCorner(180, true, L, T, R, B));
        // turn 270: the viewer's top is the screen's left edge
        assertArrayEquals(new int[]{L, B}, MicroscopeScreen.viewerCorner(270, false, L, T, R, B));
        assertArrayEquals(new int[]{L, T}, MicroscopeScreen.viewerCorner(270, true, L, T, R, B));
    }

    @Test
    public void photoTurnIsThePreviewTurnAtTheNaturalOrientation() {
        assertEquals(90, PhotoOrientation.turnFor(90, false));
        assertEquals(270, PhotoOrientation.turnFor(270, false));
        assertEquals(90, PhotoOrientation.turnFor(270, true));
        assertEquals(0, PhotoOrientation.turnFor(0, false));
    }

    private static byte[] cat(byte[]... parts) {
        ByteArrayOutputStream o = new ByteArrayOutputStream();
        for (byte[] p : parts) o.write(p, 0, p.length);
        return o.toByteArray();
    }

    @Test
    public void readsTheHoloscopeTextChunk() {
        byte[] kw = "holoscope".getBytes(StandardCharsets.ISO_8859_1);
        byte[] json = "{\"camera\":\"2\"}".getBytes(StandardCharsets.UTF_8);
        byte[] itxt = cat(kw, new byte[]{0, 0, 0}, new byte[]{0}, new byte[]{0}, json);
        assertEquals("{\"camera\":\"2\"}", PhotoOrientation.parseText("iTXt", itxt, "holoscope"));
        assertEquals("{\"camera\":\"2\"}", PhotoOrientation.parseText("tEXt", cat(kw, new byte[]{0}, json), "holoscope"));
        assertNull(PhotoOrientation.parseText("iTXt", itxt, "Software"));
        Deflater d = new Deflater();
        d.setInput(json);
        d.finish();
        byte[] buf = new byte[256];
        int n = d.deflate(buf);
        byte[] z = new byte[n];
        System.arraycopy(buf, 0, z, 0, n);
        byte[] zitxt = cat(kw, new byte[]{0, 1, 0}, new byte[]{0}, new byte[]{0}, z);
        assertEquals("{\"camera\":\"2\"}", PhotoOrientation.parseText("iTXt", zitxt, "holoscope"));
    }
}
