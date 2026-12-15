"""Sets up VR for the project. Safe to run again.

Creates (or updates) two Blueprints in /Game/VR and applies them to the level:

  BP_VRPawn      the player in VR: a root that stands on the floor, a camera locked to the
                 headset, and a motion-controller component per hand with a small cube as a
                 marker. This engine version (5.8.4) has no XR Origin component; a plain scene
                 component as the root does that job. With no headset running, the same camera
                 shows the game from eye height, so desktop Play still works.
  BP_VRGameMode  makes the game spawn BP_VRPawn.

In the level, the PlayerStart is moved onto the floor 1.75 m in front of the digital human and
the portrait camera stops taking over the view (it would freeze the picture in VR). Without a
headset the game is seen through the pawn's camera, placed exactly where the portrait camera
was, so the framing does not change.

The OpenXR plugin itself is enabled in DigitalHuman.uproject, not here.
"""
import unreal

FOLDER = "/Game/VR"
PAWN = FOLDER + "/BP_VRPawn"
GAME_MODE = FOLDER + "/BP_VRGameMode"
PLAYER_START_LABEL = "BP_PlayerStart"
PORTRAIT_CAMERA_LABEL = "BP_PortraitCamera"

PLAYER_START = unreal.Vector(0.0, -175.0, 0.0)   # on the floor, 1.75 m in front of her
FACING = unreal.Rotator(yaw=90.0)                # she faces -Y, so the player looks along +Y
DESKTOP_EYE_HEIGHT = 158.0                       # the portrait camera's height
DESKTOP_FOV = 39.6                               # 50 mm on a 36 mm sensor: the portrait lens

subsystems = unreal.get_engine_subsystem(unreal.SubobjectDataSubsystem)
data_library = unreal.SubobjectDataBlueprintFunctionLibrary


def blueprint(name, parent_class):
    path = FOLDER + "/" + name
    if unreal.EditorAssetLibrary.does_asset_exist(path):
        return unreal.load_asset(path)
    factory = unreal.BlueprintFactory()
    factory.set_editor_property("parent_class", parent_class)
    asset = unreal.AssetToolsHelpers.get_asset_tools().create_asset(name, FOLDER, unreal.Blueprint, factory)
    if asset is None:
        raise RuntimeError("could not create " + path)
    return asset


def handle_of(bp, name):
    for handle in subsystems.k2_gather_subobject_data_for_blueprint(bp):
        data = subsystems.k2_find_subobject_data_from_handle(handle)
        if str(data_library.get_variable_name(data)) == name:
            return handle
    return None


def component(bp, name, component_class, parent_name):
    """The handle of the named component, adding it under parent_name if it does not exist."""
    handle = handle_of(bp, name)
    if handle:
        return handle
    params = unreal.AddNewSubobjectParams()
    params.set_editor_property("parent_handle", handle_of(bp, parent_name))
    params.set_editor_property("new_class", component_class)
    params.set_editor_property("blueprint_context", bp)
    handle, reason = subsystems.add_new_subobject(params)
    if not handle:
        raise RuntimeError("could not add {} to {}: {}".format(name, bp.get_name(), reason))
    subsystems.rename_subobject(handle, name)
    return handle


def template(bp, name):
    return data_library.get_associated_object(
        subsystems.k2_find_subobject_data_from_handle(handle_of(bp, name)))


def build_pawn():
    bp = blueprint("BP_VRPawn", unreal.Pawn)
    # A new Blueprint comes with "DefaultSceneRoot"; use it instead of adding a second root.
    if not handle_of(bp, "XRRoot"):
        default = handle_of(bp, "DefaultSceneRoot")
        if default:
            subsystems.rename_subobject(default, "XRRoot")
        else:
            actor_handle = subsystems.k2_gather_subobject_data_for_blueprint(bp)[0]
            params = unreal.AddNewSubobjectParams()
            params.set_editor_property("parent_handle", actor_handle)
            params.set_editor_property("new_class", unreal.SceneComponent)
            params.set_editor_property("blueprint_context", bp)
            handle, reason = subsystems.add_new_subobject(params)
            if not handle:
                raise RuntimeError("could not add the root: {}".format(reason))
            subsystems.make_new_scene_root(actor_handle, handle, bp)
            subsystems.rename_subobject(handle, "XRRoot")

    component(bp, "VRCamera", unreal.CameraComponent, "XRRoot")
    for side in ("Left", "Right"):
        component(bp, "Hand" + side, unreal.MotionControllerComponent, "XRRoot")
        component(bp, "Hand" + side + "Mesh", unreal.StaticMeshComponent, "Hand" + side)

    # Locked to the headset: its transform is replaced by the headset pose in VR. The height
    # and lens only matter in desktop Play, where there is no headset pose to use.
    camera = template(bp, "VRCamera")
    camera.set_editor_property("lock_to_hmd", True)
    camera.set_editor_property("field_of_view", DESKTOP_FOV)
    camera.set_editor_property("relative_location", unreal.Vector(0.0, 0.0, DESKTOP_EYE_HEIGHT))
    for side in ("Left", "Right"):
        template(bp, "Hand" + side).set_editor_property("motion_source", side)
        marker = template(bp, "Hand" + side + "Mesh")
        marker.set_editor_property("static_mesh", unreal.load_asset("/Engine/BasicShapes/Cube"))
        marker.set_editor_property("relative_scale3d", unreal.Vector(0.04, 0.04, 0.04))
        marker.set_collision_profile_name("NoCollision")
    unreal.BlueprintEditorLibrary.compile_blueprint(bp)
    return bp


def build_game_mode(pawn):
    bp = blueprint("BP_VRGameMode", unreal.GameModeBase)
    unreal.BlueprintEditorLibrary.compile_blueprint(bp)
    unreal.get_default_object(bp.generated_class()).set_editor_property(
        "default_pawn_class", pawn.generated_class())
    unreal.BlueprintEditorLibrary.compile_blueprint(bp)
    used = unreal.get_default_object(bp.generated_class()).get_editor_property("default_pawn_class")
    if used != pawn.generated_class():
        raise RuntimeError("the game mode did not keep the pawn class")
    return bp


def apply_to_level(game_mode):
    """Points the level at the game mode and places the player start. Called again by
    build_simple_scene.py, which recreates the player start from scratch."""
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    settings = unreal.GameplayStatics.get_actor_of_class(world, unreal.WorldSettings)
    settings.set_editor_property("default_game_mode", game_mode.generated_class())

    actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    start = None
    for actor in actors.get_all_level_actors():
        label = str(actor.get_actor_label())
        if label == PORTRAIT_CAMERA_LABEL:
            # With a headset the view has to follow the player's head, not sit still here.
            actor.set_editor_property("auto_activate_for_player", unreal.AutoReceiveInput.DISABLED)
        if label == PLAYER_START_LABEL:
            start = actor
    if start is None:
        start = actors.spawn_actor_from_class(unreal.PlayerStart, PLAYER_START, FACING)
        start.set_actor_label(PLAYER_START_LABEL)
        start.set_folder_path("Stage")
    start.set_actor_location_and_rotation(PLAYER_START, FACING, False, False)


def save():
    unreal.EditorAssetLibrary.save_directory(FOLDER, only_if_is_dirty=False, recursive=True)
    if not unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).save_current_level():
        raise RuntimeError("could not save the level")


def main():
    pawn = build_pawn()
    game_mode = build_game_mode(pawn)
    apply_to_level(game_mode)
    save()
    print("VR_OK pawn={} game_mode={} player_start={}".format(
        PAWN, GAME_MODE, tuple(round(v) for v in PLAYER_START.to_tuple())))


if __name__ == "__main__":
    main()
