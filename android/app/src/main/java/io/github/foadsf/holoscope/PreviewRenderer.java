package io.github.foadsf.holoscope;

import android.graphics.SurfaceTexture;
import android.opengl.EGL14;
import android.opengl.EGLExt;
import android.opengl.GLES11Ext;
import android.opengl.GLES20;
import android.opengl.GLSurfaceView;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.Process;
import android.os.SystemClock;
import android.util.Log;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.FloatBuffer;
import java.util.List;

import javax.microedition.khronos.egl.EGLConfig;
import javax.microedition.khronos.opengles.GL10;

/**
 * Draws the camera preview (an external OES texture) with GLES 2.0, which every Android 5+ phone has: rotation to
 * the display, aspect-correct fit, focus peaking (modified Laplacian of luma on the preview texels, painted where it
 * exceeds a threshold) and clipped-highlight zebra. Records per-frame timing for G-LIVE.
 */
final class PreviewRenderer implements GLSurfaceView.Renderer, SurfaceTexture.OnFrameAvailableListener {
    interface Host {
        void onSurfaceTextureReady(SurfaceTexture st);
    }

    private static final String VS = "attribute vec2 aPos; attribute vec2 aUv; uniform mat4 uTex; varying vec2 vUv;\n"
            + "void main() { gl_Position = vec4(aPos, 0.0, 1.0); vUv = (uTex * vec4(aUv, 0.0, 1.0)).xy; }\n";
    private static final String FS = "#extension GL_OES_EGL_image_external : require\n"
            + "precision mediump float;\n"
            + "uniform samplerExternalOES uCam; uniform vec2 uTexel; uniform float uPeak; uniform float uThresh;\n"
            + "uniform float uZebra; varying vec2 vUv;\n"
            + "float L(vec2 o) { vec3 c = texture2D(uCam, vUv + o * uTexel).rgb; return dot(c, vec3(0.299, 0.587, 0.114)); }\n"
            + "void main() {\n"
            + "  vec3 c = texture2D(uCam, vUv).rgb;\n"
            + "  if (uPeak > 0.5) {\n"
            + "    float l = L(vec2(0.0));\n"
            + "    float m = abs(2.0 * l - L(vec2(-1.0, 0.0)) - L(vec2(1.0, 0.0))) + abs(2.0 * l - L(vec2(0.0, -1.0)) - L(vec2(0.0, 1.0)));\n"
            + "    if (m > uThresh) c = mix(c, vec3(1.0, 0.1, 0.1), 0.85);\n"
            + "  }\n"
            + "  if (uZebra > 0.5 && max(c.r, max(c.g, c.b)) > 0.98) {\n"
            + "    float s = mod(floor((gl_FragCoord.x + gl_FragCoord.y) / 8.0), 2.0);\n"
            + "    c = mix(c, vec3(s), 0.6);\n"
            + "  }\n"
            + "  gl_FragColor = vec4(c, 1.0);\n"
            + "}\n";

    private final GLSurfaceView view;
    private final Host host;
    final LiveStats stats = new LiveStats();
    private SurfaceTexture st;
    private int prog, tex, aPos, aUv, uTex, uTexel, uPeak, uThresh, uZebra;
    private final float[] texMatrix = new float[16];
    private FloatBuffer quad;
    /** What the quad was last built for; it is built again only when they change, not every frame (issue #123). */
    private float quadSx = Float.NaN, quadSy = Float.NaN;
    private int quadTurn = -1;
    private static final float[] CORNERS = {0, 0, 1, 0, 0, 1, 1, 1};  // display corners BL, BR, TL, TR (y up)
    private int viewW, viewH;
    private volatile int camW = 4, camH = 3;   // preview buffer size, sensor orientation
    private volatile int rotation = 90;         // degrees the raw buffer must turn to be upright on the display
    private volatile int uvTurn = 0;            // what is left after the SurfaceTexture transform (MainActivity.textureTurn)
    private volatile boolean logMatrix = true;
    volatile boolean peaking = true;
    volatile float peakThreshold = 0.12f;
    volatile boolean zebra = true;
    private boolean timestamps;
    private volatile int timestampSupport;
    volatile long lastQueryError;
    /** Frame pacing: ask the compositor to show each frame a fixed delay after its sensor timestamp. */
    volatile boolean pacing;  // off by default: on the test phone it did not remove the judder (p95 interval 45 ms either way)
    private final long[] readyHist = new long[64];
    private int readyN;
    private volatile long paceDelayNs;
    private volatile long lastSensorNs;
    private volatile int framesDrawn;
    /**
     * Render the GL surface at the camera's resolution and let the display hardware scale it up, instead of shading
     * every pixel of a 1440 x 2960 screen: the peaking shader reads five texels per fragment, so on the test phone
     * this halves the GPU time of a frame (13.5 ms median at full size). Off: shade at the view's full size.
     */
    volatile boolean fitSurface = true;
    private volatile String surfaceSize = "";
    /** Frame-available callbacks on their own display-priority thread, not the main looper the UI also uses. */
    private final HandlerThread frameThread = new HandlerThread("frames", Process.THREAD_PRIORITY_DISPLAY);
    private final Handler frameHandler;

    PreviewRenderer(GLSurfaceView view, Host host) {
        this.view = view;
        this.host = host;
        frameThread.start();
        frameHandler = new Handler(frameThread.getLooper());
    }

    /**
     * @param rotationDeg clockwise turn of the raw buffer (photo pixels) to the display: sets the letterbox aspect
     * @param uvTurnDeg   clockwise turn the quad still applies after the SurfaceTexture transform matrix
     */
    void setBufferGeometry(int w, int h, int rotationDeg, int uvTurnDeg) {
        camW = w;
        camH = h;
        rotation = rotationDeg;
        uvTurn = uvTurnDeg;
        logMatrix = true;
        view.post(this::fitSurfaceSize);
    }

    /** UI thread: size the surface so the letterboxed camera image maps to at most one surface pixel per texel. */
    void fitSurfaceSize() {
        int vw = view.getWidth(), vh = view.getHeight();
        if (vw <= 0 || vh <= 0) return;
        boolean turn = rotation % 180 != 0;
        float bw = turn ? camH : camW, bh = turn ? camW : camH;
        float s = Math.min(vw / bw, vh / bh);
        if (!fitSurface || s <= 1f) {
            view.getHolder().setSizeFromLayout();
            surfaceSize = vw + "x" + vh;
            return;
        }
        int sw = Math.round(vw / s) & ~1, sh = Math.round(vh / s) & ~1;
        view.getHolder().setFixedSize(sw, sh);
        surfaceSize = sw + "x" + sh;
    }

    String surfaceSize() {
        return surfaceSize;
    }

    int framesDrawn() {
        return framesDrawn;
    }

    long lastSensorNs() {
        return lastSensorNs;
    }

    @Override
    public void onSurfaceCreated(GL10 gl, EGLConfig config) {
        int[] t = new int[1];
        GLES20.glGenTextures(1, t, 0);
        tex = t[0];
        GLES20.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, tex);
        GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES20.GL_TEXTURE_MIN_FILTER, GLES20.GL_LINEAR);
        GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES20.GL_TEXTURE_MAG_FILTER, GLES20.GL_LINEAR);
        GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES20.GL_TEXTURE_WRAP_S, GLES20.GL_CLAMP_TO_EDGE);
        GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES20.GL_TEXTURE_WRAP_T, GLES20.GL_CLAMP_TO_EDGE);
        prog = link(VS, FS);
        aPos = GLES20.glGetAttribLocation(prog, "aPos");
        aUv = GLES20.glGetAttribLocation(prog, "aUv");
        uTex = GLES20.glGetUniformLocation(prog, "uTex");
        uTexel = GLES20.glGetUniformLocation(prog, "uTexel");
        uPeak = GLES20.glGetUniformLocation(prog, "uPeak");
        uThresh = GLES20.glGetUniformLocation(prog, "uThresh");
        uZebra = GLES20.glGetUniformLocation(prog, "uZebra");
        quad = ByteBuffer.allocateDirect(16 * 4).order(ByteOrder.nativeOrder()).asFloatBuffer();
        quadTurn = -1;  // a new buffer: build it on the next frame
        st = new SurfaceTexture(tex);
        st.setOnFrameAvailableListener(this, frameHandler);
        timestamps = Native.LOADED && Native.eglEnableTimestamps();
        timestampSupport = timestamps ? Native.eglTimestampSupport() : 0;
        host.onSurfaceTextureReady(st);
    }

    boolean presentTimestamps() {
        return timestamps;
    }

    /** Bit 6: display present time; bit 2: latch; bit 4: last composition start (see jni_bridge.cpp). */
    int timestampSupport() {
        return timestampSupport;
    }

    @Override
    public void onSurfaceChanged(GL10 gl, int w, int h) {
        viewW = w;
        viewH = h;
        GLES20.glViewport(0, 0, w, h);
        // A resize (fitSurfaceSize) makes GLSurfaceView create a new EGL surface: timestamps are per surface.
        timestamps = Native.LOADED && Native.eglEnableTimestamps();
        timestampSupport = timestamps ? Native.eglTimestampSupport() : 0;
        for (LiveStats.Row r : stats.pending()) stats.resolved(r);  // frame ids of the old surface are void
    }

    @Override
    public void onFrameAvailable(SurfaceTexture s) {
        view.requestRender();
    }

    @Override
    public void onDrawFrame(GL10 gl) {
        if (st == null) return;
        long drawNs = SystemClock.elapsedRealtimeNanos();
        st.updateTexImage();
        st.getTransformMatrix(texMatrix);
        if (logMatrix) {
            logMatrix = false;
            Log.i("holoscope.gl", String.format(java.util.Locale.US,
                    "tex_matrix %.2f %.2f %.2f %.2f rotation=%d uv_turn=%d", texMatrix[0], texMatrix[1], texMatrix[4],
                    texMatrix[5], rotation, uvTurn));
        }
        long sensorNs = st.getTimestamp();
        // Fit the upright buffer inside the view (letterbox), whole picture visible.
        boolean swap = rotation % 180 != 0;
        float bw = swap ? camH : camW, bh = swap ? camW : camH;
        float s = Math.min(viewW / bw, viewH / bh);
        float sx = bw * s / viewW, sy = bh * s / viewH;
        int turn = uvTurn;
        if (sx != quadSx || sy != quadSy || turn != quadTurn) {
            quadSx = sx;
            quadSy = sy;
            quadTurn = turn;
            quad.position(0);
            for (int i = 0; i < 4; i++) {
                float x = CORNERS[2 * i], y = CORNERS[2 * i + 1];
                float[] uv = bufferUv(x, y, turn);
                quad.put(x * 2 * sx - sx).put(y * 2 * sy - sy).put(uv[0]).put(uv[1]);
            }
        }
        GLES20.glClearColor(0, 0, 0, 1);
        GLES20.glClear(GLES20.GL_COLOR_BUFFER_BIT);
        GLES20.glUseProgram(prog);
        GLES20.glActiveTexture(GLES20.GL_TEXTURE0);
        GLES20.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, tex);
        GLES20.glUniformMatrix4fv(uTex, 1, false, texMatrix, 0);
        GLES20.glUniform2f(uTexel, 1f / camW, 1f / camH);
        GLES20.glUniform1f(uPeak, peaking ? 1f : 0f);
        GLES20.glUniform1f(uThresh, peakThreshold);
        GLES20.glUniform1f(uZebra, zebra ? 1f : 0f);
        quad.position(0);
        GLES20.glVertexAttribPointer(aPos, 2, GLES20.GL_FLOAT, false, 16, quad);
        GLES20.glEnableVertexAttribArray(aPos);
        quad.position(2);
        GLES20.glVertexAttribPointer(aUv, 2, GLES20.GL_FLOAT, false, 16, quad);
        GLES20.glEnableVertexAttribArray(aUv);
        GLES20.glDrawArrays(GLES20.GL_TRIANGLE_STRIP, 0, 4);
        pace(sensorNs, drawNs);
        framesDrawn++;
        lastSensorNs = sensorNs;
        if (stats.active()) {
            LiveStats.Row r = new LiveStats.Row();
            r.sensorNs = sensorNs;
            r.drawNs = drawNs;
            r.frameId = timestamps ? Native.eglNextFrameId() : -1;
            // GLSurfaceView swaps right after this returns; glFinish makes "swap" the time the frame is complete.
            GLES20.glFinish();
            r.swapNs = SystemClock.elapsedRealtimeNanos();
            stats.add(r);
        }
        resolvePresentTimes();
    }

    /**
     * Camera frames arrive every 33.3 ms with a fixed phase to the sensor clock, but finish drawing near a display
     * refresh edge, so the compositor shows some after one refresh and some after three (judder). Asking for each
     * frame to appear a fixed delay after its sensor timestamp (eglPresentationTimeANDROID, API 18) gives every frame
     * the same refresh: the delay is the 95th percentile of draw-ready time over the last 64 frames plus 4 ms, so a
     * frame is never asked for before it can be ready and no latency is added beyond that.
     */
    private void pace(long sensorNs, long drawNs) {
        if (!pacing || sensorNs <= 0) return;
        readyHist[readyN++ % readyHist.length] = drawNs - sensorNs;
        int n = Math.min(readyN, readyHist.length);
        if (n < 8) return;
        long[] h = java.util.Arrays.copyOf(readyHist, n);
        java.util.Arrays.sort(h);
        long delay = h[(int) Math.ceil(0.95 * n) - 1] + 12_000_000L;  // ready-to-draw p95 + draw/swap + margin
        paceDelayNs = delay;
        long offset = SystemClock.elapsedRealtimeNanos() - System.nanoTime();  // BOOTTIME - MONOTONIC
        try {
            EGLExt.eglPresentationTimeANDROID(EGL14.eglGetCurrentDisplay(),
                    EGL14.eglGetCurrentSurface(EGL14.EGL_DRAW), sensorNs + delay - offset);
        } catch (RuntimeException ignored) {
        }
    }

    long paceDelayNs() {
        return paceDelayNs;
    }

    /**
     * Buffer texture coordinate (y up) shown at display point (x, y) when the buffer must turn rotationDeg clockwise
     * to be upright (SENSOR_ORIENTATION convention). Pure; unit-tested.
     */
    static float[] bufferUv(float x, float y, int rotationDeg) {
        switch (((rotationDeg % 360) + 360) % 360) {
            case 90: return new float[]{1 - y, x};
            case 180: return new float[]{1 - x, 1 - y};
            case 270: return new float[]{y, 1 - x};
            default: return new float[]{x, y};
        }
    }

    /** Fills in display present times of earlier frames (CLOCK_MONOTONIC -> BOOTTIME). */
    private void resolvePresentTimes() {
        if (!timestamps) return;
        long offset = SystemClock.elapsedRealtimeNanos() - System.nanoTime();
        List<LiveStats.Row> pend = stats.pending();
        for (LiveStats.Row r : pend) {
            long[] t = Native.eglFrameTimes(r.frameId);
            if (t == null) {
                stats.resolved(r);
                continue;
            }
            // 2 latch, 4 last composition start, 6 display present; -2 means not known yet, <= -3 the query failed
            // (frames not yet composed fail on some drivers): wait up to a second before giving up.
            boolean young = SystemClock.elapsedRealtimeNanos() - r.drawNs < 1_000_000_000L;
            if (t[6] == -2 || t[2] == -2 || t[4] == -2 || (young && (t[2] <= -3 || t[4] <= -3))) continue;
            if (t[2] <= -3) lastQueryError = t[2];
            r.presentNs = t[6] > 0 ? t[6] + offset : -1;
            r.latchNs = t[2] > 0 ? t[2] + offset : -1;
            r.compositionNs = t[4] > 0 ? t[4] + offset : -1;
            stats.resolved(r);
        }
    }

    /** Stops the frame thread (the activity is gone). Frames posted after it are dropped by its Handler. */
    void quit() {
        frameThread.quitSafely();
    }

    void release() {
        if (st != null) {
            st.release();
            st = null;
        }
    }

    private static int link(String vs, String fs) {
        int v = compile(GLES20.GL_VERTEX_SHADER, vs), f = compile(GLES20.GL_FRAGMENT_SHADER, fs);
        int p = GLES20.glCreateProgram();
        GLES20.glAttachShader(p, v);
        GLES20.glAttachShader(p, f);
        GLES20.glLinkProgram(p);
        int[] ok = new int[1];
        GLES20.glGetProgramiv(p, GLES20.GL_LINK_STATUS, ok, 0);
        if (ok[0] == 0) Log.e("holoscope.gl", "link: " + GLES20.glGetProgramInfoLog(p));
        return p;
    }

    private static int compile(int type, String src) {
        int s = GLES20.glCreateShader(type);
        GLES20.glShaderSource(s, src);
        GLES20.glCompileShader(s);
        int[] ok = new int[1];
        GLES20.glGetShaderiv(s, GLES20.GL_COMPILE_STATUS, ok, 0);
        if (ok[0] == 0) Log.e("holoscope.gl", "compile: " + GLES20.glGetShaderInfoLog(s));
        return s;
    }
}
