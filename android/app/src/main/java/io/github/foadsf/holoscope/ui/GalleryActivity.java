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
 * The captures of this app (photo_*.png / .jpg and super-res results sr_*.png in its files folder), newest first, as a
 * grid of thumbnails; a tap opens one full screen with pinch zoom. A super-res result opens with a switch to its
 * comparison, the same view from one frame upscaled 2x (sr_*_single.png), at the same zoom and position. Read-only:
 * nothing is deleted or shared from here.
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
            if (n.startsWith("photo_") && (n.endsWith(".png") || n.endsWith(".jpg"))) out.add(f);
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
        TextView title = new TextView(this);
        Style.text(title, Style.TEXT_TITLE_SP, Style.TEXT);
        bar.addView(title);
        bar.setPadding(Style.dp(this, 4), Style.dp(this, 4), 0, Style.dp(this, 4));
        col.addView(bar);
        files = captures(dir(this));
        title.setText(getString(R.string.gallery_title) + " · " + files.size());
        if (files.isEmpty()) {
            TextView empty = new TextView(this);
            Style.text(empty, Style.TEXT_LABEL_SP, Style.TEXT_DIM);
            empty.setText(R.string.gallery_empty);
            empty.setGravity(Gravity.CENTER);
            col.addView(empty, new LinearLayout.LayoutParams(-1, -1));
        } else {
            GridView grid = new GridView(this);
            grid.setNumColumns(GridView.AUTO_FIT);
            grid.setColumnWidth(Style.dp(this, 112));
            grid.setStretchMode(GridView.STRETCH_COLUMN_WIDTH);
            int g = Style.dp(this, 4);
            grid.setHorizontalSpacing(g);
            grid.setVerticalSpacing(g);
            grid.setPadding(g, g, g, g);
            grid.setContentDescription(getString(R.string.gallery_grid_desc, files.size()));
            grid.setAdapter(new Adapter());
            grid.setOnItemClickListener((p, v, pos, id) -> open(files.get(pos)));
            col.addView(grid, new LinearLayout.LayoutParams(-1, -1));
        }
        root.addView(col);
        setContentView(root);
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
        File other = comparison(f);
        if (other != null) {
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
                if (pics[0] == null || pics[1] == null) return;
                single[0] = !single[0];
                iv.swapBitmap(pics[single[0] ? 1 : 0]);
                swap.setText(single[0] ? R.string.gallery_show_superres : R.string.gallery_show_single);
                swap.setContentDescription(getString(single[0] ? R.string.gallery_show_superres_desc
                        : R.string.gallery_show_single_desc));
                name.setText(getString(single[0] ? R.string.gallery_single : R.string.gallery_superres) + "  ·  "
                        + f.getName());
            });
            io.execute(() -> {
                Bitmap a = thumbnail(this, f, px), c = thumbnail(this, other, px);
                ui.post(() -> {
                    pics[0] = a;
                    pics[1] = c;
                    iv.setImageBitmap(a);
                });
            });
            return;
        }
        io.execute(() -> {
            Bitmap bm = thumbnail(this, f, px);
            ui.post(() -> iv.setImageBitmap(bm));
        });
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

        /** Shows another picture of the same size at the current zoom and position. */
        void swapBitmap(Bitmap bm) {
            super.setImageBitmap(bm);
            setImageMatrix(m);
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
