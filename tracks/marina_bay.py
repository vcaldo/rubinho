"""GheoLei Marina Bay GP timing and painted limits."""
from pathlib import Path

LEVEL = "gheo_singapore_marina_bay"
SLUG = "marina-bay"
LAYOUT = "gp"
MAP_VERSION = "V23122026"
NAME = "Marina Bay"
DISTRIBUTION = "https://www.beamng.com/threads/singapore-marina-bay-circuit-free.112962/"
ARCHIVE = "Gheo_Singapore_Marina_BayV23122026.zip"
PREFIX = "gheo_singapore_marina_bay"
BASE = "levels/Gheo_Singapore_Marina_Bay/"
MISSION = "gameplay/missions/gheo_singapore_marina_bay/timeTrial/001-SingaporeGP/race.race.json"
ROADS = "main/MissionGroup/OBJs/items.level.json"
REFERENCE = Path(__file__).with_name("marina_bay.json")
GP_REFERENCE = "001-SingaporeGP/startNode/5"
GP_GATE = dict(x=625.76629638672, y=51.83768081665, z=122.75684356689,  # m
               dir=dict(x=-0.13749037104874, y=0.99050297718767, z=-0.00050005123546411))
GP_LENGTH = 4932.0646  # m along the horizontal painted reference
GATE_HALF_WIDTH = 8.6  # m from the timing node
SHORT_START = 1080  # m before the timing plane
CHECKPOINT_RADIUS = 11  # m
EDGE_SEARCH = 20  # sections each way to reach both stripes around the tight street corners
STATIONS = (290, 370, 610, 870, 1080, 1320, 1570, 1770, 1970, 2210, 2420, 2650, 2890, 3100, 3410,
            3680, 3950, 4210, 4390, 4610)  # m
GROUPS = ()
SIGNATURES = {
    BASE + "info.json": "352e4169122087108f41a7f8531cd85a16fc0da6",
    BASE + "main/MissionGroup/OBJs/items.level.json": "f8307d27d65e2589733f99b29c4c4ba2467496be",
    BASE + "main/MissionGroup/OBJs/DAEs/items.level.json": "308a046c75e59752b80e3777bf923125543f375d",
    BASE + "art/shapes/Base/Base.cdae": "0c5e18800f88d04719a75cb94160115fe218f1a9",
    BASE + "art/shapes/Colmesh/Colmesh.cdae": "15d0b9fd3ad6e276d88dfdb39270e147b0766627",
    MISSION: "cbe5512d0d0a2c265c5c66d32405ea8cb5c50a48",
}
SECTORS = (
    (0, 550, "1", "Start straight and first complex"),
    (550, 1020, "2", "Right onto the long straight"),
    (1020, 1790, "3", "Back straight and left turn"),
    (1790, 2240, "4", "Right-left combination"),
    (2240, 2600, "5", "Double left"),
    (2600, 2810, "6", "Bridge approach"),
    (2810, 3200, "7", "Hairpin and exit"),
    (3200, 3660, "8", "Right onto the waterfront"),
    (3660, 4110, "9", "Waterfront straight"),
    (4110, 4430, "10", "Right-left combination"),
    (4430, 4933, "11", "Final left turns"),
)  # m along the reference, numbered by analysis sector
