"""Creates and assembles the project's MetaHuman, then places it on the stage.

Prerequisites:
  * "MetaHuman Creator Core Data" installed for UE 5.8 through the Epic Games Launcher
    (Library > 5.8 > Options). It adds Engine/Plugins/MetaHuman/MetaHumanCharacter/Content/Optional
    (presets, wardrobe, grooms, synthesis data). Without it this script stops at the first check.
  * The editor started from the Launcher (工具 > Unreal Engine 5.8.4 > 启动 > 项目浏览器 > open the
    project), which hands it the Epic exchange code. Starting UnrealEditor.exe directly leaves it
    without credentials and the cloud requests fail with EOS_InvalidAuth.
  * Someone at the machine for the first cloud request: it starts an Epic device-code sign-in,
    which opens epicgames.com/id/login?user_code=... in the default browser. The code is valid for
    10 minutes; when it expires the request fails and the script has to be run again.

A preset copy arrives unrigged and without textures, so auto-rigging and texture synthesis always
run in the Epic cloud and always need that sign-in. The requests block until they complete, and the
editor answers no tool calls meanwhile, so run this script in the background with a long client
timeout:  UE_MCP_TIMEOUT=1800 python <workspace>/tools/ue.py py <this file>

The stages mirror the plugin's own test_assembly in
Engine/Plugins/MetaHuman/MetaHumanCharacter/Content/Python/test_character_assembly.py.
All stages ran through on 2026-12-10 (rig 54 s, textures 47 s, assembly about 3 minutes).

The preset to build is set in digital_human_config.py, which the stage scripts share.
"""
from contextlib import contextmanager

import unreal

import digital_human_config

PRESET = digital_human_config.PRESET  # name under /MetaHumanCharacter/Optional/Presets, or None
CHARACTERS_DIR = "/Game/Characters/MetaHumans"
CHARACTER_NAME = digital_human_config.CHARACTER_NAME
BUILD_ROOT = "/Game/MetaHumans"  # the build unpacks the character's assets in a subfolder of this
COMMON_PATH = "/Game/MetaHumans/Common"
# JOINTS_ONLY drives the face through curves and Control Rig, the same path the engine's template
# expressions use (see docs/数字人项目现状与下一步.md). JOINTS_AND_BLEND_SHAPES adds wrinkle blend
# shapes but needs about 10 GiB of free RAM for the full rig, which this machine does not have.
RIG_TYPE = unreal.MetaHumanRigType.JOINTS_ONLY
PIPELINE = unreal.MetaHumanDefaultPipelineType.OPTIMIZED  # real-time UE target (CINE for film quality)
QUALITY = unreal.MetaHumanQualityLevel.MEDIUM
ACTOR_LABEL = "BP_DigitalHuman"
FACING_YAW = 180.0  # measured: the assembled Blueprint faces +Y as authored, so this turns it towards -Y and the camera
REMOVE_PLACEHOLDER = True  # the real character replaces the mannequin in the "Placeholder" folder
MIN_FREE_GIB = 8.0  # last-line guard; the plugin wants 10 GiB for assembly and this machine runs close to its limit
WARDROBE = []  # (slot_name, asset_path) pairs added after rigging, e.g. a hair groom for a blank character

assets = unreal.EditorAssetLibrary
actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)


def step(text):
    unreal.log("[MetaHumanPipeline] " + text)
    print("[MetaHumanPipeline] " + text)


@contextmanager
def editing(subsystem, character):
    """The character must be the one open for editing, and only one editor may hold it."""
    if subsystem.is_object_added_for_editing(character):
        # left behind by an interrupted run of this script in the same editor session
        subsystem.remove_object_to_edit(character)
    if not subsystem.try_add_object_to_edit(character):
        raise RuntimeError(
            "{} is open in the MetaHuman Creator window; close its tab and run again".format(CHARACTER_NAME))
    try:
        yield
    finally:
        if subsystem.is_object_added_for_editing(character):
            subsystem.remove_object_to_edit(character)


def ensure_character():
    path = "{}/{}".format(CHARACTERS_DIR, CHARACTER_NAME)
    if assets.does_asset_exist(path):
        return unreal.load_asset(path)
    if PRESET is None:
        return unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            CHARACTER_NAME, CHARACTERS_DIR, unreal.MetaHumanCharacter,
            unreal.new_object(unreal.MetaHumanCharacterFactoryNew))
    source = "/MetaHumanCharacter/Optional/Presets/{}".format(PRESET)
    if not assets.does_asset_exist(source):
        raise RuntimeError("preset {} not found; install 'MetaHuman Creator Core Data'".format(source))
    if not assets.duplicate_asset(source, path):
        raise RuntimeError("could not copy {} to {}".format(source, path))
    return unreal.load_asset(path)


def request(call, text):
    """Blocking cloud request; the editor does not answer tool calls until it returns."""
    step(text)
    call()
    step("finished: " + text)


def free_physical_gib():
    """RAM available to the editor right now, in GiB (Windows)."""
    import ctypes

    class MemoryStatusEx(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

    status = MemoryStatusEx()
    status.dwLength = ctypes.sizeof(MemoryStatusEx)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise OSError("GlobalMemoryStatusEx failed")
    return status.ullAvailPhys / 2.0 ** 30


def guard_assemble_memory():
    """Stop before the build step when an out-of-memory editor crash would be likely.

    The plugin itself warns below 10 GiB of free memory. Rigging and textures are already saved
    at this point, so closing other programs and running the script again resumes here without
    touching the cloud.
    """
    free = free_physical_gib()
    step("free memory before assembling: {:.1f} GiB".format(free))
    if free < MIN_FREE_GIB:
        raise RuntimeError(
            "only {:.1f} GiB of RAM free, assembling a MetaHuman wants at least 10 GiB. Close "
            "other programs and run the script again; the cloud stages are already done and will "
            "be skipped".format(free))


def make_buildable(subsystem, character):
    """A character can only be assembled once it is rigged and has high-resolution textures."""
    # Everything here, including the buildability check, needs the character open for editing:
    # closed, its data is unloaded and can_build_meta_human only reports "character data not loaded".
    with editing(subsystem, character):
        if subsystem.can_build_meta_human(character):
            step("character is already rigged and textured")
            return
        params = unreal.MetaHumanCharacterAutoRiggingRequestParams()
        params.blocking = True
        params.rig_type = RIG_TYPE
        request(lambda: subsystem.request_auto_rigging(character, params),
                "auto-rigging in the cloud (the first request of a session opens the Epic sign-in page)")
        textures = unreal.MetaHumanCharacterTextureRequestParams()
        textures.blocking = True
        request(lambda: subsystem.request_texture_sources(character, textures),
                "texture synthesis in the cloud")
        if not character.has_high_resolution_textures:
            raise RuntimeError("texture request finished but the character has no high-resolution textures")
        for slot_name, asset_path in WARDROBE:
            item = unreal.load_asset(asset_path)
            character.internal_collection.try_add_item_from_wardrobe_item(slot_name, item)
        if not subsystem.can_build_meta_human(character, log_error=True):
            raise RuntimeError("character is still not buildable; the reason is in the Output Log")


def character_blueprint_path():
    return "{}/{}/BP_{}".format(BUILD_ROOT, CHARACTER_NAME, CHARACTER_NAME)


def assemble(subsystem, character):
    params = unreal.MetaHumanCharacterEditorBuildParameters()
    params.pipeline_type = PIPELINE
    params.pipeline_quality = QUALITY
    params.absolute_build_path = BUILD_ROOT
    params.common_folder_path = COMMON_PATH
    params.enable_wardrobe_item_validation = True
    with editing(subsystem, character):
        step("assembling under {} (this can take several minutes)".format(BUILD_ROOT))
        try:
            subsystem.build_meta_human(character=character, params=params)
        except RuntimeError as error:
            # The call also raises for errors logged while the engine copies its control rigs into
            # the project ("Cannot break link ..." on 5.8.4), after "assembly succeeded" was logged
            # and with a working character built. The character Blueprint is the proof either way.
            if not assets.does_asset_exist(character_blueprint_path()):
                raise
            step("build logged errors but produced the character; continuing. Last error: {}".format(
                str(error).strip().splitlines()[-1][:200]))
    if not assets.save_directory(BUILD_ROOT, only_if_is_dirty=False, recursive=True):
        raise RuntimeError("could not save the assembled assets under " + BUILD_ROOT)


def character_blueprint():
    """The assembled character actor: the Blueprint nearest the root of the build folder."""
    if assets.does_asset_exist(character_blueprint_path()):
        return unreal.load_asset(character_blueprint_path())
    # Listed from the project root because list_assets on some folder paths returns only the folder.
    blueprints = []
    for path in assets.list_assets("/Game", recursive=True, include_folder=False):
        if not path.startswith(BUILD_ROOT + "/") or path.startswith(COMMON_PATH + "/"):
            continue
        if str(assets.find_asset_data(path).asset_class_path.asset_name) == "Blueprint":
            blueprints.append(path)
    if not blueprints:
        raise RuntimeError("no character Blueprint found under " + BUILD_ROOT)
    depth = min(p.count("/") for p in blueprints)
    top = sorted(p for p in blueprints if p.count("/") == depth)
    named = [p for p in top if PRESET.lower() in p.rsplit("/", 1)[1].split(".")[0].lower()]
    chosen = (named or top)[0]
    step("character Blueprints found: {}; using {}".format(top, chosen))
    return unreal.load_asset(chosen)


def place_on_stage(blueprint):
    for actor in actors.get_all_level_actors():
        if actor.get_actor_label() == ACTOR_LABEL:
            actors.destroy_actor(actor)
        elif REMOVE_PLACEHOLDER and str(actor.get_folder_path()) == "Placeholder":
            actors.destroy_actor(actor)
    actor = actors.spawn_actor_from_object(blueprint, unreal.Vector(0, 0, 0), unreal.Rotator(yaw=FACING_YAW))
    actor.set_actor_label(ACTOR_LABEL)
    actor.set_folder_path("Characters")
    meshes = [c.skeletal_mesh_asset.get_name() for c in actor.get_components_by_class(unreal.SkeletalMeshComponent)
              if c.skeletal_mesh_asset]
    step("placed {} on the stage at the origin; skeletal meshes: {}".format(blueprint.get_name(), meshes))


def main():
    subsystem = unreal.get_editor_subsystem(unreal.MetaHumanCharacterEditorSubsystem)
    character = ensure_character()
    if not isinstance(character, unreal.MetaHumanCharacter):
        raise RuntimeError("expected a MetaHumanCharacter asset, got " + character.get_class().get_name())
    step("character asset ready: " + character.get_path_name())
    make_buildable(subsystem, character)
    assets.save_loaded_asset(character)
    guard_assemble_memory()
    assemble(subsystem, character)
    place_on_stage(character_blueprint())
    level = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    if not level.save_current_level():
        raise RuntimeError("failed to save the level")
    step("done")


main()
