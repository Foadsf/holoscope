package io.github.foadsf.holoscope.ui;

import android.os.Build;
import android.view.DisplayCutout;
import android.view.View;
import android.view.WindowInsets;

/**
 * Edge to edge (issue #122): from targetSdk 35, Android 15 lays every window out under the system bars and the display
 * cutout. An activity's root is padded by the safe area so its controls stay clear of both, as they are on older
 * versions, where the window already stops at the bars. Pure platform API, minSdk 21.
 */
public final class SafeInsets {
    private SafeInsets() {
    }

    /** Pads v (on top of its own padding) by the safe area of the window it is in, now and on every change. */
    public static void pad(View v) {
        final int l = v.getPaddingLeft(), t = v.getPaddingTop(), r = v.getPaddingRight(), b = v.getPaddingBottom();
        v.setOnApplyWindowInsetsListener((view, in) -> {
            int[] s = safe(in);
            view.setPadding(l + s[0], t + s[1], r + s[2], b + s[3]);
            return in;
        });
        v.requestApplyInsets();
    }

    /** {left, top, right, bottom}: the visible system bars and the display cutout, the larger per side. */
    static int[] safe(WindowInsets in) {
        if (Build.VERSION.SDK_INT >= 30) {
            android.graphics.Insets i = in.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
            return new int[]{i.left, i.top, i.right, i.bottom};
        }
        @SuppressWarnings("deprecation")
        int[] bars = {in.getSystemWindowInsetLeft(), in.getSystemWindowInsetTop(), in.getSystemWindowInsetRight(),
                in.getSystemWindowInsetBottom()};
        int[] cut = null;
        if (Build.VERSION.SDK_INT >= 28) {
            DisplayCutout c = in.getDisplayCutout();
            if (c != null)
                cut = new int[]{c.getSafeInsetLeft(), c.getSafeInsetTop(), c.getSafeInsetRight(), c.getSafeInsetBottom()};
        }
        return combine(bars, cut);
    }

    /** Per side, the larger of the bars' inset and the cutout's safe inset (null: no cutout). */
    static int[] combine(int[] bars, int[] cutout) {
        int[] s = bars.clone();
        if (cutout != null) for (int k = 0; k < 4; k++) s[k] = Math.max(s[k], cutout[k]);
        return s;
    }
}
