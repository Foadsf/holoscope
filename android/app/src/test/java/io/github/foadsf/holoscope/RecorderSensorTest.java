package io.github.foadsf.holoscope;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/** AN-9: the Recorder's sensor-event queue is bounded like the frame backlog, so a stalled writer cannot OOM the app. */
public class RecorderSensorTest {
    @Test
    public void eventsQueueWhileTheWriterKeepsUp() {
        assertFalse(Recorder.dropSensorEvent(0));
        assertFalse(Recorder.dropSensorEvent(Recorder.SENSOR_QUEUE_MAX));
    }

    @Test
    public void eventsDropOnceTheQueueIsPastTheBound() {
        assertTrue(Recorder.dropSensorEvent(Recorder.SENSOR_QUEUE_MAX + 1));
        assertTrue(Recorder.dropSensorEvent(10000));
    }
}
