package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

import java.util.ArrayList;
import java.util.List;

/**
 * AN-4: the fallback for a photo that names no camera must follow the controller's ranking, not platform list order.
 * A fake CameraManager order where the bridged camera 2 is listed first (as on the test phone, where it ranks first
 * and showed a black screen before #180) must still resolve to the wide camera 0.
 */
public class RankedCameraTest {
    @Test
    public void rankingIgnoresPlatformListOrder() {
        List<CameraChooser.Lens> listed = new ArrayList<>();
        // Platform order: the bridged camera first, the real wide second, the front camera last.
        listed.add(new CameraChooser.Lens("2", true, false, false, false, 10, 4.2, 0.79, 1));
        listed.add(new CameraChooser.Lens("0", true, true, true, true, 10, 4.3, 1.4, 2));
        listed.add(new CameraChooser.Lens("1", false, true, true, false, 10, 2.95, 1.23, 1));
        List<CameraChooser.Lens> ranked = CameraChooser.rank(listed);
        assertEquals("0", ranked.get(0).id);  // the old fallback would have picked "2" here
        assertEquals("2", ranked.get(1).id);
        assertEquals("1", ranked.get(2).id);
    }
}
