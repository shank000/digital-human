"""数字人骨骼控制层：用 MetaHuman 自带的控制绑定（Control Rig）驱动全身骨骼。

全身骨骼的控制方法（团队仓库 docs/02-数字人控制方式.md 有完整说明）：
  - 身体：/Game/MetaHumans/Common/Common/MetaHuman_ControlRig，160 个控制器对应 349 根骨骼；
  - 脸部：/Game/MetaHumans/Common/Face/Face_ControlBoard_CtrlRig，175 个控制器加表情曲线。
控制器由 ControlRigComponent 在运行时承载：attach() 把它加到角色身上之后，这块网格就不再播放动画片段，
完全跟随控制器；detach() 拆掉后网格恢复原状。程序只改控制器的值，解算骨骼是绑定的事。

两条硬规则（都是实测得出的）：
  1. 运行时临时加的组件只能调函数，不能用 set_editor_property 改属性。改属性会让编辑器重跑角色的构造
     脚本，运行时加的组件会被全部删掉。
  2. 控制绑定接管的网格不能再挂后处理动画蓝图，否则手臂会被拉歪（身体的 ABP_Body_PostProcess 就是）。
"""
import math

import unreal

ACTOR_LABEL = "BP_DigitalHuman"
BODY_RIG = "/Game/MetaHumans/Common/Common/MetaHuman_ControlRig"
FACE_RIG = "/Game/MetaHumans/Common/Face/Face_ControlBoard_CtrlRig"
BODY_POSTPROCESS = "/MetaHumanCharacter/Body/ABP_Body_PostProcess"
# part -> (rig asset, name of the skeletal mesh it drives)
RIGS = {"body": (BODY_RIG, "Body"), "face": (FACE_RIG, "Face")}
SPACE = unreal.ControlRigComponentSpace
DIRECTION = unreal.ControlRigComponentMapDirection

_rest = {}        # part -> {control: local transform at rest}, filled when the rig is attached
_attached = {}    # the parts whose rest pose and post-process were set up in this session
_components = {}  # part -> the rig component we added last


# ------------------------------------------------------------------ finding things

def game_world():
    return unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_game_world()


def character(world=None):
    world = world if world is not None else game_world()
    if world is None:
        return None
    for actor in unreal.GameplayStatics.get_all_actors_of_class(world, unreal.Actor):
        if str(actor.get_actor_label()) == ACTOR_LABEL:
            return actor
    return None


def components(actor, cls):
    return {c.get_name(): c for c in actor.get_components_by_class(cls)}


def mesh(part):
    actor = character()
    if actor is None:
        raise RuntimeError("the character only moves while Play or Simulate is running")
    return components(actor, unreal.SkeletalMeshComponent)[RIGS[part][1]]


def rig_component(part="body"):
    """The rig component of this part, or None when the rig is not attached. Found by the rig it
    hosts, so it is still found after this file is reloaded."""
    actor = character()
    if actor is None:
        return None
    comp = _components.get(part)
    if comp is not None:
        try:
            if comp.get_owner() == actor and not comp.is_being_destroyed():
                return comp
        except Exception:  # the object is gone
            pass
        _components.pop(part, None)
    wanted = _rig_class(part)
    for candidate in actor.get_components_by_class(unreal.ControlRigComponent):
        hosted = candidate.get_control_rig()
        if hosted is not None and hosted.get_class() == wanted:
            return candidate
    return None


def _rig_class(part):
    return unreal.load_asset(RIGS[part][0]).generated_class()


# ------------------------------------------------------------------ attach / detach

def _add_component(actor, cls):
    """Adds a component to the running character. The editor's Python cannot call AddComponentByClass
    directly, but it can be reached through call_method. The component keeps the name the engine
    gives it: renaming it onto the name of one that was just destroyed closes the editor."""
    return actor.call_method("AddComponentByClass", args=(cls, False, unreal.Transform(), False))


def attach(part="body"):
    """Puts the rig in charge of one part. Safe to call again. Returns the number of mapped elements."""
    world = game_world()
    actor = character(world)
    if actor is None:
        raise RuntimeError("the character only moves while Play or Simulate is running")
    comp = rig_component(part)
    target = mesh(part)
    if comp is None:
        comp = _add_component(actor, unreal.ControlRigComponent)
        _components[part] = comp
        comp.set_object_binding(target)
        comp.set_control_rig_class(_rig_class(part))
        comp.add_mapped_complete_skeletal_mesh(target, DIRECTION.INPUT)
        comp.add_mapped_complete_skeletal_mesh(target, DIRECTION.OUTPUT)
        comp.initialize()
    if part not in _attached:
        if part == "body":
            # The body's post-process bends the arms when it sees a pose it did not animate itself.
            target.set_override_post_process_anim_bp(unreal.load_asset(BODY_POSTPROCESS).generated_class(), False)
        _rest[part] = {str(n): comp.get_control_transform(str(n), SPACE.LOCAL_SPACE)
                       for n in comp.get_element_names(unreal.RigElementType.CONTROL)}
        _attached[part] = world
    return len(comp.get_editor_property("mapped_elements"))


def detach(part="body"):
    """Hands the part back to its own animation (clips and post-process)."""
    if part == "body":
        stop_gesture()
    comp = rig_component(part)
    if comp is not None:
        comp.call_method("K2_DestroyComponent", args=(character(),))  # Python's destroy_component() is broken here
        if part == "body":
            mesh("body").set_override_post_process_anim_bp(unreal.load_asset(BODY_POSTPROCESS).generated_class(), True)
    _components.pop(part, None)
    _attached.pop(part, None)
    _rest.pop(part, None)


def is_attached(part="body"):
    return rig_component(part) is not None


# ------------------------------------------------------------------ controls

def controls(part="body"):
    """Sorted control names of the part's rig (available without attaching)."""
    comp = rig_component(part)
    if comp is not None and comp.get_control_rig() is not None:
        names = comp.get_element_names(unreal.RigElementType.CONTROL)
    else:
        hierarchy = unreal.load_asset(RIGS[part][0]).get_hierarchy()
        names = [k.name for k in hierarchy.get_all_keys() if "CONTROL" in str(k.type).upper()]
    return sorted(str(n) for n in names)


def get_control(part, name, space="local"):
    """{"rotation": [pitch, yaw, roll], "position": [x, y, z], "value": float} of one control."""
    comp = rig_component(part)
    if comp is None:
        raise RuntimeError("the {} rig is not attached".format(part))
    transform = comp.get_control_transform(name, _space(space))
    try:
        value = comp.get_control_float(name)
    except Exception:
        value = 0.0
    return {"rotation": [round(v, 2) for v in _pyr(transform.rotation.rotator())],
            "position": [round(v, 2) for v in transform.translation.to_tuple()], "value": value}


def set_control(part, name, rotation=None, position=None, value=None, space="local"):
    """Sets one control. rotation is [pitch, yaw, roll] in degrees, position [x, y, z] in centimetres,
    value 0..1 for switches and sliders. space: "local" (the control's own parent, what animators key)
    or "character" (+X forward, +Y right hand, +Z up, origin at her feet)."""
    comp = rig_component(part)
    if comp is None:
        raise RuntimeError("the {} rig is not attached".format(part))
    names = set(controls(part))
    if name not in names:
        raise ValueError("unknown control {!r} on the {} rig".format(name, part))
    if value is not None:
        comp.set_control_float(name, float(value))
        return
    current = comp.get_control_transform(name, _space(space))
    if position is not None:
        current.translation = unreal.Vector(*position)
    if rotation is not None:
        current.rotation = unreal.Rotator(pitch=rotation[0], yaw=rotation[1], roll=rotation[2]).quaternion()
    comp.set_control_transform(name, current, _space(space))


def reset_controls(part="body", names=None):
    """Puts controls back to their rest values (all of them by default)."""
    comp = rig_component(part)
    if comp is None:
        raise RuntimeError("the {} rig is not attached".format(part))
    for name, transform in _rest.get(part, {}).items():
        if names is None or name in names:
            comp.set_control_transform(name, transform, SPACE.LOCAL_SPACE)


AXES = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}


def turn(part, name, axis, angle, degrees=True):
    """Rotates a control further around an axis given in character space, keeping where it points otherwise.
    axis "x" is forward, "y" is her right, "z" is up; a tuple gives any direction."""
    comp = _attached_rig(part)
    direction = AXES.get(axis) if isinstance(axis, str) else tuple(axis)
    radians = math.radians(angle if degrees else angle)
    _apply_world_delta(part, comp, name, _q_axis(_unit(_to_rig(direction)), radians))


def aim(part, name, direction, roll=0.0):
    """Turns a control so its bone points along a direction given in character space."""
    comp = _attached_rig(part)
    current = comp.get_control_transform(name, SPACE.RIG_SPACE)
    pointing = _q_rotate(_q(current.rotation), (1.0, 0.0, 0.0))
    target = _unit(_to_rig(direction))
    delta = _q_between(pointing, target)
    if roll:
        delta = _q_mul(_q_axis(target, math.radians(roll)), delta)
    _apply_world_delta(part, comp, name, delta)


def _attached_rig(part):
    comp = rig_component(part)
    if comp is None:
        raise RuntimeError("the {} rig is not attached".format(part))
    return comp


def _apply_world_delta(part, comp, name, delta):
    """Turns a rotation of the character's space into the control's own local space and sets it."""
    local = comp.get_control_transform(name, SPACE.LOCAL_SPACE)
    world = comp.get_control_transform(name, SPACE.RIG_SPACE)
    frame = _q_mul(_q(world.rotation), _q_conj(_q(local.rotation)))
    local_delta = _q_mul(_q_mul(_q_conj(frame), delta), frame)
    set_control(part, name, rotation=_q_to_rotator(_q_mul(local_delta, _q(local.rotation))))


# quaternions as (x, y, z, w) tuples: plain maths, so nothing depends on engine API details

def _q(quat):
    return (quat.x, quat.y, quat.z, quat.w)


def _q_mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz)


def _q_conj(q):
    return (-q[0], -q[1], -q[2], q[3])


def _q_axis(axis, radians):
    half = radians * 0.5
    s = math.sin(half)
    return (axis[0] * s, axis[1] * s, axis[2] * s, math.cos(half))


def _q_rotate(q, v):
    return _q_mul(_q_mul(q, (v[0], v[1], v[2], 0.0)), _q_conj(q))[:3]


def _q_between(a, b):
    """The shortest rotation that turns unit vector a onto unit vector b."""
    d = a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
    if d > 0.999999:
        return (0.0, 0.0, 0.0, 1.0)
    axis = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
    if d < -0.999999:  # opposite: any axis at right angles with a will do
        axis = (a[1], -a[0], 0.0) if abs(a[0]) + abs(a[1]) > 1e-6 else (0.0, a[2], -a[1])
    return _q_axis(_unit(axis), math.acos(max(-1.0, min(1.0, d))))


def _q_slerp(a, b, alpha):
    d = sum(x * y for x, y in zip(a, b))
    if d < 0.0:
        b = tuple(-x for x in b)
        d = -d
    if d > 0.9995:
        return tuple(x + (y - x) * alpha for x, y in zip(a, b))
    theta = math.acos(max(-1.0, min(1.0, d)))
    s = math.sin(theta)
    wa, wb = math.sin((1.0 - alpha) * theta) / s, math.sin(alpha * theta) / s
    return tuple(x * wa + y * wb for x, y in zip(a, b))


def _q_to_rotator(q):
    """Quaternion -> (pitch, yaw, roll) in degrees, through the engine's own conversion."""
    return _pyr(unreal.Quat(q[0], q[1], q[2], q[3]).rotator())


def _pyr(rotator):
    """(pitch, yaw, roll). Rotator.to_tuple() is (roll, pitch, yaw), which is easy to mix up."""
    return (rotator.pitch, rotator.yaw, rotator.roll)


def _unit(v):
    length = math.sqrt(sum(c * c for c in v)) or 1.0
    return tuple(c / length for c in v)


# ------------------------------------------------------------------ character space

def _space(name):
    return SPACE.RIG_SPACE if name == "character" else SPACE.LOCAL_SPACE


def _to_rig(vector):
    """Character space -> rig space. The rig lives in the character's own component space, where she
    looks down -Y and her right hand is at -X."""
    return (-vector[1], -vector[0], vector[2])


def to_character(location):
    """A position in rig space -> character space (centimetres from her root, on the floor)."""
    return [-location.y, -location.x, location.z]


def bone(part, name):
    """{"position", "rotation"} of a bone of the visible mesh, in character space."""
    actor = character()
    if actor is None:
        raise RuntimeError("the character only moves while Play or Simulate is running")
    component = mesh(part)
    transform = component.get_socket_transform(name) if component.does_socket_exist(name) else component.get_bone_transform(name)
    local = actor.get_actor_transform().inverse() * transform
    return {"position": [round(v, 1) for v in to_character(local.translation)],
            "rotation": [round(v, 1) for v in _pyr(local.rotation.rotator())]}


def skeleton(part="body", prefix=None):
    """[(name, parent)] of the part's skeleton, optionally only bones whose name starts with prefix."""
    component = mesh(part)
    names = []
    for index in range(component.get_num_bones()):
        name = str(component.get_bone_name(index))
        if prefix is None or name.startswith(prefix):
            names.append([name, str(component.get_parent_bone(name))])
    return names


# ------------------------------------------------------------------ poses and gestures

# Her relaxed stance: where each bone points, in character space (x forward, y right hand, z up).
STANCE = {
    "upperarm_l_fk_ctrl": (0.0, -0.16, -1.0), "upperarm_r_fk_ctrl": (0.0, 0.16, -1.0),
    "lowerarm_l_fk_ctrl": (0.14, -0.10, -0.98), "lowerarm_r_fk_ctrl": (0.14, 0.10, -0.98),
    "hand_l_fk_ctrl": (0.08, -0.05, -1.0), "hand_r_fk_ctrl": (0.08, 0.05, -1.0),
}
# Which control carries which along: turning the shoulder also carries the elbow and the hand.
PARENT = {"neck_01_ctrl": "chest_ctrl", "lowerarm_l_fk_ctrl": "upperarm_l_fk_ctrl", "hand_l_fk_ctrl": "lowerarm_l_fk_ctrl",
          "lowerarm_r_fk_ctrl": "upperarm_r_fk_ctrl", "hand_r_fk_ctrl": "lowerarm_r_fk_ctrl",
          "upperarm_l_fk_ctrl": "clavicle_l_ctrl", "upperarm_r_fk_ctrl": "clavicle_r_ctrl",
          "head_ctrl": "neck_02_ctrl", "neck_02_ctrl": "neck_01_ctrl"}
REST = (0.0, 0.0, 0.0, 1.0)

# A gesture is a list of (seconds, pose). A pose maps controls to an operation relative to the stance:
#   ("aim", (x, y, z))              point the bone along this direction (character space)
#   ("aim", (x, y, z), roll)        ... and twist it roll degrees around that direction
#   ("turn", "x" | "y" | "z", angle)  rotate it angle degrees around a character-space axis
# Controls a pose does not mention go back to the stance, so the last empty pose is the way home.
WAVE_TOP = {"upperarm_r_fk_ctrl": ("aim", (0.15, 0.6, 0.78)),
            "lowerarm_r_fk_ctrl": ("aim", (0.05, 0.15, 0.99)),
            "hand_r_fk_ctrl": ("aim", (0.0, 0.1, 1.0))}
# The head control alone gives a stiff nod; moving the two neck joints with it looks natural.
def head_turn(axis, angle):
    return {"neck_01_ctrl": ("turn", axis, angle * 0.3), "neck_02_ctrl": ("turn", axis, angle * 0.3),
            "head_ctrl": ("turn", axis, angle * 0.5)}
GESTURES = {
    "nod": [(0.35, head_turn("y", 24)), (0.45, {})],
    "shake_head": [(0.3, head_turn("z", 22)), (0.3, head_turn("z", -22)),
                   (0.3, head_turn("z", 22)), (0.4, {})],
    "wave": [(0.45, WAVE_TOP),
             (0.3, dict(WAVE_TOP, hand_r_fk_ctrl=("aim", (0.0, 0.1, 1.0), 30))),
             (0.3, dict(WAVE_TOP, hand_r_fk_ctrl=("aim", (0.0, 0.1, 1.0), -30))),
             (0.3, dict(WAVE_TOP, hand_r_fk_ctrl=("aim", (0.0, 0.1, 1.0), 30))),
             (0.3, dict(WAVE_TOP, hand_r_fk_ctrl=("aim", (0.0, 0.1, 1.0), -30))),
             (0.5, {})],
    "offer_hand": [(0.5, {"upperarm_r_fk_ctrl": ("aim", (0.75, 0.2, -0.63)),
                          "lowerarm_r_fk_ctrl": ("aim", (0.96, 0.05, 0.28)),
                          "hand_r_fk_ctrl": ("aim", (0.99, 0.0, 0.12), 70)}),
                   (1.0, {})],
}


def point_phases(direction, hold=0.8):
    """The phases of a "point" gesture toward a direction in character space."""
    pose = {"upperarm_r_fk_ctrl": ("aim", direction), "lowerarm_r_fk_ctrl": ("aim", direction),
            "hand_r_fk_ctrl": ("aim", direction)}
    return [(0.4, pose), (hold, {})]


_action = None   # the gesture being played
_idle = {"base": None, "phase": 0.0, "on": True}
_on_finished = None  # set by the interface layer: called with the gesture name when one ends


def stand(part="body"):
    """Puts the part into the relaxed stance."""
    comp = _attached_rig(part)
    reset_controls(part)
    for name, direction in STANCE.items():
        aim(part, name, direction)
        comp.update(0.0)  # the rig works out the new poses of the bones below only when it runs
    _idle["base"] = _snapshot(part, ("chest_ctrl",))


def apply_pose(ops, part="body"):
    """Puts the body straight into a pose (see GESTURES for how a pose is written), relative to the
    pose it is in right now."""
    comp = _attached_rig(part)
    for name, rotation in _pose_locals(ops, _snapshot(part, list(ops))).items():
        transform = comp.get_control_transform(name, SPACE.LOCAL_SPACE)
        transform.rotation = unreal.Quat(*rotation)
        comp.set_control_transform(name, transform, SPACE.LOCAL_SPACE)
    comp.update(0.0)


def play_gesture(name, phases=None, speed=1.0):
    """Plays a named gesture (or given phases). Returns how long it takes in seconds."""
    global _action
    comp = _attached_rig("body")
    phases = phases if phases is not None else GESTURES[name]
    names = sorted({control for _, pose in phases for control in pose})
    phases = [(duration / speed, pose) for duration, pose in phases]
    _action = {"name": name, "phases": phases, "snapshot": _snapshot("body", names),
               "index": 0, "elapsed": 0.0, "from": None, "to": None}
    _enter_phase(comp)
    _ensure_ticking()
    return round(sum(duration for duration, _ in phases), 2)


def stop_gesture():
    global _action
    _action = None


def gesture():
    """Name and progress of the running gesture, or None."""
    if _action is None:
        return None
    total = sum(duration for duration, _ in _action["phases"])
    done = sum(duration for duration, _ in _action["phases"][:_action["index"]]) + _action["elapsed"]
    return {"name": _action["name"], "progress": round(min(1.0, done / total), 3)}


def _snapshot(part, names):
    comp = _attached_rig(part)
    return {name: (_q(comp.get_control_transform(name, SPACE.LOCAL_SPACE).rotation),
                   _q(comp.get_control_transform(name, SPACE.RIG_SPACE).rotation)) for name in names}


def _pose_locals(ops, snapshot):
    """Local rotations that turn the snapshot pose into the pose the ops describe, worked out on paper
    (the rig itself is not touched until the frames that animate towards it)."""
    carried, out = {}, {}
    pending = list(ops)
    while pending:  # parents before children
        for name in list(pending):
            if PARENT.get(name) in pending:
                continue
            pending.remove(name)
            op = ops[name]
            local, world = snapshot[name]
            inherited = carried.get(PARENT.get(name), REST)
            if op[0] == "aim":
                target = _unit(_to_rig(op[1]))
                delta = _q_between(_q_rotate(inherited, _q_rotate(world, (1.0, 0.0, 0.0))), target)
                if len(op) > 2 and op[2]:
                    delta = _q_mul(_q_axis(target, math.radians(op[2])), delta)
            else:
                axis = AXES.get(op[1]) if isinstance(op[1], str) else tuple(op[1])
                delta = _q_axis(_unit(_to_rig(axis)), math.radians(op[2]))
            carried[name] = _q_mul(delta, inherited)
            frame = _q_mul(world, _q_conj(local))
            out[name] = _q_mul(_q_mul(_q_mul(_q_conj(frame), carried[name]), frame), local)
    return out


def _enter_phase(comp):
    _, ops = _action["phases"][_action["index"]]
    targets = _pose_locals(ops, _action["snapshot"])
    _action["from"] = {name: _q(comp.get_control_transform(name, SPACE.LOCAL_SPACE).rotation)
                       for name in _action["snapshot"]}
    _action["to"] = {name: targets.get(name, _action["snapshot"][name][0]) for name in _action["snapshot"]}
    _action["elapsed"] = 0.0


def _ensure_ticking():
    # The handle lives on the unreal module so that reloading this file does not register a second
    # tick (every registered tick would advance the same gesture or walk).
    if getattr(unreal, "_digital_human_rig_tick", None) is None:
        unreal._digital_human_rig_tick = unreal.register_slate_post_tick_callback(_tick)


def _tick(delta):
    global _action, _moving
    if _moving is not None:
        if character() is None:
            _moving = None
        else:
            _tick_move(delta)
        return
    action = _action
    comp = rig_component("body")
    if comp is None:
        _action = None
        return
    if action is not None:
        action["elapsed"] += delta
        duration = action["phases"][action["index"]][0]
        t = 1.0 if duration <= 0.0 else min(1.0, action["elapsed"] / duration)
        ease = t * t * (3.0 - 2.0 * t)
        for name in action["to"]:
            transform = comp.get_control_transform(name, SPACE.LOCAL_SPACE)
            transform.rotation = unreal.Quat(*_q_slerp(action["from"][name], action["to"][name], ease))
            comp.set_control_transform(name, transform, SPACE.LOCAL_SPACE)
        if t >= 1.0:
            action["index"] += 1
            if action["index"] >= len(action["phases"]):
                _action = None
                if _on_finished is not None:
                    _on_finished(action["name"])
                return
            _enter_phase(comp)
        return
    if _idle["on"] and _idle["base"] is not None and is_attached("body"):
        _idle["phase"] += delta
        local, world = _idle["base"]["chest_ctrl"]
        breath = 0.8 + 0.8 * math.sin(_idle["phase"] * 1.6)  # slow lean, about 3.9 seconds a cycle
        frame = _q_mul(world, _q_conj(local))
        turn_by = _q_mul(_q_mul(_q_conj(frame), _q_axis(_unit(_to_rig(AXES["y"])), math.radians(breath))), frame)
        transform = comp.get_control_transform("chest_ctrl", SPACE.LOCAL_SPACE)
        transform.rotation = unreal.Quat(*_q_mul(turn_by, local))
        comp.set_control_transform("chest_ctrl", transform, SPACE.LOCAL_SPACE)


# ------------------------------------------------------------------ locomotion with animation clips

LOCOMOTION = "/MetaHumanCharacter/Optional/Animation/UEFNAnimPreset/Locomotion/"
CLIPS = {
    "idle": "AS_MH_Neutral_Stand_Idle_Loop",
    "walk": "AS_MH_Neutral_Walk_Loop_F", "walk_back": "AS_MH_Neutral_Walk_Loop_B",
    "run": "AS_MH_Neutral_Run_Loop_F", "run_back": "AS_MH_Neutral_Run_Loop_B",
}
GAIT_SPEED = {"walk": 135.0, "run": 420.0}  # centimetres a second; not yet matched to the clips
TURN_RATE = 220.0                           # degrees a second

_clip = None            # the clip the body is playing, None while the rig drives it
_moving = None          # {"target": (x, y) world, "yaw": degrees, "speed": cm/s} while walking or turning
_on_move_finished = None  # set by the interface layer: called with True / False when a move ends


def clip_mode(name="idle"):
    """Hands the body to the animation clips: the rig leaves and a locomotion clip plays."""
    global _clip
    if is_attached("body"):
        detach("body")
    if _clip != name:
        play_clip(name)


def play_clip(name):
    global _clip
    body = mesh("body")
    body.set_animation_mode(unreal.AnimationMode.ANIMATION_SINGLE_NODE)
    body.set_animation(unreal.load_asset(LOCOMOTION + CLIPS[name]))
    body.set_position(0.0, False)
    body.play(True)
    _clip = name


def walk_to(x, y, gait="walk", speed=None):
    """Walks to a world position (centimetres). Returns an estimate of the time in seconds."""
    global _moving
    if gait not in GAIT_SPEED:
        raise ValueError("gait must be walk or run")
    clip_mode(gait)
    actor = character()
    distance = math.hypot(x - actor.get_actor_location().x, y - actor.get_actor_location().y)
    speed = speed or GAIT_SPEED[gait]
    _moving = {"target": (x, y), "yaw": None, "speed": float(speed)}
    _ensure_ticking()
    return round(distance / float(speed) + 0.5, 2)


def turn_to(actor_yaw):
    """Turns in place to a world yaw in degrees (the character faces its own -Y). Returns the time."""
    global _moving
    clip_mode("idle")
    actor = character()
    _moving = {"target": None, "yaw": float(actor_yaw), "speed": 0.0}
    _ensure_ticking()
    return round(abs(_angle_diff(actor_yaw, actor.get_actor_rotation().yaw)) / TURN_RATE, 2)


def stop_moving(idle=True):
    global _moving
    finished, _moving = _moving, None
    if idle and _clip is not None:
        play_clip("idle")
    return finished is not None


def clip():
    """The locomotion clip the body is playing, or None while the rig drives it."""
    return _clip


def moving():
    """What the body is doing: None, or "walking", "running", "turning"."""
    if _moving is None:
        return None
    if _moving["target"] is None:
        return "turning"
    return "running" if _clip == "run" else "walking"


def forward(actor_yaw):
    """Unit vector the character faces for an actor yaw (she looks down her own -Y axis)."""
    radians = math.radians(actor_yaw)
    return math.sin(radians), -math.cos(radians)


def yaw_towards(dx, dy):
    """Actor yaw that makes her face the world direction (dx, dy)."""
    return math.degrees(math.atan2(dx, -dy))


def _angle_diff(target, current):
    return (target - current + 180.0) % 360.0 - 180.0


def _tick_move(delta):
    global _moving
    job, actor = _moving, character()
    location, yaw = actor.get_actor_location(), actor.get_actor_rotation().yaw
    if job["target"] is not None:
        dx, dy = job["target"][0] - location.x, job["target"][1] - location.y
        distance = math.hypot(dx, dy)
        if distance < 1.0:
            _finish_move(actor, job["target"][0], job["target"][1], yaw, True)
            return
        diff = _angle_diff(yaw_towards(dx, dy), yaw)
        yaw += max(-TURN_RATE * delta, min(TURN_RATE * delta, diff))
        if abs(diff) < 50.0:  # walk while turning; bigger turns are made on the spot first
            step = min(job["speed"] * delta, distance)
            # correct sideways drift so long walks end exactly on the target
            location.x += dx / distance * step
            location.y += dy / distance * step
    else:
        diff = _angle_diff(job["yaw"], yaw)
        if abs(diff) < 0.5:
            _finish_move(actor, location.x, location.y, job["yaw"], True)
            return
        yaw += max(-TURN_RATE * delta, min(TURN_RATE * delta, diff))
    actor.set_actor_location_and_rotation(
        unreal.Vector(location.x, location.y, location.z), unreal.Rotator(yaw=yaw), False, False)


def _finish_move(actor, x, y, yaw, success):
    global _moving
    _moving = None
    actor.set_actor_location_and_rotation(
        unreal.Vector(x, y, actor.get_actor_location().z), unreal.Rotator(yaw=yaw), False, False)
    play_clip("idle")
    if _on_move_finished is not None:
        _on_move_finished(success)
