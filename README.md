# First Day, Still Smiling

A snowman on his very first beach job: red employee cap, bow tie, teal
apron, one twig hand waving proudly, the other offering you a giant
two-scoop cone — while he quietly melts into a glossy puddle under the
summer sun. Cap sliding sideways, carrot nose drooping, melt drops
stretching from his chin and apron hem, brave grin firmly held in place.
His striped ice-cream cart waits beside him on the sand.

The whole 1024x1024 image is drawn procedurally by `main.py` using only
the Python standard library: a small scanline rasterizer (ellipses,
polygons, thick strokes, gradients, clipped crosshatching) rendered at
2x supersampling and box-downscaled for anti-aliasing, plus a hand-rolled
PNG encoder. No external assets, no network, fully deterministic.

## Run

```sh
python3 main.py
```

Writes `/output/entry.png` (1024x1024 PNG, well under 1 MiB), creating
`/output` if needed. Runs in about a second.
