"""holoscope.topo: 3D surface work. Height maps from focus, multi-view, LED cues and roughness.

- `dff`: depth from focus through the core (ctypes) and a numpy reference twin of the same algorithm.
- `synth`: a thin-lens renderer of focus stacks of surfaces with known heights (twin truth; never a phone result).
- `surface`: depth/height conversion, plane fits and the gate measures shared by the twin and the phone.
"""
