# Top readouts at the pins: predictions (committed before the run)

The run is one phone hold on this branch's build, captured with `check.py capture` and judged with `check.py judge`. Live and Measure are each captured at Auto (portrait), pin 90 and pin 270.

1. **No overlap.** In all six dumps, no two nodes with text or a content description overlap, unless one contains the other.
2. **On screen.** In all six dumps, every such node lies inside the screen, the Live status line included when it shows.
3. **Readout upright.** In Measure, the readout's long side runs along the viewer's horizontal: wider than tall at Auto, taller than wide at pins 90 and 270.

A miss is reported with its nodes. The screenshots (at most 3 kept) are checked by eye for text cut off at an edge, which a dump cannot show.
