package io.github.foadsf.holoscope.ui;

import android.os.Build;
import android.view.HapticFeedbackConstants;
import android.view.View;

/** Haptic feedback through the view system, so the user's touch-feedback setting is respected. */
public final class Haptics {
    private Haptics() {
    }

    /** Shutter released. */
    public static void capture(View v) {
        v.performHapticFeedback(Build.VERSION.SDK_INT >= 30 ? HapticFeedbackConstants.CONFIRM
                : HapticFeedbackConstants.VIRTUAL_KEY);
    }

    /** Focus locked (search found its peak, or manual focus locked). */
    public static void focusLock(View v) {
        v.performHapticFeedback(Build.VERSION.SDK_INT >= 23 ? HapticFeedbackConstants.CONTEXT_CLICK
                : HapticFeedbackConstants.LONG_PRESS);
    }

    /** A gesture hit a limit (zoom 1× or maximum, focus at an end). */
    public static void tick(View v) {
        v.performHapticFeedback(Build.VERSION.SDK_INT >= 27 ? HapticFeedbackConstants.TEXT_HANDLE_MOVE
                : HapticFeedbackConstants.KEYBOARD_TAP);
    }
}
