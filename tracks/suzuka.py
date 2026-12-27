"""GheoLei Suzuka GP timing and painted limits."""
from pathlib import Path

LEVEL = "gheo_suzuka"
SLUG = "suzuka"
LAYOUT = "gp"
MAP_VERSION = "V23122026"
NAME = "Suzuka"
DISTRIBUTION = "https://www.beamng.com/threads/suzuka-circuit-free.111784/"
ARCHIVE = "Gheo_SuzukaV23122026.zip"
PREFIX = "gheo_suzuka"
BASE = "levels/Gheo_Suzuka/"
MISSION = "gameplay/missions/gheo_suzuka/timeTrial/001-SuzukaGPTT/race.race.json"
ROADS = "main/MissionGroup/Objs/NavRoad/items.level.json"
REFERENCE = Path(__file__).with_name("suzuka.json")
GP_REFERENCE = "001-SuzukaGPTT/startNode/5"
GP_GATE = dict(x=575.18103027344, y=26.082092285156, z=165.35055541992,  # m
               dir=dict(x=0.85951193027881, y=-0.51031315660737, z=-0.028630820837109))
GP_LENGTH = 5807.3202  # m along the horizontal painted reference
GATE_HALF_WIDTH = 11  # m from the timing node
SHORT_START = 1080  # m before the timing plane
CHECKPOINT_RADIUS = 10  # m
EDGE_SEARCH = 12  # sections each way to follow the inside paint through the car chicane
STATIONS = (340, 640, 930, 1210, 1560, 1750, 1950, 2180, 2480, 2660, 2920, 3180, 3540, 3810, 4020,
            4370, 4710, 4900, 5118, 5172, 5440)  # m
GROUPS = ()
SIGNATURES = {
    BASE + "info.json": "8088b6b635072a336ef1fae6ee4c5c6de48bce7c",
    BASE + "main/MissionGroup/Objs/NavRoad/items.level.json": "f3d0b1451c426b8f040c655ef55dbe66f111c2ce",
    BASE + "main/MissionGroup/Objs/DAEs/items.level.json": "cc9e470404cfcc7f83974fc17a492f821c759156",
    BASE + "art/shapes/Nocol/Nocol.cdae": "750d93b8ccd2a41193af11a9a9c042c7e1b02b68",
    BASE + "art/shapes/Colmesh/Colmesh.cdae": "2e5b8bef20402a9483c6d6440418cd021abee0e7",
    BASE + "art/shapes/Base/Base.cdae": "41e7b55744a4006b63397467b5e299747fdc52a4",
    MISSION: "2c02f99086c956c46a8355f22ff63493c7d92eb2",
}
STACKED = True  # The straight crosses over the Degner exit.
SECTORS = (
    (0, 730, "1", "Start straight and first right"),
    (730, 1380, "2", "Opening esses"),
    (1380, 1870, "3", "Uphill left"),
    (1870, 2340, "4", "Double right and underpass"),
    (2340, 2870, "5", "Hairpin"),
    (2870, 3310, "6", "Run to Spoon"),
    (3310, 3880, "7", "Spoon"),
    (3880, 4580, "8", "Back straight and bridge"),
    (4580, 4990, "9", "130R"),
    (4990, 5240, "10", "Chicane"),
    (5240, 5808, "11", "Run to the line"),
)  # m along the reference, numbered by analysis sector
