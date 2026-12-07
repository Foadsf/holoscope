package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

import java.util.concurrent.CountDownLatch;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Issue #124: a running Stack or Surface capture could not be cancelled (the shutter ignored taps while busy). A cancel
 * stops the run before it writes its files; once the run has committed to writing them, the cancel is refused.
 */
public class RunGateTest {
    @Test
    public void aRunningCaptureCanBeCancelled() {
        RunGate g = new RunGate();
        assertTrue(g.cancel());
        assertTrue(g.cancelled());
        assertFalse("a cancelled run writes no files", g.commit());
        assertFalse("cancelled once", g.cancel());
    }

    @Test
    public void aCommittedRunRefusesTheCancel() {
        RunGate g = new RunGate();
        assertTrue(g.commit());
        assertFalse(g.cancel());
        assertFalse(g.cancelled());
    }

    @Test
    public void cancelAndCommitRacingExactlyOneWins() throws InterruptedException {
        for (int k = 0; k < 500; k++) {
            RunGate g = new RunGate();
            AtomicInteger wins = new AtomicInteger();
            CountDownLatch go = new CountDownLatch(1), done = new CountDownLatch(2);
            Thread a = new Thread(() -> {
                await(go);
                if (g.cancel()) wins.incrementAndGet();
                done.countDown();
            });
            Thread b = new Thread(() -> {
                await(go);
                if (g.commit()) wins.incrementAndGet();
                done.countDown();
            });
            a.start();
            b.start();
            go.countDown();
            done.await();
            assertEquals(1, wins.get());
        }
    }

    private static void await(CountDownLatch l) {
        try {
            l.await();
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }
}
