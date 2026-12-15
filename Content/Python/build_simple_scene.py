"""Builds the simple stage used to develop the digital human.

Creates (or reloads) /Game/Maps/L_DigitalHuman and fills the "Stage" folder with a floor,
backdrop, lighting, a locked-exposure post process volume, a portrait camera and a player
start. A mannequin-sized placeholder in the "Placeholder" folder marks where the MetaHuman
will stand until one is assembled; once the character named in digital_human_config.py exists the
placeholder is skipped. Re-runnable: only those two folders are rebuilt.

Run from a terminal:
    python <workspace>/tools/ue.py py <project>/Content/Python/build_simple_scene.py

Layout: the digital human stands at the origin facing -Y, towards the camera.
"""
import unreal

import digital_human_config
import vr_setup

LEVEL = "/Game/Maps/L_DigitalHuman"
STAGE = "Stage"
PLACEHOLDER = "Placeholder"
METAHUMAN_BLUEPRINT = digital_human_config.CHARACTER_BLUEPRINT
PLAYER_START = vr_setup.PLAYER_START   # on the floor, in front of her

HEAD = unreal.Vector(0.0, 0.0, 162.0)
CAMERA_LOCATION = unreal.Vector(0.0, -175.0, 158.0)
CAMERA_ROTATION = unreal.Rotator(pitch=0, yaw=90, roll=0)  # looks along +Y

level_sub = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
actor_sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
asset_tools = unreal.AssetToolsHelpers.get_asset_tools()


def log(msg):
    unreal.log("[SceneBuild] {}".format(msg))


def look_at(actor, target):
    actor.set_actor_rotation(
        unreal.MathLibrary.find_look_at_rotation(actor.get_actor_location(), target), False)


def spawn(cls, location, label, folder, rotation=None):
    actor = actor_sub.spawn_actor_from_class(cls, location, rotation or unreal.Rotator())
    if actor is None:
        raise RuntimeError("failed to spawn " + cls.__name__)
    actor.set_actor_label(label)
    actor.set_folder_path(folder)
    return actor


def box(label, shape, location, scale, material):
    actor = spawn(unreal.StaticMeshActor, unreal.Vector(*location), label, STAGE)
    actor.static_mesh_component.set_static_mesh(unreal.load_asset("/Engine/BasicShapes/" + shape))
    actor.set_actor_scale3d(unreal.Vector(*scale))
    actor.static_mesh_component.set_material(0, material)
    return actor


def solid_material(name, color, roughness):
    path = "/Game/{}/{}".format(STAGE, name)
    if unreal.EditorAssetLibrary.does_asset_exist(path):
        unreal.EditorAssetLibrary.delete_asset(path)  # generated here, so rebuild from scratch
    material = asset_tools.create_asset(name, "/Game/" + STAGE, unreal.Material, unreal.MaterialFactoryNew())
    lib = unreal.MaterialEditingLibrary
    base = lib.create_material_expression(material, unreal.MaterialExpressionConstant3Vector, -300, 0)
    base.set_editor_property("constant", unreal.LinearColor(*color))
    lib.connect_material_property(base, "", unreal.MaterialProperty.MP_BASE_COLOR)
    rough = lib.create_material_expression(material, unreal.MaterialExpressionConstant, -300, 150)
    rough.set_editor_property("r", roughness)
    lib.connect_material_property(rough, "", unreal.MaterialProperty.MP_ROUGHNESS)
    lib.layout_material_expressions(material)
    lib.recompile_material(material)
    return material


OWNED_LABELS = ("SM_Floor", "SM_Backdrop", "BP_", "SM_Placeholder")


def clear(folder):
    # Also removes strays from older runs of this script that never got a folder path.
    for actor in actor_sub.get_all_level_actors():
        label = str(actor.get_actor_label())
        if str(actor.get_folder_path()) == folder or label.startswith(OWNED_LABELS):
            actor_sub.destroy_actor(actor)


current = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world().get_path_name()
is_open = current.startswith(LEVEL + ".")  # also true for a freshly created, unsaved level
if unreal.EditorAssetLibrary.does_asset_exist(LEVEL):
    if not is_open and not level_sub.load_level(LEVEL):
        raise RuntimeError("could not load " + LEVEL)
elif not is_open:
    if not level_sub.new_level(LEVEL):
        raise RuntimeError("could not create " + LEVEL)

clear(STAGE)
clear(PLACEHOLDER)

# ------------------------------------------------------------------ stage geometry
floor = box("SM_Floor", "Cube", (0, 0, -5), (60, 60, 0.1), solid_material("M_Floor", (0.30, 0.31, 0.33, 1.0), 0.5))
backdrop = box("SM_Backdrop", "Cube", (0, 250, 1500), (60, 0.2, 30), solid_material("M_Backdrop", (0.10, 0.11, 0.13, 1.0), 0.8))

# ------------------------------------------------------------------ lighting
sun = spawn(unreal.DirectionalLight, unreal.Vector(0, 0, 500), "BP_Sun", STAGE,
            unreal.Rotator(pitch=-35, yaw=150, roll=0))
sun.root_component.set_mobility(unreal.ComponentMobility.MOVABLE)
sun.root_component.set_intensity(2.5)
sun.root_component.set_atmosphere_sun_light(True)

sky = spawn(unreal.SkyLight, unreal.Vector(0, 0, 300), "BP_SkyLight", STAGE)
sky.light_component.set_real_time_capture(True)
sky.light_component.set_intensity(2.2)

spawn(unreal.SkyAtmosphere, unreal.Vector(0, 0, 0), "BP_SkyAtmosphere", STAGE)

# Soft boxes aimed at the head: key (front right), fill (front left, weaker), rim (behind).
# Intensities are unitless and unintuitive; these were tuned by measurement at the fixed
# exposure for the assembled MetaHuman with light skin (the East Asian presets): the face reads
# about 0.63 sRGB. Dark-skinned presets (Ada) need about half as much again (20 / 8 / 5, sky 3);
# the light-grey mannequin needed about a thirteenth of that.
softboxes = (
    ("BP_KeyLight", (95, -120, 205), 14.0, (60, 90)),
    ("BP_FillLight", (-120, -105, 165), 5.0, (70, 90)),
    ("BP_RimLight", (35, 115, 215), 4.5, (40, 110)),
)
for label, location, intensity, size in softboxes:
    light = spawn(unreal.RectLight, unreal.Vector(*location), label, STAGE)
    look_at(light, HEAD)
    comp = light.root_component
    comp.set_mobility(unreal.ComponentMobility.MOVABLE)
    comp.set_intensity(intensity)
    comp.set_source_width(float(size[0]))
    comp.set_source_height(float(size[1]))
    comp.set_attenuation_radius(600.0)

# Lock exposure so expression screenshots are comparable frame to frame.
post = spawn(unreal.PostProcessVolume, unreal.Vector(0, 0, 200), "BP_PostProcess", STAGE)
post.set_editor_property("unbound", True)
# A value alone is ignored unless its override flag is set too.
settings = post.get_editor_property("settings")
for name in ("auto_exposure_min_brightness", "auto_exposure_max_brightness"):
    settings.set_editor_property("override_" + name, True)
    settings.set_editor_property(name, 1.0)
post.set_editor_property("settings", settings)

# ------------------------------------------------------------------ camera and player start
# Play is seen through the VR pawn's camera (vr_setup.py), which sits at the player start. The
# portrait camera stays only as a reference for the editor viewport.
camera = spawn(unreal.CineCameraActor, CAMERA_LOCATION, "BP_PortraitCamera", STAGE, CAMERA_ROTATION)
camera.camera_component.set_editor_property("current_focal_length", 50.0)
camera.set_editor_property("auto_activate_for_player", unreal.AutoReceiveInput.DISABLED)

# On the floor, so that in VR the player's feet are on the ground; without a headset the pawn's
# camera is at CAMERA_LOCATION, looking the same way.
start = spawn(unreal.PlayerStart, PLAYER_START, "BP_PlayerStart", STAGE, CAMERA_ROTATION)

if unreal.EditorAssetLibrary.does_asset_exist(vr_setup.GAME_MODE):
    vr_setup.apply_to_level(unreal.load_asset(vr_setup.GAME_MODE))

# ------------------------------------------------------------------ placeholder mannequin (176 cm)
# Only until a MetaHuman has been assembled; after that the real character owns this spot.
if unreal.EditorAssetLibrary.does_asset_exist(METAHUMAN_BLUEPRINT):
    print("[SceneBuild] MetaHuman present, no placeholder mannequin")
else:
    neutral = solid_material("M_Placeholder", (0.45, 0.45, 0.47, 1.0), 0.6)

    def placeholder(label, shape, location, scale):
        actor = spawn(unreal.StaticMeshActor, unreal.Vector(*location), label, PLACEHOLDER)
        actor.static_mesh_component.set_static_mesh(unreal.load_asset("/Engine/BasicShapes/" + shape))
        actor.set_actor_scale3d(unreal.Vector(*scale))
        actor.static_mesh_component.set_material(0, neutral)
        return actor

    placeholder("SM_PlaceholderTorso", "Cylinder", (0, 0, 118), (0.60, 0.42, 0.66))   # 60 x 42 cm, z 85..151
    placeholder("SM_PlaceholderLegs", "Cylinder", (0, 0, 43), (0.40, 0.30, 0.86))     # z 0..86
    placeholder("SM_PlaceholderNeck", "Cylinder", (0, 0, 151), (0.13, 0.13, 0.14))
    placeholder("SM_PlaceholderHead", "Sphere", (0, 0, 163), (0.21, 0.24, 0.26))      # ~21 x 24 x 26 cm

# ------------------------------------------------------------------ persist
maps = unreal.get_default_object(unreal.GameMapsSettings)
level_path = unreal.SoftObjectPath(LEVEL + ".L_DigitalHuman")
maps.set_editor_property("editor_startup_map", level_path)
maps.set_editor_property("game_default_map", level_path)

config_key = level_sub.get_active_viewport_config_key()
level_sub.set_level_viewport_camera_info(CAMERA_LOCATION, CAMERA_ROTATION, config_key)
# Match the editor viewport to the 50 mm lens (36 mm sensor: 2*atan(18/50)) and hide editor
# sprites, so MCP screenshots show the framing the portrait camera actually sees.
level_sub.set_level_viewport_fov(39.6, config_key)
unreal.SystemLibrary.execute_console_command(
    unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world(), "ShowFlag.Sprites 0")
level_sub.editor_invalidate_viewports()

unreal.EditorAssetLibrary.save_directory("/Game/" + STAGE, only_if_is_dirty=False, recursive=True)
if not level_sub.save_current_level():
    raise RuntimeError("failed to save " + LEVEL)

print("STAGE_OK level={} actors={}".format(LEVEL, len(actor_sub.get_all_level_actors())))
