package io.github.foadsf.holoscope;

/**
 * Cancel or commit, once (issue #124). A run the user cancels stops at its worker's next check and writes nothing but
 * its report; once the worker commits to writing its files, a cancel is refused, so no file is left half written.
 */
final class RunGate {
    private static final int RUNNING = 0, CANCELLED = 1, COMMITTED = 2;
    private final java.util.concurrent.atomic.AtomicInteger state = new java.util.concurrent.atomic.AtomicInteger();

    /** Asks the run to stop; false if it cannot (already committed, or already cancelled). */
    boolean cancel() {
        return state.compareAndSet(RUNNING, CANCELLED);
    }

    /** The worker is about to write its files; false if the run was cancelled first. */
    boolean commit() {
        return state.compareAndSet(RUNNING, COMMITTED);
    }

    boolean cancelled() {
        return state.get() == CANCELLED;
    }
}
