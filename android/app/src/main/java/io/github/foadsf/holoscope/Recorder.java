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
    private int frames, sensorEvents, errors;
    private final AtomicInteger queuedFrames = new AtomicInteger();

    Recorder(String path, String deviceJson, String sessionJson, String runId) {
        handle = Native.LOADED ? Native.captureOpen(path, "holoscope " + Report.BuildConfigShim.VERSION, deviceJson,
                sessionJson, SystemClock.elapsedRealtimeNanos(), runId) : 0;
        open = handle != 0;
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
            int rc = Native.captureWriteFrame(handle, cameraId, header, pixels, publishNs);
            if (rc == 0) frames++;
            else errors++;
            queuedFrames.decrementAndGet();
        });
    }

    @Override
    public void onSensorChanged(SensorEvent e) {
        if (!open) return;
        ByteBuffer b = ByteBuffer.allocate(40).order(ByteOrder.LITTLE_ENDIAN);
        b.putLong(0, e.timestamp).putInt(8, e.sensor.getType()).putInt(12, e.accuracy);
        for (int i = 0; i < 6; i++) b.putFloat(16 + 4 * i, i < e.values.length ? e.values[i] : 0f);
        final byte[] ev = b.array();
        final long pub = SystemClock.elapsedRealtimeNanos();
        q.add(() -> {
            if (Native.captureWriteSensor(handle, ev, pub) == 0) sensorEvents++;
            else errors++;
        });
    }

    @Override
    public void onAccuracyChanged(Sensor s, int a) {
    }

    /** Stops the IMU, writes everything queued, closes the file; returns {frames, sensor events, errors, close rc}. */
    int[] close(String extraStatsJson) {
        if (sm != null) sm.unregisterListener(this);
        sm = null;
        final int[] out = new int[4];
        q.add(() -> {
            String stats = "{\"frames\":" + frames + ",\"sensor_events\":" + sensorEvents + ",\"write_errors\":" + errors
                    + (extraStatsJson == null || extraStatsJson.isEmpty() ? "" : "," + extraStatsJson) + "}";
            out[3] = open ? Native.captureClose(handle, stats, SystemClock.elapsedRealtimeNanos()) : -1;
            open = false;
        });
        q.add(STOP);
        try {
            writer.join(30_000);
        } catch (InterruptedException e) {
            Log.w(TAG, "writer join interrupted");
        }
        out[0] = frames;
        out[1] = sensorEvents;
        out[2] = errors;
        return out;
    }
}
