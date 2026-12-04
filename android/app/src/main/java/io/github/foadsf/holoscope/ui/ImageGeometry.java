package io.github.foadsf.holoscope.ui;

/**
 * Where the letterboxed preview sits on screen and how a screen point maps to the preview buffer, matching
 * PreviewRenderer: the buffer (sensor orientation) turns by {@code rotation} degrees clockwise to be upright and is
 * fitted whole inside the view. Pure arithmetic, unit-tested.
 */
public final class ImageGeometry {
    public final int bufW, bufH, rotation;
    /** Displayed image rectangle in view pixels. */
    public final float left, top, width, height;

    public ImageGeometry(int viewW, int viewH, int bufW, int bufH, int rotation) {
        this.bufW = bufW;
        this.bufH = bufH;
        this.rotation = ((rotation % 360) + 360) % 360;
        boolean swap = this.rotation % 180 != 0;
        float bw = swap ? bufH : bufW, bh = swap ? bufW : bufH;
        float s = Math.min(viewW / bw, viewH / bh);
        width = bw * s;
        height = bh * s;
        left = (viewW - width) / 2f;
        top = (viewH - height) / 2f;
    }

    /** View pixels per preview-buffer pixel. */
    public float scale() {
        return width / (rotation % 180 != 0 ? bufH : bufW);
    }

    public boolean contains(float x, float y) {
        return x >= left && x <= left + width && y >= top && y <= top + height;
    }

    /**
     * A point on screen as normalised preview-buffer coordinates {bx, by} in [0, 1] (x along the buffer width, y down
     * the buffer), the inverse of the renderer's rotation.
     */
    public float[] toBuffer(float x, float y) {
        float u = clamp((x - left) / width), v = clamp((y - top) / height);  // displayed image, y down
        return displayToBuffer(u, v, rotation);
    }

    /** Normalised buffer point back to view pixels. */
    public float[] toView(float bx, float by) {
        float[] uv = bufferToDisplay(bx, by, rotation);
        return new float[]{left + uv[0] * width, top + uv[1] * height};
    }

    static float[] displayToBuffer(float u, float v, int rotation) {
        switch (rotation) {
            case 90: return new float[]{v, 1 - u};
            case 180: return new float[]{1 - u, 1 - v};
            case 270: return new float[]{1 - v, u};
            default: return new float[]{u, v};
        }
    }

    static float[] bufferToDisplay(float bx, float by, int rotation) {
        switch (rotation) {
            case 90: return new float[]{1 - by, bx};
            case 180: return new float[]{1 - bx, 1 - by};
            case 270: return new float[]{by, 1 - bx};
            default: return new float[]{bx, by};
        }
    }

    private static float clamp(float f) {
        return Math.max(0f, Math.min(1f, f));
    }
}
