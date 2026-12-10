package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotEquals;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/** AN-1: an intent-supplied run_id is never used as a file name as-is (MainActivity is exported). */
public class RunIdTest {
    @Test
    public void safeIdsPassThrough() {
        assertEquals("r1", MainActivity.sanitiseRunId("r1"));
        assertEquals("20261210-205233", MainActivity.sanitiseRunId("20261210-205233"));
        assertEquals("a-b_c9", MainActivity.sanitiseRunId("a-b_c9"));
        assertEquals("x", MainActivity.sanitiseRunId("x"));
    }

    @Test
    public void traversalIdsAreReplacedByAFreshId() {
        for (String bad : new String[]{"../x", "..", "a/b", "/abs", "a b", "", ".hidden", "-lead", "_lead",
                "a".repeat(65), "a;b", "a\0b"}) {
            String got = MainActivity.sanitiseRunId(bad);
            assertTrue("bad id kept: " + bad, got.matches("[A-Za-z0-9][A-Za-z0-9_-]{0,63}"));
            assertNotEquals(bad, got);
        }
    }

    @Test
    public void nullIdGeneratesATimestampId() {
        String got = MainActivity.sanitiseRunId(null);
        assertTrue(got.matches("\\d{8}-\\d{6}"));
    }
}
