package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.List;

/**
 * The gallery shows the user's own captures by default: a report's "source" decides, and without one only the UI
 * shutter's photo_yyyymmdd-hhmmss names count as the user's.
 */
public class GalleryFilterTest {
    @Rule
    public TemporaryFolder tmp = new TemporaryFolder();

    @Test
    public void reportSourceDecides() {
        assertTrue(GalleryActivity.isUser("photo_gs0fixphoto.png", "user"));
        assertFalse(GalleryActivity.isUser("photo_20261205-114814.png", "automated"));
    }

    @Test
    public void withoutASourceOnlyShutterNamesAreTheUsers() {
        assertTrue(GalleryActivity.isUser("photo_20261205-114814.png", null));
        assertTrue(GalleryActivity.isUser("photo_20261205-114814.jpg", null));
        assertFalse(GalleryActivity.isUser("photo_gs4cal.png", null));
        assertFalse(GalleryActivity.isUser("photo_20261205-120942_height.png", null));  // a DFF map
        assertFalse(GalleryActivity.isUser("photo_cwide1.png", "something else"));
    }

    @Test
    public void runIdIsTheNameBetweenPrefixAndExtension() {
        assertEquals("20261205-114814", GalleryActivity.runId("photo_20261205-114814.png"));
        assertEquals("20261205-120942_height", GalleryActivity.runId("photo_20261205-120942_height.png"));
        assertNull(GalleryActivity.runId("photo_.png"));
        assertNull(GalleryActivity.runId("photo.png"));
    }

    @Test
    public void readsTheTopLevelSourceOfTheReportBesideIt() throws IOException {
        File d = tmp.getRoot();
        File user = touch(d, "photo_20261205-130000.png");
        write(d, "report_20261205-130000.json", "{\"schema\":\"holoscope.report/1\",\"source\":\"user\"}");
        File auto = touch(d, "photo_20261205-130001.png");  // a shutter-like name an intent wrote
        write(d, "report_20261205-130001.json", "{\"source\":\"automated\"}");
        File old = touch(d, "photo_20261205-130002.png");  // before the field: the name decides
        write(d, "report_20261205-130002.json", "{\"params\":{\"source\":\"measure_ui\"}}");
        File test = touch(d, "photo_gs0s850.png");  // no report
        File broken = touch(d, "photo_pm1.png");
        write(d, "report_pm1.json", "{not json");

        assertEquals("user", GalleryActivity.reportSource(user));
        assertEquals("automated", GalleryActivity.reportSource(auto));
        assertNull(GalleryActivity.reportSource(old));  // only the top level counts
        assertNull(GalleryActivity.reportSource(test));
        assertNull(GalleryActivity.reportSource(broken));

        List<File> mine = GalleryActivity.userCaptures(d);
        assertEquals(2, mine.size());
        assertTrue(mine.contains(user));
        assertTrue(mine.contains(old));
        assertEquals(5, GalleryActivity.captures(d).size());  // nothing is dropped from the full list
    }

    @Test
    public void aDerivedImageFollowsTheRunThatMadeIt() throws IOException {
        File d = tmp.getRoot();
        write(d, "report_20261205-140000.json", "{\"source\":\"user\"}");  // a shutter HDR shot
        File hdr = touch(d, "photo_20261205-140000_hdr.png");
        write(d, "report_hdrcheck.json", "{\"source\":\"automated\"}");  // an intent's RAW burst
        File raw = touch(d, "photo_hdrcheck_raw.png");
        write(d, "report_20261205-140001_height.json", "{\"source\":\"user\"}");  // the longest id wins
        write(d, "report_20261205-140001.json", "{\"source\":\"automated\"}");
        File h = touch(d, "photo_20261205-140001_height.png");

        assertEquals("user", GalleryActivity.reportSource(hdr));
        assertEquals("automated", GalleryActivity.reportSource(raw));
        assertEquals("user", GalleryActivity.reportSource(h));
        assertNull(GalleryActivity.reportOf(new File(d, "photo_nosuchrun_hdr.png")));
        assertEquals(java.util.Arrays.asList(hdr, h), sorted(GalleryActivity.userCaptures(d)));
    }

    private static List<File> sorted(List<File> l) {
        java.util.Collections.sort(l);
        return l;
    }

    private static File touch(File d, String name) throws IOException {
        File f = new File(d, name);
        assertTrue(f.createNewFile());
        return f;
    }

    private static void write(File d, String name, String text) throws IOException {
        try (FileOutputStream o = new FileOutputStream(new File(d, name))) {
            o.write(text.getBytes(StandardCharsets.UTF_8));
        }
    }
}
