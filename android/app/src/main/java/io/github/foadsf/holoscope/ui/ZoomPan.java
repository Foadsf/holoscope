package io.github.foadsf.holoscope.ui;

/**
 * The gallery viewer's pan and zoom, as {@link GalleryActivity.ZoomImageView} does it today: the picture moves
 * wherever the finger takes it, and a pan step is measured from the last grip of the first finger.
 */
final class ZoomPan {
    private float lastX, lastY;

    /**
     * The shift (dx, dy) that keeps the picture, shown at (l, t)-(r, b), on a w × h view. Today: none.
     */
    static float[] clamp(float l, float t, float r, float b, float w, float h) {
        return new float[]{0, 0};
    }

    /** The first finger goes down at (x, y). */
    void down(float x, float y) {
        lastX = x;
        lastY = y;
    }

    /** A finger went up or down while another stays: the pan goes on from the finger at (x, y). Today: ignored. */
    void regrip(float x, float y) {
    }

    /** The one finger left moved to (x, y): the pan step since the last grip. */
    float[] move(float x, float y) {
        float[] d = {x - lastX, y - lastY};
        lastX = x;
        lastY = y;
        return d;
    }
}