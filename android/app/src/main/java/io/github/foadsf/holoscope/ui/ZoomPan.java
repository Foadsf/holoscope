package io.github.foadsf.holoscope.ui;

/**
 * The gallery viewer's pan and zoom (issue #128): the picture stays on the view, and a pan step is measured from the
 * finger that is still down.
 */
final class ZoomPan {
    private float lastX, lastY;

    /**
     * The shift (dx, dy) that keeps the picture, shown at (l, t)-(r, b), on a w × h view: on an axis where it is no
     * longer than the view it is centred; where it is longer, no gap is left at either edge.
     */
    static float[] clamp(float l, float t, float r, float b, float w, float h) {
        return new float[]{axis(l, r, w), axis(t, b, h)};
    }

    private static float axis(float lo, float hi, float size) {
        float len = hi - lo;
        if (len <= size) return (size - len) / 2 - lo;
        if (lo > 0) return -lo;
        if (hi < size) return size - hi;
        return 0;
    }

    /** The first finger goes down at (x, y). */
    void down(float x, float y) {
        lastX = x;
        lastY = y;
    }

    /** A finger went up while another stays: the pan goes on from the finger at (x, y), with no jump. */
    void regrip(float x, float y) {
        lastX = x;
        lastY = y;
    }

    /** The one finger left moved to (x, y): the pan step since the last grip. */
    float[] move(float x, float y) {
        float[] d = {x - lastX, y - lastY};
        lastX = x;
        lastY = y;
        return d;
    }
}