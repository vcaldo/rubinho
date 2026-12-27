"""GheoLei Nürburgring Nordschleife timing and painted limits."""
from pathlib import Path

LEVEL = "gheo_nordschleife_2026"
SLUG = "nurburgring"
LAYOUT = "nordschleife"
MAP_VERSION = "V05112026"
NAME = "Nürburgring"
DISTRIBUTION = "https://www.beamng.com/threads/nordschleife-n%C3%BCrburgring-2026-free.111335/"
ARCHIVE = "Gheo_Nordschleife_2026V05112026.zip"
PREFIX = "gheo_nordschleife"
BASE = "levels/Gheo_Nordschleife_2026/"
MISSION = "gameplay/missions/gheo_nordschleife_2026/timeTrial/004-NordsTT/race.race.json"
ROADS = "main/MissionGroup/OBJs/Nav/Nords/items.level.json"
REFERENCE = Path(__file__).with_name("nordschleife.json")
GP_REFERENCE = "004-NordsTT/startNode/5"
GP_GATE = dict(x=-356.12716674805, y=-2007.9503173828, z=400.79409790039,  # m
               dir=dict(x=-0.61930206632885, y=0.78411463251767, z=0.040363271826005))
GP_LENGTH = 20782.1189  # m along the horizontal painted reference
GATE_HALF_WIDTH = 7  # m from the timing node
SHORT_START = 1080  # m before the timing plane
DESKTOP_TIMEOUT = 1800  # wall seconds per crossing on the 20.8 km loop
CHECKPOINT_RADIUS = 10  # m
EDGE_SEARCH = 8  # sections on either side of the projected hub
STATIONS = (100, 380, 680, 1060, 1470, 2030, 2580, 3070, 3490, 3800, 4280, 4710, 5220, 5700, 6210,
            6600, 6980, 7460, 7880, 8290, 8860, 9300, 9840, 10290, 10640, 11060, 11530, 11950, 12350,
            12750, 13130, 13580, 14080, 14620, 15150, 15560, 16160, 16630, 17290, 17810, 18460, 19190,
            19600, 19950, 20390, 20650)  # m
GROUPS = ('Nord', 'GP_Mercedes_F1', 'GP_NoArena_F1', 'GP_Mercedes', 'Sprint_Mercedes', 'Nordschleife_GP_NoArena', 'Sprint_Mercedes_F1')
SIGNATURES = {
    BASE + "info.json": "218de3de4b5d1b4e7dca85cb5212f3965af92818",
    BASE + "main/MissionGroup/OBJs/Nav/Nords/items.level.json": "a4d9da58318d7fd3fd92c554eb31ef1899064260",
    BASE + "main/MissionGroup/OBJs/DAEs/Nordschleife/items.level.json": "9c50d7758ccb200d18a378980e03b6873949e08b",
    BASE + "art/shapes/Decals24/Decals24.cdae": "b2bd2339d4162f14cf35680be36fcc6f9995ec7a",
    BASE + "art/shapes/Nords_Colmesh/Nordschleife_Colmesh.cdae": "47aa4f32c4073b770d7a562ba674ea1757f08b67",
    BASE + "main/MissionGroup/LAYOUTS/items.level.json": "4fd74abca1b84582cd9570dbe3b7e5944a790600",
    BASE + "main/MissionGroup/LAYOUTS/Nord/items.level.json": "794a163758dd8573fd99e29fe20de1d188ef8675",
    MISSION: "e21c082ea8542be4f6d6314c36ef5f4dc052a4a6",
}
CHOICE = True  # Freeroam exposes both timing gates.
LAYOUT_NAME = "Nordschleife"
SECTORS = (
    (0, 730, "1", "T13 and opening bends"),
    (730, 1320, "2", "Downhill esses"),
    (1320, 1830, "3", "Fast right-left"),
    (1830, 2730, "4", "Crest and double right"),
    (2730, 3530, "5", "Fast descent"),
    (3530, 4150, "6", "Tight right"),
    (4150, 4690, "7", "Valley and climb"),
    (4690, 5530, "8", "Left-right sequence"),
    (5530, 6290, "9", "Downhill approach"),
    (6290, 6870, "10", "Downhill esses"),
    (6870, 7560, "11", "Bridge exit"),
    (7560, 8370, "12", "Double left and climb"),
    (8370, 9350, "13", "Uphill right"),
    (9350, 10970, "14", "Uphill sweep"),
    (10970, 11760, "15", "Approach to the banking"),
    (11760, 12240, "16", "Banked left"),
    (12240, 13210, "17", "Climb and crest"),
    (13210, 13820, "18", "Right-hand sequence"),
    (13820, 14440, "19", "Downhill bends"),
    (14440, 15000, "20", "Right-left over the crest"),
    (15000, 15850, "21", "Fast esses"),
    (15850, 16400, "22", "Approach to the second banking"),
    (16400, 17500, "23", "Banking and long right"),
    (17500, 19930, "24", "Long straight"),
    (19930, 20783, "25", "Final bends and T13"),
)  # m along the reference, numbered by analysis sector
