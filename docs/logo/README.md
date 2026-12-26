# HT logo

![HT logo, 3:1](ht_3x1.svg)

A block-letter HT with three horizontal light rays on each side. HT stands for Hikari Tomoshi: *hikari* (光) is light, *tomoshi* (灯し)
a lamp or lighting one. The rays refer to this.

## The mark
- Built only from rectangles, so it embosses cleanly. The centre ray is longer than the outer two.
- HT is positioned by eye, because the H looks heavier than the T. Do not re-centre it with an align tool; the shift is already in the files.
- Portrait spaces: rotate a landscape format 90° clockwise, so it reads top to bottom.

## Colours
| | Dark background | Light background |
|---|---|---|
| Rays | `#ffc24a` | `#d99000` |
| HT | `#e8eef2` | `#14202a` |

## Formats
Use the one that best fills the space.

| File | Canvas (units) | Minimum size (mm) |
|---|---|---|
| `ht_1x1.svg` | 100 × 100 | 20 × 20 |
| `ht_2x1.svg` | 200 × 100 | 27 × 13.5 |
| `ht_3x1.svg` | 300 × 100 | 35 × 11.7 |

The minimums are calculated for a 0.4 mm nozzle (strokes and gaps of at least 0.8 mm), not test-printed.

## In CAD
- Emboss or deboss by 0.4–0.8 mm; recessed often prints cleaner.
- build123d: draw the rectangles from the SVG and flip Y: y = 100 − y − height.
- The bars of the H and T overlap: union them, or select all regions when extruding.
