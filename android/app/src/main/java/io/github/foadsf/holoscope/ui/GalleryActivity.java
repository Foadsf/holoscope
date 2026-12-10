package io.github.foadsf.holoscope.ui;

import android.app.Activity;
import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Matrix;
import android.graphics.RectF;
import android.graphics.drawable.Drawable;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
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

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.regex.Pattern;

import io.github.foadsf.holoscope.R;
import io.github.foadsf.holoscope.Report;

/**
 * The captures of this app (photo_*.png / .jpg and super-res results sr_*.png in its files folder), newest first, as a
 * grid of thumbnails; a tap opens one full screen with pinch zoom. A super-res result opens with a switch to its
 * comparison, the same view from one frame upscaled 2x (sr_*_single.png), at the same zoom and position. Read-only:
 * nothing is deleted or shared from here.
 */
public final class GalleryActivity extends Activity {
    /** Grid thumbnails. The viewer has its own thread, so a tapped photo never waits behind the grid's queue. */
    private final ExecutorService gridIo = Executors.newFixedThreadPool(2);
    private final ExecutorService viewIo = Executors.newSingleThreadExecutor();
    /** Bumped on every open and close, so a load for a viewer that is gone is dropped. */
    private int viewerToken;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final LruCache<String, Bitmap> thumbs = new LruCache<String, Bitmap>(24 * 1024 * 1024) {
        @Override
        protected int sizeOf(String k, Bitmap b) {
            return b.getByteCount();
        }
    };
    private List<File> files = new ArrayList<>();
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
            else if (isSuperRes(n)) out.add(f);
        }
        Collections.sort(out, (a, b) -> Long.compare(b.lastModified(), a.lastModified()));
        return out;
    }

    /** A super-res result (not its single-frame comparison, nor a file still being written). */
    static boolean isSuperRes(String name) {
        return name.startsWith("sr_") && name.endsWith(".png") && !name.endsWith("_single.png");
    }

    /** The single-frame comparison of a super-res result, or null if it has none. */
    static File comparison(File f) {
        if (!isSuperRes(f.getName())) return null;
        File c = new File(f.getParentFile(), f.getName().replace(".png", "_single.png"));
        return c.isFile() ? c : null;
    }

    /** The user's own captures in a folder, newest first: what the gallery and its button show by default. */
    public static List<File> userCaptures(File dir) {
        List<File> out = new ArrayList<>();
        for (File f : captures(dir)) if (isUser(f.getName(), reportSource(f))) out.add(f);
        return out;
    }

    /** The UI shutter's photo names: photo_yyyymmdd-hhmmss.png or .jpg. */
    private static final Pattern SHUTTER_NAME = Pattern.compile("photo_\\d{8}-\\d{6}\\.(png|jpg)");

    /**
     * Whether a capture is the user's own, shown by default, or test output. Its report's "source" decides: "user" or
     * "automated". With no report, or no such field (captures from before the field), it counts as automated unless
     * its name is the UI shutter's pattern. Nothing is deleted either way.
     */
    static boolean isUser(String name, String reportSource) {
        if (Report.SOURCE_USER.equals(reportSource)) return true;
        if (Report.SOURCE_AUTOMATED.equals(reportSource)) return false;
        return SHUTTER_NAME.matcher(name).matches();
    }

    /** The run id in a capture's name: photo_&lt;run&gt;.png gives &lt;run&gt;; null without one. */
    static String runId(String name) {
        int u = name.indexOf('_'), d = name.lastIndexOf('.');
        return u < 0 || d <= u + 1 ? null : name.substring(u + 1, d);
    }

    /**
     * The capture's report: report_&lt;run&gt;.json beside it, trying the run id and then the id with its trailing
     * _parts removed, longest first, so a derived image (photo_&lt;run&gt;_hdr.png, _height.png, ...) follows the
     * run that made it. Null when there is none.
     */
    /**
     * The run of a Surface height map, photo_&lt;run&gt;_height.png; null for any other name. Only the suffix was checked,
     * so a short name such as sr_height.png threw StringIndexOutOfBoundsException (issue #104).
     */
    static String heightRun(String name) {
        final String pre = "photo_", suf = "_height.png";
        if (!name.startsWith(pre) || !name.endsWith(suf) || name.length() <= pre.length() + suf.length()) return null;
        return name.substring(pre.length(), name.length() - suf.length());
    }

    static File reportOf(File f) {
        String run = runId(f.getName());
        while (run != null && !run.isEmpty()) {
            File r = new File(f.getParentFile(), "report_" + run + ".json");
            if (r.isFile()) return r;
            int u = run.lastIndexOf('_');
            run = u > 0 ? run.substring(0, u) : null;
        }
        return null;
    }

    /** The top-level "source" of the capture's report (reportOf), or null when there is none. */
    static String reportSource(File f) {
        File r = reportOf(f);
        if (r == null || r.length() > (1 << 20)) return null;
        try (InputStream in = new FileInputStream(r)) {
            ByteArrayOutputStream b = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            for (int n; (n = in.read(buf)) > 0; ) b.write(buf, 0, n);
            JSONObject o = new JSONObject(new String(b.toByteArray(), StandardCharsets.UTF_8));
            return o.has("source") ? o.optString("source", null) : null;
        } catch (IOException | JSONException e) {
            return null;  // an unreadable report is no report
        }
    }

    /**
     * Thumbnail of about {@code px} pixels on its short side (subsampled decode), turned upright in the device's
     * natural frame. Photos are stored as the sensor delivers them (raw buffer, as the scale work expects), so the
     * picture is turned by the sensor orientation of the camera that took it, the turn the live preview uses at the
     * natural orientation (G-UX-12). Kept on disk in the app's cache, keyed by the photo's name, time, size and px,
     * so the grid does not inflate every photo again on each visit.
     */
    public static Bitmap thumbnail(Context c, File f, int px) {
        File cached = new File(new File(c.getCacheDir(), "thumbs"),
                f.getName() + "_" + f.lastModified() + "_" + f.length() + "_" + px + ".jpg");
        if (cached.isFile()) {
            Bitmap bm = BitmapFactory.decodeFile(cached.getPath());
            if (bm != null) return bm;
        }
        Bitmap bm = decodeSampled(f, sampleFor(f, px));
        if (bm == null) return null;
        int turn = PhotoOrientation.naturalTurn(c, f);
        if (turn != 0) {
            Matrix m = new Matrix();
            m.postRotate(turn);
            Bitmap r = Bitmap.createBitmap(bm, 0, 0, bm.getWidth(), bm.getHeight(), m, true);
            if (r != bm) bm.recycle();
            bm = r;
        }
        File d = cached.getParentFile();
        if (d != null && (d.isDirectory() || d.mkdirs())) {
            File tmp = new File(d, cached.getName() + ".tmp");
            try (OutputStream o = new FileOutputStream(tmp)) {
                bm.compress(Bitmap.CompressFormat.JPEG, 90, o);
            } catch (IOException e) {
                Log.w("holoscope.ui", "thumbnail cache not written: " + e);
            }
            if (!tmp.renameTo(cached)) tmp.delete();
        }
        return bm;
    }

    /** The largest power-of-two subsampling that keeps the short side at {@code px} or more. */
    static int sampleFor(File f, int px) {
        BitmapFactory.Options o = new BitmapFactory.Options();
        o.inJustDecodeBounds = true;
        BitmapFactory.decodeFile(f.getPath(), o);
        int s = 1;
        while (Math.min(o.outWidth, o.outHeight) / (s * 2) >= px) s *= 2;
        return s;
    }

    static Bitmap decodeSampled(File f, int sample) {
        BitmapFactory.Options o = new BitmapFactory.Options();
        o.inSampleSize = sample;
        return BitmapFactory.decodeFile(f.getPath(), o);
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
        bar.addView(title, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));
        bar.setPadding(Style.dp(this, 4), Style.dp(this, 4), 0, Style.dp(this, 4));
        // Test output (captures an intent started) is hidden by default; the toggle shows it. Nothing is deleted.
        // The listing + per-file report parsing run off the UI thread (AN-5: they blocked it, up to 1 MB of report
        // JSON per capture); the grid shows the empty state until the listing lands and refreshList() runs.
        gridIo.execute(() -> {
            long t0 = System.nanoTime();
            List<File> listed = captures(dir(this));
            List<File> mineList = new ArrayList<>(), testList = new ArrayList<>();
            for (File f : listed) (isUser(f.getName(), reportSource(f)) ? mineList : testList).add(f);
            Log.i("holoscope.ui", String.format(Locale.US, "gallery listed %d captures: %d user, %d test, %.0f ms",
                    listed.size(), mineList.size(), testList.size(), (System.nanoTime() - t0) / 1e6));
            ui.post(() -> {
                if (isDestroyed()) return;
                all = listed;
                mine.clear();
                mine.addAll(mineList);
                tests.clear();
                tests.addAll(testList);
                refreshList();
            });
        });
        testsToggle = new Chip(this, "", false);
        testsToggle.setOnClickListener(v -> {
            showTests = !showTests;
            refreshList();
        });
        LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        clp.rightMargin = Style.dp(this, 8);
        bar.addView(testsToggle, clp);
        col.addView(bar);
        FrameLayout body = new FrameLayout(this);
        empty = new TextView(this);
        Style.text(empty, Style.TEXT_LABEL_SP, Style.TEXT_DIM);
        empty.setGravity(Gravity.CENTER);
        int ep = Style.dp(this, 24);
        empty.setPadding(ep, ep, ep, ep);
        grid = new GridView(this);
        grid.setNumColumns(GridView.AUTO_FIT);
        grid.setColumnWidth(Style.dp(this, 112));
        grid.setStretchMode(GridView.STRETCH_COLUMN_WIDTH);
        int g = Style.dp(this, 4);
        grid.setHorizontalSpacing(g);
        grid.setVerticalSpacing(g);
        grid.setPadding(g, g, g, g);
        adapter = new Adapter();
        grid.setAdapter(adapter);
        grid.setOnItemClickListener((p, v, pos, id) -> open(files.get(pos)));
        body.addView(grid, new FrameLayout.LayoutParams(-1, -1));
        body.addView(empty, new FrameLayout.LayoutParams(-1, -1));
        col.addView(body, new LinearLayout.LayoutParams(-1, -1));
        refreshList();
        root.addView(col);
        setContentView(root);
        SafeInsets.pad(root);  // edge to edge on Android 15 (#122)
    }

    private TextView title, empty;
    private GridView grid;
    private Adapter adapter;
    private Chip testsToggle;
    /** Every capture, the user's own and the test output, each newest first. */
    private List<File> all = new ArrayList<>();
    private final List<File> mine = new ArrayList<>(), tests = new ArrayList<>();
    private boolean showTests;

    /** Shows the user's captures, or all of them while the toggle is on, with the title, toggle and empty text. */
    private void refreshList() {
        files = showTests ? all : mine;
        testsToggle.setVisibility(tests.isEmpty() ? View.GONE : View.VISIBLE);  // set here, not in onCreate: the
        // listing lands after onCreate now (AN-5), and the toggle must appear when test captures arrive
        title.setText(getString(R.string.gallery_title) + " · " + files.size());
        String t = getString(showTests ? R.string.gallery_hide_tests : R.string.gallery_show_tests, tests.size());
        testsToggle.setText(t);
        testsToggle.setDescName(t);  // the action it takes, as its label says
        testsToggle.setBadge(showTests);  // amber while the test captures are shown
        grid.setContentDescription(getString(R.string.gallery_grid_desc, files.size()));
        grid.setVisibility(files.isEmpty() ? View.GONE : View.VISIBLE);
        empty.setVisibility(files.isEmpty() ? View.VISIBLE : View.GONE);
        empty.setText(tests.isEmpty() ? R.string.gallery_empty : R.string.gallery_empty_mine);
        adapter.notifyDataSetChanged();
    }

    @Override
    public void onBackPressed() {
        if (viewer != null) {
            viewerToken++;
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
        gridIo.shutdownNow();
        viewIo.shutdownNow();
        super.onDestroy();
    }

    /** Preview subsampling: a 4032 x 3024 photo shows at 1008 x 756 first, then at full size for zoom. */
    static final int PREVIEW_SAMPLE = 4;

    /**
     * Opens a photo full screen at once: the grid's thumbnail if it is in memory, then a subsampled preview, then the
     * full picture for zoom, each turned upright by the view's matrix (no rotated copy). Until the first of them shows,
     * the viewer says it is opening the photo; if the photo cannot be decoded, it says so.
     */
    private void open(File f) {
        // a Surface height map opens in its viewer, where a region gives Ra/Rq
        String n = f.getName();
        String run = heightRun(n);
        if (run != null) {
            if (new File(f.getParentFile(), "surface_" + run + ".bin").isFile()) {
                startActivity(new android.content.Intent(this, SurfaceActivity.class).putExtra("run", run));
                return;
            }
        }
        final int token = ++viewerToken;
        final long t0 = System.nanoTime();
        Log.i("holoscope.ui", "gallery open " + f.getName());
        ZoomImageView iv = new ZoomImageView(this);
        iv.setContentDescription(f.getName());
        FrameLayout box = new FrameLayout(this);
        box.setBackgroundColor(Style.BG);
        box.addView(iv, new FrameLayout.LayoutParams(-1, -1));
        TextView state = new TextView(this);
        Style.text(state, Style.TEXT_LABEL_SP, Style.TEXT_DIM);
        state.setText(R.string.gallery_opening);
        state.setGravity(Gravity.CENTER);
        int sp = Style.dp(this, 24);
        state.setPadding(sp, sp, sp, sp);
        box.addView(state, new FrameLayout.LayoutParams(-2, -2, Gravity.CENTER));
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
        File other = comparison(f);
        if (other != null) addCompare(box, iv, name, f, other, token, p);
        Bitmap grid = thumbs.get(f.getPath());
        if (grid != null) {  // already upright
            iv.show(grid, 0, false);
            state.setVisibility(View.GONE);
            shown(f, "thumbnail", t0);
        }
        viewIo.execute(() -> {
            if (token != viewerToken) return;
            String dng = previewOf(f);  // a RAW or HDR preview says which DNG it shows
            if (dng != null) ui.post(() -> {
                if (token != viewerToken) return;
                name.setText(name.getText() + "\n" + getString(R.string.gallery_preview_of, dng));
                iv.setContentDescription(f.getName() + ", " + getString(R.string.gallery_preview_of, dng));
            });
            int turn = PhotoOrientation.naturalTurn(this, f);
            Bitmap preview;
            try {
                preview = decodeSampled(f, PREVIEW_SAMPLE);
            } catch (Throwable e) {  // OutOfMemoryError included: the viewer must say so, not stay blank
                preview = null;
                Log.w("holoscope.ui", "gallery preview failed: " + e);
            }
            final Bitmap pv = preview;
            ui.post(() -> {
                if (token != viewerToken) return;
                if (pv == null) {
                    if (grid == null) {
                        state.setText(getString(R.string.gallery_open_failed, f.getName()));
                        state.setTextColor(Style.TEXT);
                    }
                    return;
                }
                iv.show(pv, turn, grid != null);
                state.setVisibility(View.GONE);
                shown(f, "preview", t0);
            });
            if (pv == null || token != viewerToken) return;
            Bitmap full;
            try {
                full = decodeSampled(f, 1);
            } catch (Throwable e) {  // too large for this phone's memory: the preview stays
                full = null;
                Log.w("holoscope.ui", "gallery full size failed: " + e);
            }
            final Bitmap fl = full;
            if (fl == null) return;
            ui.post(() -> {
                if (token != viewerToken) return;
                iv.show(fl, turn, true);
                shown(f, "full", t0);
            });
        });
    }

    /**
     * A super-res result's switch to its single-frame comparison (and back) at the same zoom and position; each picture
     * is decoded at full size once, on the viewer's thread.
     */
    private void addCompare(FrameLayout box, ZoomImageView iv, TextView name, File f, File other, int token, int p) {
        name.setText(getString(R.string.gallery_superres) + "  ·  " + name.getText());
        TextView swap = new TextView(this);
        Style.text(swap, Style.TEXT_LABEL_SP, Style.TEXT);
        swap.setBackground(Style.pressable(this, Style.SURFACE, Style.CORNER_DP));
        swap.setPadding(2 * p, p, 2 * p, p);
        swap.setMinHeight(Style.dp(this, Style.TOUCH_DP));
        swap.setGravity(Gravity.CENTER);
        swap.setText(R.string.gallery_show_single);
        swap.setContentDescription(getString(R.string.gallery_show_single_desc));
        FrameLayout.LayoutParams slp = new FrameLayout.LayoutParams(-2, -2, Gravity.TOP | Gravity.END);
        slp.topMargin = Style.dp(this, 16);
        slp.rightMargin = Style.dp(this, 16);
        box.addView(swap, slp);
        final Bitmap[] pics = new Bitmap[2];
        final boolean[] single = {false};
        swap.setOnClickListener(v -> {
            final boolean toSingle = !single[0];
            final int k = toSingle ? 1 : 0;
            viewIo.execute(() -> {
                if (token != viewerToken) return;
                if (pics[k] == null) {
                    try {
                        pics[k] = decodeSampled(toSingle ? other : f, 1);
                    } catch (Throwable e) {  // OutOfMemoryError included: the switch then does nothing
                        Log.w("holoscope.ui", "gallery comparison failed: " + e);
                    }
                }
                final Bitmap bm = pics[k];
                final int turn = PhotoOrientation.naturalTurn(this, f);
                ui.post(() -> {
                    if (token != viewerToken || bm == null) return;
                    single[0] = toSingle;
                    iv.show(bm, turn, true);
                    swap.setText(toSingle ? R.string.gallery_show_superres : R.string.gallery_show_single);
                    swap.setContentDescription(getString(toSingle ? R.string.gallery_show_superres_desc
                            : R.string.gallery_show_single_desc));
                    name.setText(getString(toSingle ? R.string.gallery_single : R.string.gallery_superres) + "  ·  "
                            + f.getName());
                });
            });
        });
    }

    private static void shown(File f, String what, long t0) {
        Log.i("holoscope.ui", String.format(Locale.US, "gallery shown %s %s %.0f ms", what, f.getName(),
                (System.nanoTime() - t0) / 1e6));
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
                gridIo.execute(() -> {
                    if (!f.getPath().equals(iv.getTag())) return;  // the cell scrolled on to another photo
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

    /**
     * An ImageView that fits its picture, turned by its matrix (no rotated copy), and zooms with two fingers (1× to
     * 8×) and pans with one. A sharper copy of the same picture replaces the shown one without moving the view.
     */
    static final class ZoomImageView extends ImageView {
        private final Matrix m = new Matrix();
        private final ScaleGestureDetector sg;
        private final ZoomPan pan = new ZoomPan();
        private float zoom = 1f;
        private int turn;

        ZoomImageView(Context c) {
            super(c);
            setScaleType(ScaleType.MATRIX);
            sg = new ScaleGestureDetector(c, new ScaleGestureDetector.SimpleOnScaleGestureListener() {
                @Override
                public boolean onScale(ScaleGestureDetector d) {
                    float f = Math.max(1f / zoom, Math.min(8f / zoom, d.getScaleFactor()));
                    zoom *= f;
                    m.postScale(f, f, d.getFocusX(), d.getFocusY());
                    keepOnView();
                    return true;
                }
            });
        }

        /**
         * Shows {@code bm} turned by {@code turnDeg}. With {@code keep}, the view stays where it is: the new picture
         * is the same one at another resolution, so the matrix is rescaled by the ratio of their widths.
         */
        void show(Bitmap bm, int turnDeg, boolean keep) {
            Drawable old = getDrawable();
            int oldW = old == null ? 0 : old.getIntrinsicWidth();
            boolean sameTurn = turnDeg == turn;
            turn = turnDeg;
            super.setImageBitmap(bm);
            if (keep && oldW > 0 && sameTurn && getWidth() > 0) {
                float k = (float) oldW / getDrawable().getIntrinsicWidth();  // both in the drawables' own units
                m.preScale(k, k);
                setImageMatrix(m);
            } else {
                fit();
            }
        }

        @Override
        protected void onSizeChanged(int w, int h, int ow, int oh) {
            super.onSizeChanged(w, h, ow, oh);
            fit();
        }

        private void fit() {
            if (getDrawable() == null || getWidth() == 0) return;
            m.reset();
            m.postRotate(turn);
            RectF r = new RectF(0, 0, getDrawable().getIntrinsicWidth(), getDrawable().getIntrinsicHeight());
            m.mapRect(r);
            m.postTranslate(-r.left, -r.top);
            Matrix fit = new Matrix();
            fit.setRectToRect(new RectF(0, 0, r.width(), r.height()), new RectF(0, 0, getWidth(), getHeight()),
                    Matrix.ScaleToFit.CENTER);
            m.postConcat(fit);
            zoom = 1f;
            setImageMatrix(m);
        }
        private final RectF shown = new RectF();

        /** Keeps the picture on the view (issue #128): centred where it fits, no gap at an edge where it does not. */
        private void keepOnView() {
            Drawable dr = getDrawable();
            if (dr != null) {
                shown.set(0, 0, dr.getIntrinsicWidth(), dr.getIntrinsicHeight());
                m.mapRect(shown);
                float[] s = ZoomPan.clamp(shown.left, shown.top, shown.right, shown.bottom, getWidth(), getHeight());
                m.postTranslate(s[0], s[1]);
            }
            setImageMatrix(m);
        }

        @Override
        public boolean onTouchEvent(MotionEvent e) {
            sg.onTouchEvent(e);
            int a = e.getActionMasked();
            boolean lastTwo = a == MotionEvent.ACTION_POINTER_UP && e.getPointerCount() == 2;
            if (lastTwo) {
                int stays = e.getActionIndex() == 0 ? 1 : 0;  // the pan goes on from the finger still down
                pan.regrip(e.getX(stays), e.getY(stays));
            }
            if ((lastTwo || a == MotionEvent.ACTION_UP) && getDrawable() != null) {
                // the view's state when a finger lifts, for the emulator's pinch check (issue #128)
                shown.set(0, 0, getDrawable().getIntrinsicWidth(), getDrawable().getIntrinsicHeight());
                m.mapRect(shown);
                Log.i("holoscope.ui", String.format(Locale.US, "gallery view event=%s zoom=%.3f image=%.1f,%.1f,%.1f,"
                        + "%.1f view=%d,%d", lastTwo ? "pointer_up" : "up", zoom, shown.left, shown.top, shown.right,
                        shown.bottom, getWidth(), getHeight()));
            }
            if (e.getPointerCount() == 1 && !sg.isInProgress()) {
                if (e.getActionMasked() == MotionEvent.ACTION_DOWN) {
                    pan.down(e.getX(), e.getY());
                } else if (e.getActionMasked() == MotionEvent.ACTION_MOVE && zoom > 1f) {
                    float[] d = pan.move(e.getX(), e.getY());
                    m.postTranslate(d[0], d[1]);
                    keepOnView();
                }
            }
            return true;
        }
    }

}
