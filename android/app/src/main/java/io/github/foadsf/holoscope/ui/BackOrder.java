package io.github.foadsf.holoscope.ui;

/**
 * What the Back key closes on the main screen (issue #124): the layer opened last first, and the app only when nothing
 * is open. Pure, so the order is tested apart from the views.
 */
public final class BackOrder {
    private BackOrder() {
    }

    public enum Target {
        /** The scale help card over the image. */
        SCALE_CARD,
        /** Measure mode's calibration panel, docked over the mode strip and the shutter. */
        CALIBRATION_PANEL,
        /** The settings sheet. */
        SHEET,
        /** A stitch session taking tiles: cancelled, as switching modes does. */
        STITCH,
        /** Nothing open: Back leaves the app as usual. */
        LEAVE
    }

    /** The one thing Back closes, given what is open now. */
    public static Target first(boolean scaleCard, boolean calibrationPanel, boolean sheet, boolean stitching) {
        if (scaleCard) return Target.SCALE_CARD;
        if (calibrationPanel) return Target.CALIBRATION_PANEL;
        if (sheet) return Target.SHEET;
        if (stitching) return Target.STITCH;
        return Target.LEAVE;
    }
}
