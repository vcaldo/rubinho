# Driving the selected line

Open [the overview](../overview.html) in a browser. Select a numbered group on the map or its name in the table to zoom straight to that corner in the driving guide. For example, `drive.html#T7` opens the double right. The overview draws the measured path with a brighter color for a larger median time saving. Markers sit halfway along each group in reference distance. The bar lengths use the largest absolute group change as their scale. These pages work offline. All values refer to the Rally Asphalt test car on the calibrated Gheo Interlagos GP layout. Other vehicles, gearbox settings or track versions can require different braking points.

The [validated lines index](../validated.md) lists the evidence for the geometry at the top of the overview. A second link, when available, shows the fastest **other** validated primary candidate that kept two whole loaded tyres inside at every recorded frame and had no soft-ground contact on its eligible validation laps. That descriptive filter uses the candidate laps from each separate series. It cannot change the confirmed result or establish a direct time difference between the two candidates.

## Reading the map

Open `drive.html` in a browser. Select a turn on the right, or use **[** and **]** to move between corner groups.

1. Choose **Brake** to see where applied braking first reached 10% in that group. Use **Min speed** to inspect the lowest recorded speed, gear and distance to the middle of the painted strip. The speed minimum can come before or after the geometric apex. **Power** jumps to the first reading of at least 90% applied throttle at or after the minimum.
2. Follow the mint line for the car's actual passage. The dashed orange polygon is the path submitted to the AI. Compare it with the grey AI path on the seam-only reference. Turn on the blue human line to see the starting recording. The white transverse mark follows the script's gate position and placement direction.
3. Drag on the chart, select a position on the map or step by 1 m with the arrow keys. Hold Shift to step by 10 m. The speed chart and the throttle and brake bands update together. N denotes the measured neutral state. The horizontal axis follows distance on the common circuit reference. Its origin can differ from the recording's timing gate.
4. Choose **Inspect tightest tyre support** to center the map at the least-supported measured frame of the displayed candidate in that section. The labels identify each wheel and the list shows its contact surface. Dots show hub positions, enlarged for legibility. The support figure uses the full tyre-width calculation in [the wheel audit](limits.py). At a normal painted edge, one loaded hard-surface tyre overlapping the track suffices. At ambiguous pit sections the stricter whole-tyre rule applies. A wheel over a kerb alone does not disqualify a lap.

The header uses the two validation medians. Each plotted line comes from one entire eligible rolling lap nearest its own median, breaking ties by the earlier start ID. The map uses recorded positions. The chart and manual point readings use the nearest recorded frame at each integer metre. The wheel close-up uses the actual frame time and fractional station. Section medians include every eligible validation start in the group. Their differences can fail to sum to the lap gain because the median can come from different laps in different corners.

The **Minimum whole tyres inside** label is a stricter diagnostic for the displayed candidate lap. [The supplementary check](tyres.py) subtracts half the tyre width from the hub clearance. It accepts a loaded tyre on asphalt, cobblestone or a rumble strip only when that value is nonnegative. At the pits the full 0.35 m reserve and asphalt rule also apply. The label is the smallest count over all measured frames. This diagnostic leaves the common eligibility rule unchanged.

Orange contact buttons identify groups with a loaded tyre on grass, gravel, sand or dirt. Click one to see the frame with the most simultaneous soft contacts, breaking ties by the smallest measured support. The frame count includes every contact in that group, counting a frame with two tyres once. For the full location ranges use `events.csv`. The [validation tyre report](../primary-confirm/tyres.csv) gives a separate row per eligible lap, including the time spent on each surface. A nonzero exposure can occur with two whole tyres on the circuit.

## Following the measured lap

Use **↤** to return to the timing gate, then **Play** to follow the selected validation lap. The speed button cycles through normal, half and quarter speed. Selecting a position, inspecting a wheel frame, zooming manually or leaving the browser tab pauses playback. A new play request after the finish starts at the gate. This works locally without BeamNG.

The clock, marker and candidate instruments follow complete telemetry frames in time order. Repeated or decreasing projected stations can occur when the nearest section changes. The timeline keeps the original order in those places. The screen refresh picks the latest available frame at the current simulation time. The grey baseline instruments compare the nearest reference metre regardless of the baseline car's elapsed time.

**Next brake** shows remaining travel to the next sustained brake application and jumps directly to its first frame. The countdown sums 3D distances between recorded positions, in metres, with elapsed time taken from the same samples. After the final zone, it uses the distance and time remaining in this lap plus the first approach in a repeat of the same lap. The button skips an episode once its first frame has been reached. The sustained episodes are the ones in the printable sheet. The separate **Brake** button in the corner guide includes brief applications.

## Reading the brake sheet

`braking.html` gives a printable map, entry and minimum speeds, gear changes and a table of brake points. [The detector](braking.py) groups readings at or above 10% brake separated by at most 0.25 s. It requires at least 0.55 s of applied braking in total and searches for the speed minimum from the last brake reading through the next 2.75 s or until the next braking episode. The power point requires 0.30 continuous seconds at 90% throttle or more. This filters short movements of the pedals that can appear in the interactive chart.

An episode counts as a repeat when there is exactly one match in the same turn within 35 m of the displayed brake point. The table shows the earliest and latest matched observations over all eligible candidate starts. The spread describes this small sample. It cannot establish a tolerance for future laps.

## Rebuild or replay

After creating the [comparison index](REPRODUCE.md), use PowerShell in the repository root. Read the primary selection from the CSV so the commands follow the fastest confirmed study.

```powershell
$selected = Import-Csv -LiteralPath experiments/validated.csv | Where-Object { $_.group -eq "primary" }
if (-not $selected.geometry) { throw "No confirmed primary line" }
$work = Split-Path -Parent $selected.geometry
$lap = "human_runs/human_20261219_230824_832250_lap_002.json"
$series = $selected.series -replace "^validation-", ""
python -B -m experiments.racing_line --work $work --lap $lap verify --audit
python -B -m experiments.racing_line --work $work --lap $lap guide $selected.candidate --series $series
python -B -m experiments.racing_line.braking --work $work --lap $lap --series $series
python -B -m experiments.racing_line.diagnose --work $work --lap $lap --series $series
python -B -m experiments.racing_line.tyres --work $work
```

These commands read the archived evidence. They produce `drive.html`, `corners.csv`, `braking.html`, `braking.csv` and section comparisons in Markdown, JSON and CSV. Node.js is optional. We used 20.10.0 to exercise the JavaScript and check the extracted values with simulated canvas dimensions.

```powershell
node experiments/tests/guide.cjs "$work/drive.html"
```

To run the geometry again, follow [the single-player launch checks](../../LAUNCH.md), use the same configuration and wait for the car to stop. The following command controls the simulator and writes a new AI run. The file already contains the final polygon and initial orientation. Its observed speed, gear and pedal traces appear only in the evidence and guide.

```powershell
python -B ai_lap.py --lap $selected.geometry --aggression 0.9 --no-live
```

The measured comparison stays frozen. This additional demonstration does not enter it.
