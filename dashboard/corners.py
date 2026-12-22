"""Informal corner groups on the calibrated Interlagos reference."""
SECTORS = (
    (0, 360, "1", "First left"),
    (360, 460, "2", "Right switchback"),
    (460, 1200, "3", "Long left and back straight"),
    (1200, 1450, "4", "Downhill left"),
    (1450, 1800, "5", "Lake exit"),
    (1800, 2180, "6–7", "Double right"),
    (2180, 2340, "8", "Tight right"),
    (2340, 2530, "9", "Long left"),
    (2530, 2800, "10", "Right hairpin"),
    (2800, 3050, "11", "Downhill sweep"),
    (3050, 3290, "12", "Uphill exit"),
    (3290, 3800, "13–14", "Climb"),
    (3800, 4310, "15", "Finish straight"),
)  # m along the dashboard reference, informal corner groups
BRAKE = 0.1  # fraction of applied pedal travel
THROTTLE = 0.9  # fraction of applied pedal travel
