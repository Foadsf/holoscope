package io.github.foadsf.holoscope.ui;

/**
 * What Photo mode's shutter saves: a photo from the photo stream, a RAW burst merged into one DNG (noise reduction,
 * the merge of #7 on the GPU where it can run), or an exposure bracket merged into one HDR DNG. RAW and HDR run the
 * capture engine's raw_burst with these settings and add a rendered preview photo for the gallery. Pure.
 */
public final class PhotoFormat {
    public static final int PHOTO = 0, RAW = 1, HDR = 2;
    /** Not a format: the format row's Sharpen chip (FormatListener.onPhotoFormat). */
    public static final int TOGGLE_SHARPEN = -1;
    /** What Photo saves when nothing was chosen: RAW (the merge, sharpened against the measured lens blur). */
    public static final int DEFAULT = RAW;
    /** Frames of a RAW burst (one merge). */
    public static final int RAW_FRAMES = 8;
    /**
     * Exposures of the HDR bracket, EV from the held auto exposure (ISO kept); 0 EV is the merge's reference. The
     * bracket goes down from the held exposure: highlights gain 4 stops, and no frame is longer than the live view's.
     * Longer frames are not applied by every camera in a burst (the SM-N950F's rear camera gives 33.3 ms for an 80 ms
     * request, docs/evidence/RAW-UI).
     */
    public static final String HDR_EV = "-4,-2,0";

    private PhotoFormat() {
    }

    public static int clamp(int f) {
        return f == RAW || f == HDR ? f : PHOTO;
    }

    /** The format the shutter uses: RAW and HDR only where the camera captures RAW. */
    public static int effective(int chosen, boolean rawAvailable) {
        return rawAvailable ? clamp(chosen) : PHOTO;
    }

    /**
     * raw_burst extras (key, value, ...; values as strings, read by CaptureActions.num/bool/list) for a RAW or HDR
     * shot: one merge with alignment, no per-frame DNGs, the merged DNG and its preview. Null for PHOTO.
     */
    public static String[] extras(int format) {
        switch (format) {
            case RAW:
                return new String[]{"frames", String.valueOf(RAW_FRAMES), "dng", "false", "merge", "true",
                        "align", "true", "preview", "true", "photo", "true"};
            case HDR:
                return new String[]{"ev", HDR_EV, "copies", "1", "dng", "false", "merge", "true", "align", "true",
                        "preview", "true"};
            default:
                return null;
        }
    }
}
