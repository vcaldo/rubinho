# Public board geometry survey

Examined 64 public replays from the [two-page inventory](../input-audit.json). The original [sample manifest](../samples.json) and all its outcomes remain unchanged. This supplementary survey uses no AI measurements. It cannot admit or disqualify a rolling lap.

The importer, forward corridor or seam check rejected 28 inputs. There were 0 duplicate polygons. Among distinct compatible polygons, 36 crossed a mapped or estimated edge, 0 stayed inside at the sampled resolution and 0 had insufficient coverage.

| Driver | Replays | Compatible distinct | Inside | Largest minimum clearance (m) | Replay |
| --- | ---: | ---: | ---: | ---: | --- |
| Anthu | 3 | 2 | 0 | -2.585 | [3365](https://beamlap.com/replay/3365) |
| Sigurd | 36 | 21 | 0 | -0.676 | [3347](https://beamlap.com/replay/3347) |
| RmX | 17 | 10 | 0 | -2.671 | [3328](https://beamlap.com/replay/3328) |
| Randomplayer | 3 | 1 | 0 | -5.062 | [4832](https://beamlap.com/replay/4832) |
| LLiiaamm | 5 | 2 | 0 | -0.752 | [3766](https://beamlap.com/replay/3766) |

Each row uses the public samples in their original order and units. Only the existing thinning, seam correction and submission rounding are applied. The program checks the chords at intervals no longer than 1 m, including the closing chord. Outside lengths use the sign at the beginning of each interval. Near ambiguous pit edges the common-corridor estimate is reported separately in the [full CSV](survey.csv).

A polygon outside the paint can still yield a supported wheel. Conversely a polygon entirely inside can produce an exit. Only measured wheel evidence from the fixed game controls can establish eligibility. Comparisons among these original cars do not establish driver skill.
