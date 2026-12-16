"""数字人表情：编辑器里的“数字人”菜单和工具栏“表情”下拉按钮，以及它们调用的函数。

init_unreal.py 在编辑器启动时调用 register()。点一下菜单或按钮，直接在编辑器进程里切换
表情（不经过外部程序），所以没有延迟。表情只有在“播放”或“模拟”运行时才会动。

同一个菜单里的“VR 与混合现实”一栏是给头显用的：查看头显状态、把追踪原点设到地面、
查看和开关透视。VR 玩家本身由 vr_setup.py 搭出来。
"""
import unreal

ACTOR_LABEL = "BP_DigitalHuman"
MESH_HINT = "face"
OWNER = "DigitalHumanExpressions"
TEMPLATE = "/MetaHumanCharacter/Optional/Animation/TemplateAnimations/"
POSTPROCESS = "/MetaHumanCharacter/Face/ABP_Face_PostProcess"  # curves only move the face through this
# name: (single-frame pose, animated loop), both engine-shipped
EMOTIONS = {
    "idle": ("Technical_Loops/Idle/mhc_mh001_fmn_f_idle",
             "Technical_Loops/Idle/mhc_mh001_fmn_f_idle"),
    "happy": ("Facial_Poses/Happy/mhc_mh002_fmn_f_gpf_happy_s001",
              "Expression_Loops/HappyA/mhc_mh002_fmn_f_facialloop_happy_f_s001"),
    "sad": ("Facial_Poses/Sad/mhc_mh002_fmn_f_gpf_sad_s001",
            "Expression_Loops/SadA/mhc_mh002_fmn_f_facialloop_sad_f_s001"),
    "fear": ("Facial_Poses/Fear/mhc_mh002_fmn_f_gpf_fear_s001",
             "Expression_Loops/FearA/mhc_mh002_fmn_f_facialloop_fear_f_s001"),
    "surprise": ("Facial_Poses/Surprise/mhc_mh002_fmn_f_gpf_surprise_s001",
                 "Expression_Loops/SurpriseA/mhc_mh002_fmn_f_facialloop_surprise_f_s001"),
    "anger": ("Facial_Poses/Anger/mhc_mh002_fmn_f_gpf_anger_s001",
              "Expression_Loops/AngerA/mhc_mh002_fmn_f_facialloop_angry_f_s001"),
}
LABELS = {"idle": "待机", "happy": "开心", "sad": "悲伤", "fear": "恐惧", "surprise": "惊讶", "anger": "愤怒"}
FACE_VIEW = (0.0, -90.0, 164.0)  # camera position for a head close-up, looking along +Y
STAGE_VIEW = (0.0, -175.0, 158.0)
TOOLBAR_ICON = "Icons.SkeletalMesh"  # a brush of the editor's "EditorStyle" style set

_registered = False
_cache = {"world": None, "component": None}


# ------------------------------------------------------------------ what the buttons do

def _running_world():
    return unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_game_world()


def _face():
    """The character's face component in the running world, or None with a message."""
    world = _running_world()
    if world is None:
        unreal.EditorDialog.show_message(
            "数字人表情",
            "表情只有在“播放”或“模拟”运行时才会动。\n\n请先点编辑器工具栏的“播放”或“模拟”，再选表情。",
            unreal.AppMsgType.OK, unreal.AppReturnType.OK)
        return None
    if _cache["world"] != world:
        _cache["world"] = None
        for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
            if str(actor.get_actor_label()) != ACTOR_LABEL:
                continue
            for component in actor.get_components_by_class(unreal.SkeletalMeshComponent):
                asset = component.skeletal_mesh_asset
                if asset and MESH_HINT in asset.get_name().lower():
                    _cache["world"], _cache["component"] = world, component
                    break
        if _cache["world"] is None:
            unreal.log_warning("[DigitalHuman] no face component found on " + ACTOR_LABEL)
    return _cache["component"]


def _play(name, single_frame):
    component = _face()
    if component is None:
        return
    asset = unreal.load_asset(TEMPLATE + EMOTIONS[name][0 if single_frame else 1])
    if component.get_post_process_instance() is None:
        component.set_override_post_process_anim_bp(
            unreal.load_asset(POSTPROCESS).generated_class(), True)
    if component.get_editor_property("animation_mode") != unreal.AnimationMode.ANIMATION_SINGLE_NODE:
        component.set_animation_mode(unreal.AnimationMode.ANIMATION_SINGLE_NODE)
    component.set_animation(asset)
    component.set_position(0.0, False)
    component.play(True)
    unreal.log("[DigitalHuman] expression: {}{}".format(name, " (pose)" if single_frame else ""))


def emotion(name):
    """Animated loop, about 10 seconds with blinks and small movements."""
    _play(name, False)


def pose(name):
    """Single-frame pose: stronger and easier to compare."""
    _play(name, True)


def idle():
    emotion("idle")


def happy():
    emotion("happy")


def sad():
    emotion("sad")


def fear():
    emotion("fear")


def surprise():
    emotion("surprise")


def anger():
    emotion("anger")


# ------------------------------------------------------------------ body

def body(command, **arguments):
    """Runs one interface command from the menu, so the body can be tried by hand."""
    import digital_human_api as api
    result = api.call(command, **arguments)
    unreal.log("[DigitalHuman] " + api.report(result))
    if not result["ok"] and result["error"]["code"] == "not_running":
        _running_or_dialog("身体动作")
        return
    if result["ok"]:
        details = {k: v for k, v in result.items() if k not in ("ok", "command", "error", "warnings")}
        text = " ".join("{} = {}".format(k, v) for k, v in sorted(details.items())) or "已完成"
        text += "".join("\n" + warning for warning in result["warnings"])
    else:
        text = "{}: {}".format(result["error"]["code"], result["error"]["message"])
    _show(text)


# ------------------------------------------------------------------ VR and mixed reality

STAGE_LABELS = ("SM_Floor", "SM_Backdrop", "BP_SkyAtmosphere")  # hidden while passthrough is on


def _show(text):
    """On screen while running (the headset shows it too), and in the log."""
    unreal.log("[DigitalHuman] " + text.replace("\n", " | "))
    world = _running_world()
    if world is not None:
        unreal.SystemLibrary.print_string(world, text, print_to_screen=True, print_to_log=False,
                                          duration=12.0, text_color=unreal.LinearColor(1.0, 0.95, 0.4))


def _running_or_dialog(title):
    world = _running_world()
    if world is None:
        unreal.EditorDialog.show_message(
            title,
            "这些命令只在运行时有效。\n\n先在“播放”按钮旁的小箭头里选 VR Preview（没有头显时直接点“播放”），再选一次。",
            unreal.AppMsgType.OK, unreal.AppReturnType.OK)
    return world


def _passthrough(title):
    library = getattr(unreal, "OpenXRBlueprintFunctionLibrary", None)  # from the OpenXR plugin
    if library is None:
        unreal.EditorDialog.show_message(
            title, "OpenXR 插件没有加载。\n\n在工程文件里启用 OpenXR 后重启编辑器。",
            unreal.AppMsgType.OK, unreal.AppReturnType.OK)
    return library


def _mode_name(mode):
    return str(mode).split(".")[-1].split(":")[0].strip("<> ")


def vr_status():
    """Headset connection and tracking origin."""
    if _running_or_dialog("VR：头显状态") is None:
        return
    library = unreal.HeadMountedDisplayFunctionLibrary
    _show("头显已连接: {}\n头显已启用: {}\n设备: {}\n追踪原点: {}".format(
        "是" if library.is_head_mounted_display_connected() else "否",
        "是" if library.is_head_mounted_display_enabled() else "否",
        library.get_hmd_device_name(), _mode_name(library.get_tracking_origin())))


def vr_floor():
    """Tracking origin on the floor, so the player's feet are on the ground of the level."""
    if _running_or_dialog("VR：追踪原点") is None:
        return
    unreal.HeadMountedDisplayFunctionLibrary.set_tracking_origin(unreal.HMDTrackingOrigin.LOCAL_FLOOR)
    vr_status()


def mr_report():
    """What the headset's runtime allows for passthrough right now."""
    if _running_or_dialog("混合现实") is None or _passthrough("混合现实") is None:
        return
    library = unreal.OpenXRBlueprintFunctionLibrary
    supported = [_mode_name(mode) for mode in library.get_supported_environment_blend_modes()]
    _show("支持的混合方式: {}\n当前: {}\nalpha 反转: {}".format(
        ", ".join(supported) or "无", _mode_name(library.get_environment_blend_mode()),
        "是" if library.is_composition_layer_inverted_alpha_enabled() else "否"))


def mr_set(on):
    """On: the real room behind her, the stage hidden. Off: back to the virtual stage."""
    world = _running_or_dialog("混合现实")
    if world is None or _passthrough("混合现实") is None:
        return
    for command in (("xr.OpenXRInvertAlpha 1", "r.PostProcessing.PropagateAlpha 2") if on
                    else ("xr.OpenXRInvertAlpha 0", "r.PostProcessing.PropagateAlpha 0")):
        unreal.SystemLibrary.execute_console_command(world, command)
    library = unreal.OpenXRBlueprintFunctionLibrary
    library.set_environment_blend_mode(
        unreal.OpenXREnvironmentBlendMode.ALPHA_BLEND if on else unreal.OpenXREnvironmentBlendMode.OPAQUE)
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        if str(actor.get_actor_label()) in STAGE_LABELS:
            actor.set_actor_hidden_in_game(on)
    unreal.log("[DigitalHuman] mixed reality {}".format("on" if on else "off"))
    mr_report()


def _floor_origin_when_running():
    """Puts the tracking origin on the floor once a session starts on a headset. This engine
    version has no XR Origin component to do it. Editor only: a packaged build has no Python,
    so BP_VRPawn has to do the same in its own BeginPlay."""
    state = {"world": None, "done": False}

    def tick(_delta):
        world = _running_world()
        if world is None:
            state["world"], state["done"] = None, False
            return
        library = unreal.HeadMountedDisplayFunctionLibrary
        if state["done"] or not library.is_head_mounted_display_enabled():
            return
        library.set_tracking_origin(unreal.HMDTrackingOrigin.LOCAL_FLOOR)
        state["done"] = True
        unreal.log("[DigitalHuman] VR session on {}: tracking origin set to the floor".format(
            library.get_hmd_device_name()))

    unreal.register_slate_post_tick_callback(tick)


def _view(where):
    level = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
    key = level.get_active_viewport_config_key()
    level.set_level_viewport_camera_info(unreal.Vector(*where), unreal.Rotator(yaw=90), key)
    level.editor_invalidate_viewports()


def face_view():
    _view(FACE_VIEW)


def stage_view():
    _view(STAGE_VIEW)


def simulate():
    """Close-up of the face in Simulate, which keeps the editor viewport as the camera."""
    _view(FACE_VIEW)
    unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).editor_play_simulate()
    _start_idle_when_running()


def stop():
    unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).editor_request_end_play()


def _start_idle_when_running():
    """Once the running world is up, start the idle loop so she is never frozen."""
    state = {"handle": None, "ticks": 0}

    def tick(_delta):
        if _running_world() is None:
            return
        state["ticks"] += 1
        if state["ticks"] < 5:
            return
        unreal.unregister_slate_post_tick_callback(state["handle"])
        idle()

    state["handle"] = unreal.register_slate_post_tick_callback(tick)


# ------------------------------------------------------------------ editor UI

def _command(code):
    return "import digital_human_commands as c; " + code


def _entry(name, label, code):
    entry = unreal.ToolMenuEntry(name=name, type=unreal.MultiBlockType.MENU_ENTRY)
    entry.set_label(label)
    entry.set_string_command(unreal.ToolMenuStringCommandType.PYTHON, "None", _command(code))
    return entry


def _fill(menu):
    menu.add_section("Run", "运行")
    menu.add_menu_entry("Run", _entry("Simulate", "进入模拟（脸部特写）", "c.simulate()"))
    menu.add_menu_entry("Run", _entry("Stop", "结束模拟 / 播放", "c.stop()"))
    menu.add_menu_entry("Run", _entry("FaceView", "脸部特写视角", "c.face_view()"))
    menu.add_menu_entry("Run", _entry("StageView", "舞台全景视角", "c.stage_view()"))
    menu.add_section("Emotions", "表情（循环动画）")
    for name in ("idle", "happy", "sad", "fear", "surprise", "anger"):
        menu.add_menu_entry("Emotions", _entry("Loop_" + name, LABELS[name], "c.emotion('{}')".format(name)))
    menu.add_section("Poses", "单帧姿势（更夸张）")
    for name in ("happy", "sad", "fear", "surprise", "anger"):
        menu.add_menu_entry("Poses", _entry("Pose_" + name, LABELS[name], "c.pose('{}')".format(name)))
    menu.add_section("Body", "身体（骨骼控制）")
    menu.add_menu_entry("Body", _entry("BodyStand", "站到自然站姿", "c.body('stand')"))
    menu.add_menu_entry("Body", _entry("BodyNod", "点头", "c.body('play_action', name='nod')"))
    menu.add_menu_entry("Body", _entry("BodyShake", "摇头", "c.body('play_action', name='shake_head')"))
    menu.add_menu_entry("Body", _entry("BodyWave", "挥手", "c.body('play_action', name='wave')"))
    menu.add_menu_entry("Body", _entry("BodyOffer", "伸手（准备握手）", "c.body('play_action', name='offer_hand')"))
    menu.add_menu_entry("Body", _entry("BodyWalk", "向前走一米（走路动画）", "c.body('move_to', x=100, y=0)"))
    menu.add_menu_entry("Body", _entry("BodyFace", "转回最初的朝向", "c.body('turn_to', yaw_deg=0)"))
    menu.add_section("VR", "VR 与混合现实")
    menu.add_menu_entry("VR", _entry("VRStatus", "头显状态", "c.vr_status()"))
    menu.add_menu_entry("VR", _entry("VRFloor", "追踪原点设为地面", "c.vr_floor()"))
    menu.add_menu_entry("VR", _entry("MRReport", "混合现实：查看支持情况", "c.mr_report()"))
    menu.add_menu_entry("VR", _entry("MROn", "混合现实：开（隐藏舞台）", "c.mr_set(True)"))
    menu.add_menu_entry("VR", _entry("MROff", "混合现实：关", "c.mr_set(False)"))


def register_main_menu():
    """Menu bar: a "数字人" menu at the end of the bar."""
    main = unreal.ToolMenus.get().find_menu("MainFrame.MainMenu")
    _fill(main.add_sub_menu(OWNER, "DigitalHuman", "DigitalHumanExpressions", "数字人", "表情测试"))


def register_toolbar():
    """Level editor toolbar, right end: an "表情" button that opens the same items.

    A toolbar button without a valid icon is not drawn at all, so the icon is required.
    """
    menus = unreal.ToolMenus.get()
    combo = unreal.ToolMenuEntry(name="DigitalHumanExpressions", type=unreal.MultiBlockType.TOOL_BAR_COMBO_BUTTON)
    combo.set_label("表情")
    combo.set_tool_tip("切换数字人的表情（先点“播放”或“模拟”）")
    combo.set_icon("EditorStyle", TOOLBAR_ICON)
    menus.find_menu("LevelEditor.LevelEditorToolbar.User").add_menu_entry("DigitalHuman", combo)
    _fill(menus.extend_menu("LevelEditor.LevelEditorToolbar.User.DigitalHumanExpressions"))
    menus.refresh_all_widgets()


def register():
    """Adds the menu and the toolbar button. Safe to call more than once."""
    global _registered
    if _registered:
        return
    register_main_menu()
    register_toolbar()
    _floor_origin_when_running()
    _registered = True
    unreal.log("[DigitalHuman] expression menus registered")
