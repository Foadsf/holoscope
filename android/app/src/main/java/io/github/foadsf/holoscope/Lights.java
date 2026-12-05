package io.github.foadsf.holoscope;

import android.Manifest;
import android.content.Context;
import android.content.pm.PackageManager;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.os.Build;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.SystemClock;

import java.util.ArrayList;
import java.util.List;

/**
 * The light sources on the back of the phone the app can switch: the camera's torch (Camera2), and on phones with a
 * heart-rate module whose LEDs light while its sensors are read, the red and the IR LED (Samsung's vendor sensors
 * hrm_led_red and hrm_led_ir, which need BODY_SENSORS). None has brightness levels the app can set on the test phone
 * (no FLASH_INFO_STRENGTH_MAXIMUM_LEVEL). A source is "available" when the app can switch it; whether the camera sees it
 * is measured (G-LIGHT-2), not assumed. Without BODY_SENSORS the heart-rate sources are unavailable and everything else
 * works.
 */
final class Lights {
    private Lights() {}

    enum Source {
        TORCH("torch"), HRM_RED("hrm_red"), HRM_IR("hrm_ir");

        final String key;

        Source(String key) {
            this.key = key;
        }

        static Source of(String key) {
            for (Source s : values())
                if (s.key.equalsIgnoreCase(key)) return s;
            return null;
        }

        boolean hrm() {
            return this != TORCH;
        }
    }

    /** Samsung's vendor sensor types of the heart-rate module's LEDs (dumpsys sensorservice on the test phone). */
    static final int TYPE_HRM_LED_IR = 65571, TYPE_HRM_LED_RED = 65572;

    /** The one line the app shows when it asks for BODY_SENSORS (only when a heart-rate light is chosen). */
    static final String PERMISSION_WHY = "The heart-rate sensor's red and IR LEDs light the sample only while the app "
            + "reads that sensor; Android asks for the body-sensor permission to do so. No heart-rate data is kept.";

    static boolean bodySensorsGranted(Context c) {
        if (Build.VERSION.SDK_INT < 23) return true;  // granted at install below API 23
        return c.checkSelfPermission(Manifest.permission.BODY_SENSORS) == PackageManager.PERMISSION_GRANTED;
    }

    /** The heart-rate LED sensor of a source, by vendor type or by its string type; null if the phone has none. */
    static Sensor hrmSensor(SensorManager sm, Source s) {
        if (sm == null || !s.hrm()) return null;
        int type = s == Source.HRM_RED ? TYPE_HRM_LED_RED : TYPE_HRM_LED_IR;
        String name = s == Source.HRM_RED ? "hrm_led_red" : "hrm_led_ir";
        for (Sensor x : sm.getSensorList(Sensor.TYPE_ALL)) {
            String st = x.getStringType();
            if (x.getType() == type || (st != null && st.toLowerCase(java.util.Locale.US).endsWith(name))) return x;
        }
        return null;
    }

    /** Why the app cannot switch a source on this phone, or null when it can. */
    static String unavailable(Context c, CameraController cam, Source s) {
        if (s == Source.TORCH) return cam != null && cam.hasFlash() ? null : "this camera has no flash unit";
        SensorManager sm = (SensorManager) c.getSystemService(Context.SENSOR_SERVICE);
        if (hrmSensor(sm, s) == null) return "no " + s.key + " sensor on this phone";
        if (!bodySensorsGranted(c)) return "BODY_SENSORS not granted";
        return null;
    }

    /**
     * Whether a heart-rate LED runs: its sensor is registered for up to timeoutMs and must deliver an event (the module
     * drives its LEDs only while it measures; on the test phone the sensors deliver nothing to an app, and the camera
     * sees no LED light). Blocks the calling thread: never call it on the UI thread. The UI offers a heart-rate light
     * only when this is true.
     */
    static boolean hrmRuns(Context c, Source s, long timeoutMs) {
        if (unavailable(c, null, s) != null) return false;
        SensorManager sm = (SensorManager) c.getSystemService(Context.SENSOR_SERVICE);
        Hrm h = new Hrm(sm, hrmSensor(sm, s));
        h.set(true);
        long end = SystemClock.elapsedRealtime() + timeoutMs;
        while (h.events() == 0 && SystemClock.elapsedRealtime() < end) SystemClock.sleep(20);
        boolean runs = h.events() > 0;
        h.close();
        return runs;
    }

    /**
     * Switches one heart-rate LED by registering (on) and unregistering (off) its sensor, on its own thread, and logs
     * every switch and the first sensor event after each "on" (elapsedRealtimeNanos, the camera's REALTIME clock).
     */
    static final class Hrm implements SensorEventListener {
        private final SensorManager sm;
        private final Sensor sensor;
        private final HandlerThread thread = new HandlerThread("hrm-light");
        private final Handler handler;
        private boolean on;
        private boolean waitingFirst;
        /** {t_ns, kind}: kind 1 = switched on, 0 = switched off, 2 = first sensor event after switching on. */
        private final List<long[]> log = new ArrayList<>();
        private volatile int events;

        Hrm(SensorManager sm, Sensor sensor) {
            this.sm = sm;
            this.sensor = sensor;
            thread.start();
            handler = new Handler(thread.getLooper());
        }

        void set(boolean lit) {
            handler.post(() -> {
                if (lit == on) return;
                if (lit) {
                    on = sm.registerListener(this, sensor, SensorManager.SENSOR_DELAY_FASTEST, handler);
                    waitingFirst = on;
                } else {
                    sm.unregisterListener(this);
                    on = false;
                }
                synchronized (log) {
                    log.add(new long[]{SystemClock.elapsedRealtimeNanos(), lit && on ? 1 : 0});
                }
            });
        }

        /** Switches off and stops the thread; returns the switch log. */
        List<long[]> close() {
            set(false);
            final Object done = new Object();
            synchronized (done) {
                handler.post(() -> {
                    synchronized (done) {
                        done.notifyAll();
                    }
                });
                try {
                    done.wait(2000);
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                }
            }
            thread.quitSafely();
            synchronized (log) {
                return new ArrayList<>(log);
            }
        }

        int events() {
            return events;
        }

        @Override
        public void onSensorChanged(SensorEvent e) {
            events++;
            if (waitingFirst) {
                waitingFirst = false;
                synchronized (log) {
                    log.add(new long[]{SystemClock.elapsedRealtimeNanos(), 2});
                }
            }
        }

        @Override
        public void onAccuracyChanged(Sensor s, int accuracy) {
        }
    }
}
