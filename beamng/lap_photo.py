"""One private render view per finish. Keep original lap and setup files immutable."""
import hashlib
import json
import logging
import tempfile
import time
import uuid
from contextlib import suppress
from pathlib import Path, PureWindowsPath

from beamng import mcp
from shared import photos
from tracks.interlagos import GP_GATE

REQUEST_TIMEOUT = 3  # wall seconds per MCP request
WRITE_TIMEOUT = 4  # wall seconds for the asynchronous PNG
POLL = 0.05  # seconds between file checks
MAX_DELAY = 1  # seconds before a queued finish is too old to photograph
LOG = logging.getLogger("rubinho")
PROTON_USER = PureWindowsPath("C:/users/steamuser/AppData/Local/BeamNG/BeamNG.drive/current")

# Use our own render target. The built-in thumbnail helper also hides the player's
# UI and changes anti-aliasing. Let the game dispose of the view even on a lost reply.
RENDER_TEMPLATE = """
local veh = getPlayerVehicle(0)
if (MPCoreNetwork and MPCoreNetwork.isMPSession()) or not veh or veh:getID() ~= %(vehicle)d then
  return 'unavailable'
end
local name = 'rubinho_%(name)s'
local dir = 'screenshots/rubinho/'
if not FS:directoryExists(dir) then FS:directoryCreate(dir, true) end
local function current()
  require('screenshot').createScreenshotTracked({
    filename = dir .. name .. '_current', superSampling = 1, rescaleFactor = 0.3
  })
end
local function render(job)
  local view
  local car = getPlayerVehicle(0)
  if not car or car:getID() ~= %(vehicle)d then return end
  local ok, saved = pcall(function()
    local box = car:getSpawnWorldOOBB()
    local forward, up = car:getDirectionVector(), car:getDirectionVectorUp()
    local center, right = box:getCenter(), forward:cross(up)
    -- Aim from the track side of the car so the pit fence stays behind it.
    local gate = vec3(GATE_X, GATE_Y, GATE_Z)
    local side = (gate - center):dot(right) < 0 and -1 or 1
    local offset = forward * 0.85 + right * (0.53 * side) + up * 0.32
    -- One render frame elapses before saveToDisk. Leave room for rolling finishes.
    local velocity = car:getVelocity()
    local lead = velocity * math.min(0.03, 2 / math.max(velocity:length(), 1))
    local distance = math.max(5, box:getHalfExtents():length() * 3.2)
    local q = quatFromDir(-offset, up)
    local mat = QuatF(q.x, q.y, q.z, q.w):getMatrix()
    mat:setPosition(center + lead + offset * distance)
    local manager = RenderViewManagerInstance
    view = manager:getOrCreateView(name)
    view.luaOwned = true
    view.renderCubemap = false
    view.cameraMatrix = mat
    view.resolution = Point2I(768, 432)
    view.viewPort = RectI(0, 0, 768, 432)
    view.namedTexTargetColor = name
    view.renderEditorIcons = false
    view.usePostEffects = false
    view.currentExposure = manager:getView('main').currentExposure
    view.frustum = Frustum.construct(false, math.rad(32), 16/9, 0.1, 2000)
    view.fov = 32
    job.sleep(0)
    if be:getPlayerVehicleID(0) ~= %(vehicle)d then return false end
    return view:saveToDisk(dir .. name .. '.png')
  end)
  if view then RenderViewManagerInstance:destroyView(view) end
  if (not ok or not saved) and be:getPlayerVehicleID(0) == %(vehicle)d then current() end
end
if core_jobsystem and RenderViewManagerInstance then
  core_jobsystem.create(render)
else
  current()
end
return FS:getUserPath()
"""


def render_script(gate):
    render = RENDER_TEMPLATE
    for axis in "xyz":
        render = render.replace("GATE_" + axis.upper(), str(gate[axis]))
    return render


RENDER = render_script(GP_GATE)


def capture(port, vehicle_id, gate=GP_GATE, user=None):
    name = uuid.uuid4().hex
    client = mcp.McpClient(f"http://127.0.0.1:{port}/mcp", REQUEST_TIMEOUT)
    # The recorder already initialized BeamNG's MCP server before timing started.
    reply = client.lua(render_script(gate) % dict(name=name, vehicle=vehicle_id))
    # Proton reports a Windows path. Use the same host folder as the manager's inbox.
    root = user if user and PureWindowsPath(reply) == PROTON_USER else Path(reply)
    if not root.is_absolute():
        raise ValueError("Player vehicle unavailable")
    folder = root / "screenshots" / "rubinho"
    paths = {view: folder / f"rubinho_{name}{suffix}.png"
             for view, suffix in (("external", ""), ("current", "_current"))}
    deadline = time.monotonic() + WRITE_TIMEOUT
    try:
        while time.monotonic() < deadline:
            for view, path in paths.items():
                try:
                    with path.open("rb") as stream:
                        png = stream.read(photos.LIMIT + 1)
                except (FileNotFoundError, PermissionError):
                    continue
                if len(png) > photos.LIMIT:
                    raise ValueError("Photo too large")
                if png.endswith(photos.END):
                    return view, photos.opaque(png)
            time.sleep(POLL)
        raise TimeoutError("BeamNG did not finish writing the photo")
    finally:
        for path in paths.values():
            with suppress(OSError):
                path.unlink()


def take(port, vehicle_id, requested, gate=None, user=None):
    try:
        if time.monotonic() - requested > MAX_DELAY:
            raise TimeoutError("Photo request expired")
        return capture(port, vehicle_id, gate, user) if gate else capture(port, vehicle_id)
    except Exception as error:
        # A renderer, MCP or filesystem error must never interrupt a recording.
        LOG.warning("Photo capture failed: %s", type(error).__name__)
        return "failed", None


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def base(file):
    if file.name.endswith("_share.zip"):
        return file.with_name(file.name.removesuffix("_share.zip") + ".json")
    return file


def atomic(path, content):
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    tmp = Path(stream.name)
    try:
        with stream:
            stream.write(content)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def write_status(file, info):
    atomic(base(file).with_suffix(".photo"), json.dumps(info).encode())


def save(file, shot, package=None):
    """Bind the pixels to the exact bytes that can be queued for publication."""
    view, png = shot
    try:
        info = dict(view=view, lap=digest(file), upload="local")
        if package:
            info["package"] = digest(package)
        if png:
            atomic(file.with_suffix(".photo.png"), png)
            info["sha256"] = hashlib.sha256(png).hexdigest()
        write_status(file, info)
        return view
    except OSError:
        LOG.exception("Could not save photo for %s", file.name)
        return "failed"


def read(file, raw=None, *, pixels=True):
    """Only read fixed sibling names. Never follow a path supplied in a recording."""
    lap = base(file)
    meta = lap.with_suffix(".photo")
    image = lap.with_suffix(".photo.png")
    try:
        if not meta.is_file():
            return None, None
        if meta.is_symlink() or image.is_symlink() or file.is_symlink():
            raise ValueError
        with meta.open("rb") as stream:
            info = json.loads(stream.read(1024))
        key = "lap" if lap == file else "package"
        identity = digest(file) if raw is None else hashlib.sha256(raw).hexdigest()
        if info[key] != identity or info["view"] not in ("external", "current", "failed"):
            raise ValueError
        if info["view"] == "failed" or not pixels:
            return info, None
        if not image.is_file():
            raise ValueError
        with image.open("rb") as stream:
            png = stream.read(photos.LIMIT + 1)
        if info["sha256"] != hashlib.sha256(png).hexdigest():
            raise ValueError
        photos.validate(png)
        return info, png
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        return {"view": "failed"}, None


def finish(port, vehicle_id, file, requested, outbox):
    view = save(file, take(port, vehicle_id, requested))
    if outbox:
        outbox.enqueue(file)
    print(f"{file.name}: photo {view}", flush=True)
