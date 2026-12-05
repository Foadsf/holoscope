package io.github.foadsf.holoscope.ui;

import android.app.Activity;
import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Matrix;
import android.graphics.RectF;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.LruCache;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.ScaleGestureDetector;
import android.view.View;
import android.view.ViewGroup;
import android.widget.BaseAdapter;
import android.widget.FrameLayout;
import android.widget.GridView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.io.File;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import io.github.foadsf.holoscope.R;

/**
 * The captures of this app (photo_*.png / .jpg in its files folder), newest first, as a grid of thumbnails; a tap
 * opens one full screen with pinch zoom. Read-only: nothing is deleted or shared from here.
 */
public final class GalleryActivity extends Activity {
    private final ExecutorService io = Executors.newSingleThreadExecutor();
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final LruCache<String, Bitmap> thumbs = new LruCache<String, Bitmap>(24 * 1024 * 1024) {
        @Override
        protected int sizeOf(String k, Bitmap b) {
            return b.getByteCount();
        }
    };
    private List<File> files = new ArrayList<>();
    private final List<File> all = new ArrayList<>(), user = new ArrayList<>();
    private final Adapter adapter = new Adapter();
    private TextView title, empty;
    private GridView grid;
    private Chip showTest;
    private FrameLayout root;
    private View viewer;
    private OrientationFollower orientation;

    /** Captures in a folder, newest first. */
    public static List<File> captures(File dir) {
        List<File> out = new ArrayList<>();
        File[] all = dir == null ? null : dir.listFiles();
        if (all == null) return out;
        for (File f : all) {
            String n = f.getName();
            // photos, and Stitch mosaics (stitch_RUN.png)
            if ((n.startsWith("photo_") || n.startsWith("stitch_")) && (n.endsWith(".png") || n.endsWith(".jpg"))) out.add(f);
        }
        Collections.sort(out, (a, b) -> Long.compare(b.lastModified(), a.lastModified()));
        return out;
    }

    /**
     * Thumbnail of about {@code px} pixels on its short side (subsampled decode), turned upright in the device's
     * natural frame. Photos are stored as the sensor delivers them (raw buffer, as the scale work expects), so the
     * picture is turned by the sensor orientation of the camera that took it, the turn the live preview uses at the
     * natural orientation (G-UX-12).
     */
    public static Bitmap thumbnail(Context c, File f, int px) {
        BitmapFactory.Options o = new BitmapFactory.Options();
        o.inJustDecodeBounds = true;
        BitmapFactory.decodeFile(f.getPath(), o);
        int s = 1;
        while (Math.min(o.outWidth, o.outHeight) / (s * 2) >= px) s *= 2;
        o = new BitmapFactory.Options();
        o.inSampleSize = s;
        Bitmap bm = BitmapFactory.decodeFile(f.getPath(), o);
        int turn = bm == null ? 0 : PhotoOrientation.naturalTurn(c, f);
        if (turn == 0) return bm;
        Matrix m = new Matrix();
        m.postRotate(turn);
        Bitmap r = Bitmap.createBitmap(bm, 0, 0, bm.getWidth(), bm.getHeight(), m, true);
        if (r != bm) bm.recycle();
        return r;
    }

    static File dir(Context c) {
        File d = c.getExternalFilesDir(null);
        return d != null ? d : c.getFilesDir();
    }

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        orientation = new OrientationFollower(this);
        orientation.restore();
        root = new FrameLayout(this);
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
        title = new TextView(this);
        Style.text(title, Style.TEXT_TITLE_SP, Style.TEXT);
        bar.addView(title, new LinearLayout.LayoutParams(0, -2, 1f));
        // user captures (the shutter) by default; automated ones (intents, bench scripts) behind this toggle
        long tc = android.os.SystemClock.elapsedRealtime();
        for (Entry e : classify(dir(this), captures(dir(this)))) {
            all.add(e.file);
            if (e.user) user.add(e.file);
        }
        android.util.Log.i("holoscope.gallery", all.size() + " captures, " + user.size() + " user, classified in "
                + (android.os.SystemClock.elapsedRealtime() - tc) + " ms");
        int nTest = all.size() - user.size();
        showTest = new Chip(this, getString(R.string.gallery_show_test, nTest), true);
        showTest.setOnClickListener(v -> {
            showTest.setOn(!showTest.isOn());
            refresh();
        });
        showTest.setVisibility(nTest > 0 ? View.VISIBLE : View.GONE);
        LinearLayout.LayoutParams slp = new LinearLayout.LayoutParams(-2, -2);
        slp.rightMargin = Style.dp(this, 8);
        bar.addView(showTest, slp);
        bar.setPadding(Style.dp(this, 4), Style.dp(this, 4), 0, Style.dp(this, 4));
        col.addView(bar);
        empty = new TextView(this);
        Style.text(empty, Style.TEXT_LABEL_SP, Style.TEXT_DIM);
        empty.setGravity(Gravity.CENTER);
        int ep = Style.dp(this, 24);
        empty.setPadding(ep, ep, ep, ep);
        col.addView(empty, new LinearLayout.LayoutParams(-1, -1));
        grid = new GridView(this);
        grid.setNumColumns(GridView.AUTO_FIT);
        grid.setColumnWidth(Style.dp(this, 112));
        grid.setStretchMode(GridView.STRETCH_COLUMN_WIDTH);
        int g = Style.dp(this, 4);
        grid.setHorizontalSpacing(g);
        grid.setVerticalSpacing(g);
        grid.setPadding(g, g, g, g);
        grid.setAdapter(adapter);
        grid.setOnItemClickListener((p, v, pos, id) -> open(files.get(pos)));
        col.addView(grid, new LinearLayout.LayoutParams(-1, -1));
        root.addView(col);
        setContentView(root);
        refresh();
    }

    /** Shows the user captures, or all of them with the toggle on. Nothing is deleted either way. */
    private void refresh() {
        files = showTest.isOn() ? all : user;
        title.setText(getString(R.string.gallery_title) + " · " + files.size());
        boolean none = files.isEmpty();
        empty.setVisibility(none ? View.VISIBLE : View.GONE);
        grid.setVisibility(none ? View.GONE : View.VISIBLE);
        empty.setText(all.isEmpty() ? R.string.gallery_empty : R.string.gallery_empty_user);
        grid.setContentDescription(getString(R.string.gallery_grid_desc, files.size()));
        adapter.notifyDataSetChanged();
    }

    /** A capture and whether the user took it (CaptureSource). */
    public static final class Entry {
        public final File file;
        public final boolean user;

        Entry(File file, boolean user) {
            this.file = file;
            this.user = user;
        }
    }

    /**
     * Who took each capture: the "source" in the image's holoscope metadata, else in its run's report
     * (report_RUN.json, the longest run id its name gives), else the shutter's name pattern (CaptureSource).
     */
    public static List<Entry> classify(File dir, List<File> files) {
        java.util.Map<String, String> reports = new java.util.HashMap<>();
        List<Entry> out = new ArrayList<>();
        for (File f : files) {
            String img = null;
            if (f.getName().endsWith(".png")) {
                try {
                    String meta = PhotoOrientation.pngText(f, "holoscope");
                    if (meta != null) img = new org.json.JSONObject(meta).optString("source", null);
                } catch (Exception ignored) {
                    // unreadable metadata: the report decides
                }
            }
            String rep = null;
            if (img == null) {
                for (String run : CaptureSource.runCandidates(f.getName())) {
                    if (reports.containsKey(run)) {
                        rep = reports.get(run);
                        break;
                    }
                    File r = new File(dir, "report_" + run + ".json");
                    if (!r.isFile()) continue;
                    rep = reportSource(r);
                    reports.put(run, rep);
                    break;
                }
            }
            out.add(new Entry(f, CaptureSource.isUser(f.getName(), img, rep)));
        }
        return out;
    }

    /** The report's "source", or null when it has none or cannot be read. */
    static String reportSource(File r) {
        try (java.io.FileInputStream in = new java.io.FileInputStream(r)) {
            byte[] b = new byte[(int) Math.min(r.length(), 4 << 20)];
            int off = 0;
            while (off < b.length) {
                int n = in.read(b, off, b.length - off);
                if (n < 0) break;
                off += n;
            }
            return new org.json.JSONObject(new String(b, 0, off, "UTF-8")).optString("source", null);
        } catch (Exception e) {
            return null;
        }
    }

    /** The user's captures (the shutter's), newest first: what the gallery shows by default. */
    public static List<File> userCaptures(File dir) {
        List<File> out = new ArrayList<>();
        for (Entry e : classify(dir, captures(dir))) if (e.user) out.add(e.file);
        return out;
    }
    @Override
    public void onBackPressed() {
        if (viewer != null) {
            root.removeView(viewer);
            viewer = null;
            return;
        }
        super.onBackPressed();
    }

    @Override
    protected void onResume() {
        super.onResume();
        orientation.start();
    }

    @Override
    protected void onPause() {
        orientation.stop();
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        io.shutdownNow();
        super.onDestroy();
    }

    private void open(File f) {
        // a Surface height map opens in its viewer, where a region gives Ra/Rq
        String n = f.getName();
        if (n.endsWith("_height.png")) {
            String run = n.substring("photo_".length(), n.length() - "_height.png".length());
            if (new File(f.getParentFile(), "surface_" + run + ".bin").isFile()) {
                startActivity(new android.content.Intent(this, SurfaceActivity.class).putExtra("run", run));
                return;
            }
        }
        ZoomImageView iv = new ZoomImageView(this);
        iv.setContentDescription(f.getName());
        iv.setBackgroundColor(0xFF000000);
        FrameLayout box = new FrameLayout(this);
        box.addView(iv, new FrameLayout.LayoutParams(-1, -1));
        TextView name = new TextView(this);
        Style.text(name, Style.TEXT_CAPTION_SP, Style.TEXT);
        name.setBackground(Style.rounded(this, Style.SURFACE, Style.CORNER_DP));
        int p = Style.dp(this, 8);
        name.setPadding(2 * p, p, 2 * p, p);
        name.setText(f.getName() + "  ·  " + new SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US)
                .format(new Date(f.lastModified())));
        FrameLayout.LayoutParams nlp = new FrameLayout.LayoutParams(-2, -2, Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL);
        nlp.bottomMargin = Style.dp(this, 16);
        box.addView(name, nlp);
        viewer = box;
        root.addView(box, new FrameLayout.LayoutParams(-1, -1));
        int px = Math.max(getResources().getDisplayMetrics().widthPixels, getResources().getDisplayMetrics().heightPixels);
        io.execute(() -> {
            Bitmap bm = thumbnail(this, f, px);
            String dng = previewOf(f);
            ui.post(() -> {
                iv.setImageBitmap(bm);
                if (dng != null) {
                    name.setText(name.getText() + "\n" + getString(R.string.gallery_preview_of, dng));
                    iv.setContentDescription(f.getName() + ", " + getString(R.string.gallery_preview_of, dng));
                }
            });
        });
    }

    /** The DNG a rendered RAW or HDR preview shows (its PNG metadata, RawBurst.preview), or null for a photo. */
    static String previewOf(File f) {
        if (!f.getName().endsWith(".png")) return null;
        try {
            String meta = PhotoOrientation.pngText(f, "holoscope");
            if (meta == null) return null;
            org.json.JSONObject j = new org.json.JSONObject(meta);
            return "holoscope.preview/1".equals(j.optString("schema")) ? j.optString("dng", null) : null;
        } catch (Exception e) {
            return null;
        }
    }

    /**
     * Sizes a grid cell without replacing its layout params. GridView measures the first cell, marks its params
     * forceAdd and hands the view back to the adapter; new params would drop that mark, and the cell would be attached
     * without a window, so it is drawn but missing from the accessibility tree.
     */
    static void cellSize(View v, int height) {
        ViewGroup.LayoutParams lp = v.getLayoutParams();
        if (lp == null) {
            v.setLayoutParams(new GridView.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, height));
        } else if (lp.width != ViewGroup.LayoutParams.MATCH_PARENT || lp.height != height) {
            lp.width = ViewGroup.LayoutParams.MATCH_PARENT;
            lp.height = height;
            v.setLayoutParams(lp);
        }
    }

    private final class Adapter extends BaseAdapter {
        @Override
        public int getCount() {
            return files.size();
        }

        @Override
        public Object getItem(int i) {
            return files.get(i);
        }

        @Override
        public long getItemId(int i) {
            return i;
        }

        @Override
        public View getView(int i, View convert, ViewGroup parent) {
            ImageView iv = convert instanceof ImageView ? (ImageView) convert : new ImageView(GalleryActivity.this);
            int w = Style.dp(GalleryActivity.this, 112);
            cellSize(iv, w);
            iv.setScaleType(ImageView.ScaleType.CENTER_CROP);
            iv.setBackgroundColor(Style.SURFACE_HI);
            File f = files.get(i);
            iv.setContentDescription(f.getName());
            iv.setTag(f.getPath());
            Bitmap cached = thumbs.get(f.getPath());
            iv.setImageBitmap(cached);
            if (cached == null) {
                io.execute(() -> {
                    Bitmap bm = thumbnail(GalleryActivity.this, f, w);
                    if (bm == null) return;
                    ui.post(() -> {
                        thumbs.put(f.getPath(), bm);
                        if (f.getPath().equals(iv.getTag())) iv.setImageBitmap(bm);
                    });
                });
            }
            return iv;
        }
    }

    /** An ImageView that fits its picture and zooms with two fingers (1× to 8×) and pans with one. */
    static final class ZoomImageView extends ImageView {
        private final Matrix m = new Matrix();
        private final ScaleGestureDetector sg;
        private float lastX, lastY, zoom = 1f;

        ZoomImageView(Context c) {
            super(c);
            setScaleType(ScaleType.MATRIX);
            sg = new ScaleGestureDetector(c, new ScaleGestureDetector.SimpleOnScaleGestureListener() {
                @Override
                public boolean onScale(ScaleGestureDetector d) {
                    float f = Math.max(1f / zoom, Math.min(8f / zoom, d.getScaleFactor()));
                    zoom *= f;
                    m.postScale(f, f, d.getFocusX(), d.getFocusY());
                    setImageMatrix(m);
                    return true;
                }
            });
        }

        @Override
        public void setImageBitmap(Bitmap bm) {
            super.setImageBitmap(bm);
            fit();
        }

        @Override
        protected void onSizeChanged(int w, int h, int ow, int oh) {
            super.onSizeChanged(w, h, ow, oh);
            fit();
        }

        private void fit() {
            if (getDrawable() == null || getWidth() == 0) return;
            RectF src = new RectF(0, 0, getDrawable().getIntrinsicWidth(), getDrawable().getIntrinsicHeight());
            m.setRectToRect(src, new RectF(0, 0, getWidth(), getHeight()), Matrix.ScaleToFit.CENTER);
            zoom = 1f;
            setImageMatrix(m);
        }

        @Override
        public boolean onTouchEvent(MotionEvent e) {
            sg.onTouchEvent(e);
            if (e.getPointerCount() == 1 && !sg.isInProgress()) {
                if (e.getActionMasked() == MotionEvent.ACTION_DOWN) {
                    lastX = e.getX();
                    lastY = e.getY();
                } else if (e.getActionMasked() == MotionEvent.ACTION_MOVE && zoom > 1f) {
                    m.postTranslate(e.getX() - lastX, e.getY() - lastY);
                    setImageMatrix(m);
                    lastX = e.getX();
                    lastY = e.getY();
                }
            }
            return true;
        }
    }

}
