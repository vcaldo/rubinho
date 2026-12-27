"""GheoLei Nürburgring GP timing and painted limits."""
from pathlib import Path

LEVEL = "gheo_nordschleife_2026"
SLUG = "nurburgring"
LAYOUT = "gp"
MAP_VERSION = "V05112026"
NAME = "Nürburgring"
DISTRIBUTION = "https://www.beamng.com/threads/nordschleife-n%C3%BCrburgring-2026-free.111335/"
ARCHIVE = "Gheo_Nordschleife_2026V05112026.zip"
PREFIX = "gheo_nordschleife"
BASE = "levels/Gheo_Nordschleife_2026/"
MISSION = "gameplay/missions/gheo_nordschleife_2026/timeTrial/001-GPTT/race.race.json"
ROADS = "main/MissionGroup/OBJs/Nav/GP-Strecke/items.level.json"
REFERENCE = Path(__file__).with_name("gp_strecke.json")
GP_REFERENCE = "001-GPTT/startNode/5"
GP_GATE = dict(x=-478.21136474609, y=-2351.6599121094, z=393.22137451172,  # m
               dir=dict(x=-0.71614719321433, y=-0.69783351455362, z=-0.012711554467375))
GP_LENGTH = 5134.7138  # m along the horizontal painted reference
GATE_HALF_WIDTH = 13.2  # m from the timing node
SHORT_START = 1080  # m before the timing plane
CHECKPOINT_RADIUS = 14  # m
EDGE_SEARCH = 32  # sections each way around the wide hairpin and its short inside stripe
STATIONS = (320, 580, 830, 1070, 1320, 1490, 1680, 1880, 2150, 2480, 2720, 3020, 3290, 3630, 3920,
            4180, 4440, 4540, 4680, 4860)  # m
GROUPS = ('GP_Mercedes_F1', 'GP_NoArena_F1', 'GP_Mercedes', 'Sprint_Mercedes', 'Nordschleife_GP_NoArena', 'Nord', 'Sprint_Mercedes_F1')
SIGNATURES = {
    BASE + "info.json": "218de3de4b5d1b4e7dca85cb5212f3965af92818",
    BASE + "main/MissionGroup/OBJs/Nav/GP-Strecke/items.level.json": "675bf526d18a09d35d02fb2d3e8756dc1b5cc995",
    BASE + "main/MissionGroup/OBJs/DAEs/GP/items.level.json": "bb252a6c9fd09d3685665cc77e9be710a4c1ef20",
    BASE + "art/shapes/GP_DECAL/GP_DECAL.cdae": "73d640d6d8c758ac46ff0d943238e7787b225a69",
    BASE + "art/shapes/GP_COLMESH/GP_Colmesh.cdae": "6ab7d2057b9e2b9077d326951a47b0dee54eeb61",
    BASE + "main/MissionGroup/LAYOUTS/items.level.json": "4fd74abca1b84582cd9570dbe3b7e5944a790600",
    BASE + "main/MissionGroup/LAYOUTS/GP_Mercedes_F1/items.level.json": "5392f79a3269bf47dd8f5a7deab96d5539f45c6b",
    MISSION: "c059b9f00268d402c3a66ba5c198730d2925dc52",
}
CHOICE = True  # Freeroam exposes both timing gates.
LAYOUT_NAME = "GP-Strecke"
SECTORS = (
    (0, 725, "1", "Start straight and hairpin"),
    (725, 980, "2", "Arena entry"),
    (980, 1460, "3", "Arena exit"),
    (1460, 2150, "4", "Downhill left and right"),
    (2150, 2650, "5", "Hairpin"),
    (2650, 3190, "6", "Uphill S"),
    (3190, 3890, "7", "Left and double right"),
    (3890, 4380, "8", "Back straight"),
    (4380, 4750, "9", "Tight chicane"),
    (4750, 5135, "10", "Final right"),
)  # m along the reference, numbered by analysis sector
