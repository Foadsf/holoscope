package io.github.foadsf.holoscope.ui;

import android.app.Activity;
import android.graphics.Bitmap;
import android.graphics.Matrix;
import android.graphics.Rect;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.MotionEvent;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.io.File;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import io.github.foadsf.holoscope.R;
import io.github.foadsf.holoscope.SurfaceMap;
import io.github.foadsf.holoscope.SurfaceMode;

/**
 * A Surface mode result: the colour height map with its scale bar and unit, the gate status, and Ra/Rq over a region
 * the user drags out on the map (the whole map until then). "All in focus" shows the stack's all-in-focus image.
 * Extra "run": the run id; reads surface_&lt;run&gt;.bin and photo_&lt;run&gt;_aif.png from the app's files folder.
 */
public final class SurfaceActivity extends Activity {
    private final ExecutorService io = Executors.newSingleThreadExecutor();
    private final Handler ui = new Handler(Looper.getMainLooper());
    private SurfaceMap map;
    private int stride;
    private ImageView image;
    private TextView readout;
    private Bitmap shown;
    private boolean aifShown;
    private float downX, downY;
    private String run;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        run = getIntent().getStringExtra("run");
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Style.BG);
        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        LinearLayout bar = new LinearLayout(this);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        ImageView back = new ImageView(this);
        back.setImageResource(R.drawable.ic_back);
        back.setScaleType(ImageView.ScaleType.CENTER);
        back.setContentDescription(getString(R.string.gallery_back_desc));
        back.setBackground(Style.pressable(this, 0x00000000, 24));
        back.setOnClickListener(v -> finish());
        int t = Style.dp(this, Style.TOUCH_DP);
        bar.addView(back, new LinearLayout.LayoutParams(t, t));
        TextView title = new TextView(this);
        Style.text(title, Style.TEXT_TITLE_SP, Style.TEXT);
        title.setText(getString(R.string.surface_title, run));
        bar.addView(title, new LinearLayout.LayoutParams(0, -2, 1));
        Chip aif = new Chip(this, getString(R.string.surface_aif), true);
        aif.setOnClickListener(v -> {
            aifShown = !aifShown;
            aif.setOn(aifShown);
            show();
        });
        bar.addView(aif);
        col.addView(bar);
        TextView gate = new TextView(this);
        Style.text(gate, Style.TEXT_CAPTION_SP, Style.ACCENT);
        gate.setText(SurfaceMode.GATE_NOTE);
        int p = Style.dp(this, 8);
        gate.setPadding(2 * p, 0, 2 * p, p);
        col.addView(gate);
        image = new ImageView(this);
        image.setScaleType(ImageView.ScaleType.FIT_CENTER);
        image.setContentDescription(getString(R.string.surface_map_desc));
        image.setOnTouchListener((v, e) -> {
            boolean used = pick(e);
            if (e.getAction() == MotionEvent.ACTION_UP) v.performClick();  // accessibility: a drag ends in a click
            return used;
        });
        col.addView(image, new LinearLayout.LayoutParams(-1, 0, 1));
        readout = new TextView(this);
        Style.text(readout, Style.TEXT_LABEL_SP, Style.TEXT);
        readout.setPadding(2 * p, p, 2 * p, 2 * p);
        readout.setText(R.string.surface_pick_hint);
        col.addView(readout);
        root.addView(col);
        setContentView(root);
        SafeInsets.pad(root);  // edge to edge on Android 15 (#122)
        io.execute(() -> {
            try {
                Object[] o = SurfaceMode.load(new File(GalleryActivity.dir(this), "surface_" + run + ".bin"));
                SurfaceMap m = (SurfaceMap) o[0];
                int s = (Integer) o[1];
                ui.post(() -> {
                    map = m;
                    stride = s;
                    region(null);
                });
            } catch (Exception ex) {
                ui.post(() -> readout.setText(getString(R.string.surface_unreadable, ex.getMessage())));
            }
        });
    }

    /** Ra/Rq over cells r (null: the whole map), redrawn into the map. */
    private void region(Rect r) {
        if (map == null) return;
        Rect c = r == null ? new Rect(0, 0, map.gw, map.gh) : r;
        SurfaceMap.Roughness q = map.roughness(c.left, c.top, c.right, c.bottom);
        Bitmap bm = SurfaceMode.render(map, stride, q, r);
        if (shown != null && shown != bm && !aifShown) shown.recycle();
        shown = bm;
        readout.setText(String.format(Locale.US, "%s: Ra %s, Rq %s over %d of %d cells with a depth (%s)",
                r == null ? getString(R.string.surface_whole) : getString(R.string.surface_region),
                fmt(q.ra), fmt(q.rq), q.cells, q.total, map.calibrated ? "≈, from the lens's reported focus, not verified" : "relative"));
        show();
    }

    private String fmt(double v) {
        return SurfaceMode.fmt(v, map.calibrated);
    }

    private void show() {
        if (!aifShown) {
            image.setImageBitmap(shown);
            return;
        }
        File f = new File(GalleryActivity.dir(this), "photo_" + run + "_aif.png");
        int px = Math.max(getResources().getDisplayMetrics().widthPixels, getResources().getDisplayMetrics().heightPixels);
        io.execute(() -> {
            Bitmap bm = GalleryActivity.thumbnail(this, f, px);
            ui.post(() -> {
                if (aifShown) image.setImageBitmap(bm);
            });
        });
    }

    /** Drag on the map: the box from touch-down to touch-up, in cells. */
    private boolean pick(MotionEvent e) {
        if (map == null || aifShown || image.getDrawable() == null) return false;
        if (e.getAction() == MotionEvent.ACTION_DOWN) {
            downX = e.getX();
            downY = e.getY();
            return true;
        }
        if (e.getAction() != MotionEvent.ACTION_UP) return true;
        Matrix inv = new Matrix();
        if (!image.getImageMatrix().invert(inv)) return true;  // AN-13: a degenerate matrix maps to a wrong cell
        // box; leave the whole-map view rather than computing one from it (live rubber-band drawing is issue #129)
        float[] pt = {downX, downY, e.getX(), e.getY()};
        inv.mapPoints(pt);
        int k = SurfaceMode.cellPx(map, stride);
        int x0 = (int) Math.floor(Math.min(pt[0], pt[2]) / k), x1 = (int) Math.ceil(Math.max(pt[0], pt[2]) / k);
        int y0 = (int) Math.floor(Math.min(pt[1], pt[3]) / k), y1 = (int) Math.ceil(Math.max(pt[1], pt[3]) / k);
        x0 = Math.max(0, x0);
        y0 = Math.max(0, y0);
        x1 = Math.min(map.gw, x1);
        y1 = Math.min(map.gh, y1);
        // a tap (or a box under 3 x 3 cells) goes back to the whole map
        region(x1 - x0 < 3 || y1 - y0 < 3 ? null : new Rect(x0, y0, x1, y1));
        return true;
    }

    @Override
    protected void onDestroy() {
        io.shutdownNow();
        super.onDestroy();
    }
}
