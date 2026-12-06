package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotEquals;

import org.junit.Test;

/** Recorder.close(): a writer still running after the join timeout is a failed close, not rc 0. */
public class RecorderCloseTest {
    @Test
    public void aWriterStillRunningIsATimeoutNotSuccess() {
        assertEquals(Recorder.CLOSE_TIMEOUT, Recorder.closeRc(true, 0));
        assertNotEquals(0, Recorder.CLOSE_TIMEOUT);
        for (int nativeRc = -3; nativeRc <= -1; nativeRc++) assertNotEquals(nativeRc, Recorder.CLOSE_TIMEOUT);
    }

    @Test
    public void aFinishedWriterGivesTheNativeRc() {
        assertEquals(0, Recorder.closeRc(false, 0));
        assertEquals(-2, Recorder.closeRc(false, -2));
    }
}
