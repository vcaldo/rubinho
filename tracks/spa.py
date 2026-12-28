"""GheoLei Spa-Francorchamps 2026, GP course with the outside Speakers bend."""
from pathlib import Path

LEVEL = "gheo_spa_2026"
SLUG = "spa"
LAYOUT = "gp"
MAP_VERSION = "V11122026"
NAME = "Spa-Francorchamps"
DISTRIBUTION = "https://buymeacoffee.com/gheolei/e/570029"
ARCHIVE = "Gheo_Spa_2026V11122026.zip"
PREFIX = "gheo_spa"
BASE = "levels/Gheo_Spa_2026/"
MISSION = "gameplay/missions/gheo_spa_2026/timeTrial/001-SpaGPTT/race.race.json"
ROADS = "main/MissionGroup/Objs/NAV/items.level.json"
REFERENCE = Path(__file__).with_name("spa.json")
GP_REFERENCE = "001-SpaGPTT/startNode/5"
GP_GATE = dict(x=162.59759521484, y=-786.89068603516, z=144.11260986328,  # m
               dir=dict(x=0.53318811540918, y=-0.84582227755575, z=0.017178718718562))
GP_LENGTH = 7003.099  # m along the horizontal painted reference
GATE_HALF_WIDTH = 8.0  # m, just beyond the 14.91 m paint, short of the pit lane
SHORT_START = 1080  # m before the GP line, on the approach to Blanchimont
CHECKPOINT_RADIUS = 12  # m, keeps the bike route outside the Speakers checkpoint
EDGE_SEARCH = 40  # sections each way to follow the compressed inside stripe at La Source
END_MARGIN = 2  # m along the tangent, covers the gap between projections at the outer hairpin
# Check the exit of La Source. The hairpin itself is wider than the checkpoint diameter.
STATIONS = (340, 710, 1013, 1184, 1760, 2388, 2550, 2950, 3200, 3750, 3938, 4410, 4555,
            4850, 5200, 5600, 6080, 6400, 6644, 6706)  # m along the GP, including all nine split nodes
GROUPS = ("Grand_Prix_Circuit", "Grand_Prix_Cirxuit_Combined_Pits", "Bike_Grand_Prix_Circuit")
# VFS member digests work on both Proton and Windows, independent of the ZIP filename.
SIGNATURES = {
    BASE + "info.json": "2e3cc0c9bcf67b7686b8b9a21453e1f9a5071adc",
    BASE + ROADS: "562dec26830bbd43ac92cdfaeeecd6995c27b300",
    MISSION: "3072d77deb577cee4292034a68afa52dbdb1c3b2",
    BASE + "main/MissionGroup/LAYOUTS/items.level.json": "0616389e43ad93e05ec69015b55acee51f1802fe",
    BASE + "main/MissionGroup/Objs/DAEs/items.level.json": "f93f44483086e5d5196cf89eed5daa01c3ea036e",
    BASE + "art/shapes/Decals/Decals.cdae": "ddbcde1f87d73d6b7f7516f5590fc90ab6e7e147",
    BASE + "art/shapes/Decals/lines_ALPH.dds": "17f9b1ecfde697c37b33c60984079c354392fd3e",
    BASE + "art/shapes/Colmesh/Colmesh.cdae": "fe3d64b3b06ecab12bfee09ad6b629df2a0003f6",
    BASE + "art/shapes/Base/Base.cdae": "9aab9b5eff1da2eb0f448d0245b52c1b2bb2a414",
    BASE + "forest/eca_aspen_bush_a.forest4.json": "b8dfacc09389030657498548577d41b861de226b",
}
SECTORS = (
    (0, 500, "1", "La Source"),
    (500, 1400, "2–4", "Eau Rouge and Raidillon"),
    (1400, 2450, "5–6", "Kemmel and Les Combes"),
    (2450, 2770, "7", "Malmedy"),
    (2770, 3120, "8", "Bruxelles"),
    (3120, 3500, "9", "Speakers Corner"),
    (3500, 4220, "10–11", "Pouhon"),
    (4220, 4680, "12–13", "Fagnes"),
    (4680, 4960, "14", "Campus"),
    (4960, 5430, "15", "Stavelot"),
    (5430, 6470, "16–17", "Blanchimont"),
    (6470, 7004, "18–19", "Bus Stop and finish"),
)  # m along the GP reference
