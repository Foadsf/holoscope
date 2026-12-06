package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNotSame;
import static org.junit.Assert.assertSame;

import org.junit.Test;

/**
 * Issue #85: a worker that outlives its run (the camera was lost and failRun cleared the report) read host.report() as
 * null and crashed the app. Report.of gives the run its own report while it runs, and otherwise a detached one: never
 * null, and never the next run's report.
 */
public class ReportOfTest {
    @Test
    public void aRunGetsItsOwnReport() {
        Report r = new Report("run-a", "raw_burst");
        assertSame(r, Report.of(r, "run-a"));
    }

    @Test
    public void anEndedRunGetsADetachedReportNotNull() {
        Report d = Report.of(null, "run-a");
        assertNotNull(d);
        assertEquals("run-a", d.runId);
        assertEquals("detached", d.root.optString("action"));
        d.warn("interrupted while writing DNGs").timing("dng_ms", 12.0).param("controls_restored", true);  // no NPE
    }

    @Test
    public void aLateWorkerDoesNotWriteIntoTheNextRun() {
        Report next = new Report("run-b", "photo");
        Report late = Report.of(next, "run-a");
        assertNotSame(next, late);
        late.warn("camera lost");
        assertEquals(0, next.warnings.length());
    }
}
