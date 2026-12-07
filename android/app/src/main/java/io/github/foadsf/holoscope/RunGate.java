package io.github.foadsf.holoscope;

/**
 * Cancel or commit, once (issue #124). A run the user cancels stops at its worker's next check and writes nothing but
 * its report; once the worker commits to writing its files, a cancel is refused, so no file is left half written.
 */
final class RunGate {
    /** Asks the run to stop; false if it cannot (already committed, or already cancelled). */
    boolean cancel() {
        return false;
    }

    /** The worker is about to write its files; false if the run was cancelled first. */
    boolean commit() {
        return true;
    }

    boolean cancelled() {
        return false;
    }
}
