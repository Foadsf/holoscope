package io.github.foadsf.holoscope;

import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.os.SystemClock;
import android.util.Log;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Writes one capture file (docs/FORMAT.md): camera frames and, when asked, the gyroscope and accelerometer at their
 * fastest rate, on the sensors' clock (the camera's when it reports REALTIME timestamps). All native writes happen on
 * one writer thread; frames and sensor events are queued from the camera and sensor threads.
 */
final class Recorder implements SensorEventListener {
    private static final String TAG = "holoscope.rec";
    private static final int[] IMU = {Sensor.TYPE_GYROSCOPE, Sensor.TYPE_ACCELEROMETER,
            Sensor.TYPE_GYROSCOPE_UNCALIBRATED};

    private final LinkedBlockingQueue<Runnable> q = new LinkedBlockingQueue<>();
    private final Thread writer;
    private final long handle;
    private SensorManager sm;
    private volatile boolean open;
    /** Writer thread only: set once the file is closed, after which every queued write is dropped unrun. */
    private boolean closed;
    private int frames, sensorEvents, errors, sensorDropped;
    private final AtomicInteger queuedFrames = new AtomicInteger();

    /**
     * Sensor events queued past this are dropped (counted): frames are dropped past a backlog of 60, but every IMU
     * event at SENSOR_DELAY_FASTEST used to be queued unconditionally, so a stalled writer let the queue grow without
     * bound (AN-9). Pure predicate; unit-tested.
     */
    static final int SENSOR_QUEUE_MAX = 120;

    static boolean dropSensorEvent(int queueSize) {
        return queueSize > SENSOR_QUEUE_MAX;
    }

    /** Sensor events dropped for want of writer room (AN-9). */
    int sensorDropped() {
        return sensorDropped;
    }

    Recorder(String path, String deviceJson, String sessionJson, String runId) {
        handle = Native.LOADED ? Native.captureOpen(path, "holoscope " + Report.BuildConfigShim.VERSION, deviceJson,
                sessionJson, SystemClock.elapsedRealtimeNanos(), runId) : 0;
        open = handle != 0;
        if (!open) {  // nothing to write: no thread, which no caller of a failed open would ever stop
            writer = null;
            return;
        }
        writer = new Thread(() -> {
            while (true) {
                Runnable r;
                try {
                    r = q.take();
                } catch (InterruptedException e) {
                    return;
                }
                if (r == STOP) return;
                r.run();
            }
        }, "capture-writer");
        writer.start();
    }

    private static final Runnable STOP = () -> {
    };

    boolean isOpen() {
        return open;
    }

    int frames() {
        return frames;
    }

    /** Frames handed over and not yet written: the caller drops frames rather than queue without bound. */
    int backlog() {
        return queuedFrames.get();
    }

    void startImu(SensorManager sm) {
        this.sm = sm;
        for (int type : IMU) {
            Sensor s = sm.getDefaultSensor(type);
            if (s != null) sm.registerListener(this, s, SensorManager.SENSOR_DELAY_FASTEST);
        }
    }

    void frame(String cameraId, byte[] header, byte[] pixels, long publishNs) {
        if (!open) return;
        queuedFrames.incrementAndGet();
        q.add(() -> {
            if (!closed) {
                int rc = Native.captureWriteFrame(handle, cameraId, header, pixels, publishNs);
                if (rc == 0) frames++;
                else errors++;
            }
            queuedFrames.decrementAndGet();
        });
    }

    @Override
    public void onSensorChanged(SensorEvent e) {
        if (!open) return;
        if (dropSensorEvent(q.size())) {  // AN-9: the writer is stalled; drop the event instead of queueing it
            sensorDropped++;
            return;
        }
        ByteBuffer b = ByteBuffer.allocate(40).order(ByteOrder.LITTLE_ENDIAN);
        b.putLong(0, e.timestamp).putInt(8, e.sensor.getType()).putInt(12, e.accuracy);
        for (int i = 0; i < 6; i++) b.putFloat(16 + 4 * i, i < e.values.length ? e.values[i] : 0f);
        final byte[] ev = b.array();
        final long pub = SystemClock.elapsedRealtimeNanos();
        q.add(() -> {
            if (closed) return;
            if (Native.captureWriteSensor(handle, ev, pub) == 0) sensorEvents++;
            else errors++;
        });
    }

    @Override
    public void onAccuracyChanged(Sensor s, int a) {
    }

    /** How long close() waits for the writer to drain the queue and close the file. */
    static final long CLOSE_JOIN_MS = 30_000;
    /**
     * close()'s rc when the writer was still running after CLOSE_JOIN_MS: the file was not closed (yet). Not a native
     * rc (those are HSP_ERR_*, -1 to -3), so a report tells a timeout from a failed close.
     */
    static final int CLOSE_TIMEOUT = -10;

    /** The close rc: the native close's, unless the writer had not finished (a timeout used to read as rc 0). */
    static int closeRc(boolean writerStillRunning, int nativeRc) {
        return writerStillRunning ? CLOSE_TIMEOUT : nativeRc;
    }

    /**
     * Stops the IMU, writes everything queued, closes the file; returns {frames, sensor events, errors, close rc}
     * (CLOSE_TIMEOUT when the writer had not finished).
     * A frame or sensor event that slips into the queue after the close (its caller saw open just before) is dropped
     * on the writer thread, never written to the freed native writer.
     */
    int[] close(String extraStatsJson) {
        if (sm != null) sm.unregisterListener(this);
        sm = null;
        open = false;
        final int[] out = new int[4];
        if (writer == null) {
            out[3] = -1;
            return out;
        }
        final int[] rc = {0};  // the native close's rc, written on the writer thread
        q.add(() -> {
            if (closed) return;
            String stats = "{\"frames\":" + frames + ",\"sensor_events\":" + sensorEvents + ",\"write_errors\":" + errors
                    + (extraStatsJson == null || extraStatsJson.isEmpty() ? "" : "," + extraStatsJson) + "}";
            rc[0] = Native.captureClose(handle, stats, SystemClock.elapsedRealtimeNanos());
            closed = true;
        });
        q.add(STOP);
        try {
            writer.join(CLOSE_JOIN_MS);
        } catch (InterruptedException e) {
            Log.w(TAG, "writer join interrupted");
            Thread.currentThread().interrupt();
        }
        out[3] = closeRc(writer.isAlive(), rc[0]);
        if (out[3] == CLOSE_TIMEOUT) Log.w(TAG, "writer still running after " + CLOSE_JOIN_MS + " ms: file not closed");
        out[0] = frames;
        out[1] = sensorEvents;
        out[2] = errors;
        return out;
    }
}
