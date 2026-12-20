# Isolating local changes across eight sectors

A single trial takes about four and a half minutes in the simulator. The [mesh study](MESH.md) sometimes produced both faster and slower parts of the same lap. With common attachment points, we can test eight changes in one drive and keep the most promising parts on a new continuous polygon. The resulting line still needs a complete measured screening lap and the winner needs fresh alternating validation.

We used the 320-knot `grip-flow` primary screen as the common starting geometry for [scout.py](scout.py). It ran in 126.268 s with at least 0.1923 m of tyre overlap and no loaded grass readings on the rolling lap. We use its measured path and wheel positions, the original seam calibration, the local map and the earlier primary-only models. Confirmation and external data stay outside the search.

## The eight local problems

The table gives station distances in metres on the map reference. For simulation take the closest existing vertex to each listed position. Only interior vertices can move. Both ends are immutable. Some long straights remain unchanged. The wider simulation windows include braking or acceleration after a turn. In one batch we move arcs 1, 3, 5 and 7 together. In the next we move 2, 4, 6 and 8. This allows each wide window to include part of an unchanged neighboring arc. The program checks for overlap. A change in the speed carried from an earlier turn may still affect the next window.

| Arc | Moving interior (m) | Simulation clock (m) |
| --- | ---: | ---: |
| Senna S | 57?452 | 41?558 |
| Curva do Sol | 452?855 | 405?1,165 |
| Lago | 1,110?1,745 | 1,075?1,820 |
| Ferradura | 1,775?2,155 | 1,750?2,190 |
| Pinheirinho complex | 2,155?2,575 | 2,095?2,600 |
| Bico de Pato | 2,575?2,818 | 2,530?2,895 |
| Mergulho | 2,818?3,075 | 2,795?3,114 |
| Jun??o and climb | 3,075?3,770 | 3,025?4,143 |

Each knot has an arc length s along the original polygon and a left offset y in metres. Starting from the original arc or a retained variant, add a pulse to y, s or both. Its support is a half-width of 23, 36, 52, 73, 91, 128 or 180 m, shortened to fit inside the fixed ends. At a normalized distance u inside the pulse use (1 ? u?)?. With 28% probability multiply it by 4u to move opposite sides in opposite directions. Disallow lateral movement above 1.95 m and longitudinal movement above 6.8 m from the original. Use the same periodic interpolation, original height, normal directions, minimum spacing, terrain checks and measured wheel-band checks as the mesh study. The coarse tyre floor is 0.145 m, with a final tolerance of 0.009 m for numerical projection.

## Scoring and variation

Four [controller simulations](ROLLOUT.md) predict time differences relative to the parent for each local interval. The first three are the mesh scenarios. The fourth repeats the first with 48 updates per second. Most parent traces contained about 30 observations per second, but the `mesh-hard` rolling trace contained about 48. We use both rates to test sensitivity. The telemetry frequency does not necessarily equal the frequency of every AI calculation. The simulator clock and sampling protocol stay the same.

For each local interval take the weighted mean of the four differences with weights 0.36, 0.24, 0.20 and 0.20. Minimize 73% of this mean plus 27% of the worst difference. Generate 40 variants per arc for 48 generations. The seed of arc j is 39,587 + 673j with j starting at zero. Rank existing and new arcs by score. To retain different shapes take the square root of the mean of ?y? + (0.070 ?s)? over all interior knots. Accept the first arc and add others only when separated from every retained arc. Relax this distance in stages from 0.22 to 0.002 m, starting at 0.14 m after generation 29. Keep at most 24 per arc.

The 3,840 composite proposals test 15,360 local variations before accounting for unchanged retries. After all generations we translated every measured wheel frame and checked the full polygon of each survivor. Of 192 local shapes, 191 passed. One Ferradura proposal reached forbidden terrain near 2,072.9 m. The [saved library](../experiments/primary-explore/offline/scout-library.json) records settings, field names, local predicted differences, coordinates for reconstruction and rejection reasons. The strongest predicted local changes were at Senna (0.212 s), Pinheirinho (0.153 s) and Bico de Pato (0.148 s).

Combine the best verified arcs into `scout-01`. Use the next nine different shapes exactly once each per sector with independent shuffles from the seeded generator. The forecasts for the first combination range from 0.719 to 0.819 s faster than the parent.

## Combining measured sectors

The windows for local simulation overlap. The **measured** comparison uses eight disjoint intervals between the moving arcs' entry stations, wrapping through the finish line. [relay.py](relay.py) interpolates the times and velocities of the forward crossings on the measured track reference. It checks that the eight times reproduce the recorded rolling clock. It verifies the complete submitted script and the original parent of every choice before considering a combination.

A car arriving faster at a gate may make the next sector look better. Approximate the time saved by one extra m/s at a gate using the original parent's speeds and pedals. At step i, v and w are speeds at two consecutive samples and h is their time difference. Assume that a small speed difference decays with rate r. Use r = 8 per second under braking, 0.095 at full throttle, or 4 ? 0.90 ? 9.81 / v for intermediate power. The last expression approximates the slope of the positive acceleration target near the planned speed. The other rates describe rapid return to the braking profile and a weak reduction in available engine acceleration at higher speeds.

Put u = exp(?rh). Work backwards twice around the parent's rolling trace using

```text
credit[i] = (1 ? u) / (r v) + u (v / w) credit[i+1]
```

The first term integrates the difference in arrival time over one step. The other term propagates the effect to the following station. The ratio v / w approximates the change from equal-time to equal-position comparisons. Interpolate the resulting coefficient at each gate. The parent values range from 0.027 to 0.043 s per m/s. For a test sector subtract its parent duration, add credit times the entry speed advantage, and subtract credit times the exit advantage. Every correction appears with both signs on the complete lap. The corrected differences sum to the original time difference.

Four selection rules use only eligible parent and sector screens. Take the shortest raw sector, the shortest corrected sector, a conservative version that prefers 0.170 m of support and zero soft contact, or a mixture of 58% corrected difference, 18% raw difference and 24% simulated difference. The conservative score also adds 0.12 s per second on soft terrain and one second per metre below the desired margin, with a second preference for at least 0.095 m. Omit identical combinations and keep the reason. The resulting lines retain all original shared vertices. These estimates cannot predict interactions between neighboring choices, gearing and vehicle state perfectly. Only complete new starts can measure them.

## Reproduction

Run after wave 9 of the [adaptive study](ADAPTIVE.md). The native model uses the [same Rust toolchain](ROLLOUT.md). The library is immutable. A repeat with the same files verifies its inputs and reconstructs the ten proposals. To refit the library use a fresh working copy of the parent evidence.

```powershell
python -B -u -m racing_line.scout
python -B -m racing_line.explore plan scout-01 scout-02 scout-03 scout-04 scout-05 scout-06 scout-07 scout-08 scout-09 scout-10
python -B -u -m racing_line.explore run
python -B -u -m racing_line.relay
```
