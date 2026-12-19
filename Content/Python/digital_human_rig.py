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
_aim_axes = {}     # part -> {control: the direction, in the control's own frame, that an aim follows}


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
        comp.update(0.0)  # work the rest pose out into the bones before measuring them
        # What this measures is only a first estimate for the limbs below the shoulder: right after
        # the rig is attached it is 20 to 45 degrees out (why is not clear). Every aim is corrected
        # against the real bones afterwards (_refine), so nothing depends on it being exact.
        _aim_axes[part] = _calibrate(part, comp)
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
    _aim_axes.pop(part, None)


def is_attached(part="body"):
    return rig_component(part) is not None


def is_ready(part="body"):
    """True when the rig is attached and this file knows its rest pose (false right after the file
    was reloaded while the rig was already attached: attach it again to get a clean state)."""
    return part in _attached and rig_component(part) is not None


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
    """{"rotation": [pitch, yaw, roll], "position": [x, y, z], "value": float, "direction": [x, y, z]}
    of one control. direction is where the bone points (the way a limb goes), in character space."""
    comp = rig_component(part)
    if comp is None:
        raise RuntimeError("the {} rig is not attached".format(part))
    transform = comp.get_control_transform(name, _space(space))
    try:
        value = comp.get_control_float(name)
    except Exception:
        value = 0.0
    rotation, position = transform.rotation, transform.translation
    if space == "character":
        rotation = unreal.Quat(*_rotation_to_character(rotation))
        position = to_character(position)
    else:
        position = (position.x, position.y, position.z)
    if name in LIMB_BONES and part == "body":
        comp.update(0.0)
        pointing = _joint_line(comp, name)  # measured on the bones: the axes are only an estimate
    else:
        _, axis = _frame(comp, part, name)
        pointing = _q_rotate(_q(transform.rotation), axis)
    return {"rotation": [round(v, 2) for v in _pyr(rotation.rotator())],
            "position": [round(v, 2) for v in position], "value": value,
            "direction": [round(v, 2) for v in to_character(pointing)]}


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
        current.translation = unreal.Vector(*(_to_rig(position) if space == "character" else position))
    if rotation is not None:
        wanted = unreal.Rotator(pitch=rotation[0], yaw=rotation[1], roll=rotation[2]).quaternion()
        current.rotation = unreal.Quat(*_rotation_from_character(wanted)) if space == "character" else wanted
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
    current, axis = _frame(comp, part, name)
    target = _unit(_to_rig(direction))
    delta = _q_between(_q_rotate(current, axis), target)
    if roll:
        delta = _q_mul(_q_axis(target, math.radians(roll)), delta)
    _apply_world_delta(part, comp, name, delta)
    _refine(part, comp, [(name, direction)])


def _attached_rig(part):
    comp = rig_component(part)
    if comp is None:
        raise RuntimeError("the {} rig is not attached".format(part))
    return comp


# The rig marks the controls of her right side with a negative X scale, and their bones point down
# their own -X. A limb is aimed along the line from its joint to the next joint (the hand: to the tip
# of the middle finger), which is up to 50 degrees away from the bone's own axis on this skeleton.
LIMBS = ("upperarm_{}_fk_ctrl", "lowerarm_{}_fk_ctrl", "hand_{}_fk_ctrl")
LIMB_JOINTS = ("upperarm_{}", "lowerarm_{}", "hand_{}", "middle_03_{}")
LIMB_BONES = {control.format(side): (start.format(side), end.format(side))
              for side in ("l", "r") for control, start, end in zip(LIMBS, LIMB_JOINTS, LIMB_JOINTS[1:])}


def _calibrate(part, comp):
    """For every control: the unit vector, in the control's own frame, that an aim follows.
    Call it while the rig is in its rest pose (the controls' values having just been written)."""
    axes = {}
    for element in comp.get_element_names(unreal.RigElementType.CONTROL):
        world = comp.get_control_transform(element, SPACE.RIG_SPACE)
        axes[str(element)] = (-1.0, 0.0, 0.0) if world.scale3d.x < 0.0 else (1.0, 0.0, 0.0)
    if part == "body":
        for side in ("l", "r"):
            controls = [name.format(side) for name in LIMBS]
            joints = [_position(comp.get_bone_transform(name.format(side), SPACE.RIG_SPACE)) for name in LIMB_JOINTS]
            for control, start, end in zip(controls, joints, joints[1:]):
                rotation = _q(comp.get_control_transform(control, SPACE.RIG_SPACE).rotation)
                axes[control] = _q_rotate(_q_conj(rotation), _unit(tuple(b - a for a, b in zip(start, end))))
    return axes


def _position(transform):
    t = transform.translation
    return (t.x, t.y, t.z)


def _frame(comp, part, name):
    """(global rotation of the control, the direction an aim follows, in the control's own frame)."""
    world = comp.get_control_transform(name, SPACE.RIG_SPACE)
    default = (-1.0, 0.0, 0.0) if world.scale3d.x < 0.0 else (1.0, 0.0, 0.0)
    return _q(world.rotation), _aim_axes.get(part, {}).get(name, default)


def _apply_world_delta(part, comp, name, delta):
    """Turns the control by a rotation of the character's space. The rig itself works out what that
    means for the control's rotation relative to its parent: on the mirrored right side that is not
    something to work out with plain rotation maths."""
    world = comp.get_control_transform(name, SPACE.RIG_SPACE)
    world.rotation = unreal.Quat(*_q_mul(delta, _q(world.rotation)))
    comp.set_control_transform(name, world, SPACE.RIG_SPACE)


def _joint_line(comp, name):
    """Where the limb of a control points now: unit vector from its joint to the next one, rig space."""
    start, end = LIMB_BONES[name]
    a = _position(comp.get_bone_transform(start, SPACE.RIG_SPACE))
    b = _position(comp.get_bone_transform(end, SPACE.RIG_SPACE))
    return _unit(tuple(y - x for x, y in zip(a, b)))


def _refine(part, comp, aims):
    """Makes aims exact: runs the rig, looks where each limb bone really points, and turns the control
    by whatever is left (parents before children, because turning one carries the next)."""
    for name, direction in aims:
        if name not in LIMB_BONES:
            continue
        target = _unit(_to_rig(direction))
        comp.update(0.0)
        for _ in range(3):
            error = _q_between(_joint_line(comp, name), target)
            if _q_angle(error) < 0.5:
                break
            _apply_world_delta(part, comp, name, error)
            comp.update(0.0)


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


def _q_angle(q):
    """How far a quaternion turns, in degrees."""
    return math.degrees(2.0 * math.acos(min(1.0, abs(q[3]))))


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


def _pyr(rotator):
    """(pitch, yaw, roll). Rotator.to_tuple() is (roll, pitch, yaw), which is easy to mix up."""
    return (rotator.pitch, rotator.yaw, rotator.roll)


def _unit(v):
    length = math.sqrt(sum(c * c for c in v)) or 1.0
    return tuple(c / length for c in v)


# Character space (+X forward, +Y right hand, +Z up) is rig space turned -90 degrees around Z, so
# turning by that angle takes a rotation from rig space to character space.
_CHAR_FROM_RIG = _q_axis((0.0, 0.0, 1.0), math.radians(-90.0))


# ------------------------------------------------------------------ character space

def _space(name):
    return SPACE.RIG_SPACE if name == "character" else SPACE.LOCAL_SPACE


# Measured on the character: in the rig's own space (RIG_SPACE, which has the actor's axes) she looks
# down +Y and her right hand is at -X.
def _to_rig(vector):
    """Character space -> rig space."""
    return (-vector[1], vector[0], vector[2])


def to_character(location):
    """A vector in rig space -> character space (positions: centimetres from her root, on the floor)."""
    x, y, z = (location.x, location.y, location.z) if hasattr(location, "x") else location
    return [y, -x, z]


def _rotation_to_character(quat):
    """A rotation given in rig space -> the same rotation in character space."""
    return _q_mul(_CHAR_FROM_RIG, _q(quat))


def _rotation_from_character(quat):
    return _q_mul(_q_conj(_CHAR_FROM_RIG), _q(quat))


def bone(part, name):
    """{"position", "rotation"} of a bone of the visible mesh, in character space."""
    actor = character()
    if actor is None:
        raise RuntimeError("the character only moves while Play or Simulate is running")
    component = mesh(part)
    transform = component.get_socket_transform(name) if component.does_socket_exist(name) else component.get_bone_transform(name)
    local = actor.get_actor_transform().inverse()  # Transform * Transform does not work from Python
    rotation = unreal.Quat(*_rotation_to_character(local.transform_rotation(transform.rotation.rotator()).quaternion()))
    return {"position": [round(v, 1) for v in to_character(local.transform_location(transform.translation))],
            "rotation": [round(v, 1) for v in _pyr(rotation.rotator())]}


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
#   ("aim", (x, y, z))              point the limb along this direction (character space)
#   ("aim", (x, y, z), roll)        ... and twist it roll degrees around that direction
#   ("turn", "x" | "y" | "z", angle)  rotate it angle degrees around a character-space axis
#   ("local", "x" | "y" | "z", angle)  rotate it angle degrees around one of its own axes (finger joints)
# Controls a pose does not mention go back to the stance, so the last empty pose is the way home.
WAVE_TOP = {"upperarm_r_fk_ctrl": ("aim", (0.15, 0.6, 0.78)),
            "lowerarm_r_fk_ctrl": ("aim", (0.05, 0.15, 0.99)),
            "hand_r_fk_ctrl": ("aim", (0.0, 0.1, 1.0), -100)}   # palm to the front
WAVE_OUT = dict(WAVE_TOP, hand_r_fk_ctrl=("aim", (0.0, 0.35, 0.94), -120))   # the hand leans out
WAVE_IN = dict(WAVE_TOP, hand_r_fk_ctrl=("aim", (0.0, -0.2, 0.98), -80))     # ... and back over her head
# Offering a handshake: arm forward at chest height, palm facing her left, thumb up.
OFFER_HAND = {"upperarm_r_fk_ctrl": ("aim", (0.82, 0.22, -0.53)),
              "lowerarm_r_fk_ctrl": ("aim", (0.97, 0.0, 0.24)),
              "hand_r_fk_ctrl": ("aim", (0.99, 0.0, 0.12), -30)}
# The head control alone gives a stiff nod; moving the two neck joints with it looks natural.
def head_turn(axis, angle):
    return {"neck_01_ctrl": ("turn", axis, angle * 0.3), "neck_02_ctrl": ("turn", axis, angle * 0.3),
            "head_ctrl": ("turn", axis, angle * 0.5)}
GESTURES = {
    "nod": [(0.35, head_turn("y", 24)), (0.45, {})],
    "shake_head": [(0.3, head_turn("z", 22)), (0.3, head_turn("z", -22)),
                   (0.3, head_turn("z", 22)), (0.4, {})],
    "wave": [(0.45, WAVE_TOP), (0.3, WAVE_OUT), (0.3, WAVE_IN), (0.3, WAVE_OUT), (0.3, WAVE_IN), (0.5, {})],
    "offer_hand": [(0.5, OFFER_HAND), (1.0, {})],
}


def finger_folds(folds, side="r"):
    """("local", ...) operations for the joints of fingers: folds = {finger: (angle of joint 1, 2, 3)}."""
    out = {}
    for finger, angles in folds.items():
        for joint, angle in zip(("_01", "_02", "_03"), angles):
            if angle:
                out["{}{}_{}_ctrl".format(finger, joint, side)] = ("local", "y", angle)
    return out


# A pointing hand: the index finger stays as it is, the other fingers fold (each joint of a finger
# turns around its own pitch axis).
POINTING_HAND = finger_folds({"middle": (-60, -60, -45), "ring": (-60, -60, -45),
                              "pinky": (-60, -60, -45), "thumb": (-30, 0, 0)})


def point_phases(direction, hold=0.8):
    """The phases of a "point" gesture toward a direction in character space."""
    pose = dict(POINTING_HAND)
    pose.update({"upperarm_r_fk_ctrl": ("aim", direction), "lowerarm_r_fk_ctrl": ("aim", direction),
                 "hand_r_fk_ctrl": ("aim", direction)})
    return [(0.4, pose), (hold, {})]


_action = None   # the gesture being played
_idle = {"base": None, "phase": 0.0, "on": True}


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
    snapshot = _snapshot(part, _ordered(ops))
    _apply_globals(comp, ops, snapshot, part)
    _set_locals(comp, ops, snapshot)


def play_gesture(name, phases=None, speed=1.0, on_finished=None):
    """Plays a named gesture (or given phases). Returns how long it takes in seconds.
    on_finished(name) is called when the gesture has run to its end."""
    global _action
    comp = _attached_rig("body")
    phases = phases if phases is not None else GESTURES[name]
    names = sorted({control for _, pose in phases for control in pose})
    phases = [(duration / speed, pose) for duration, pose in phases]
    _action = {"name": name, "phases": phases, "snapshot": _snapshot("body", names),
               "index": 0, "elapsed": 0.0, "from": None, "to": None, "on_finished": on_finished}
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
    """{control: (local rotation, global rotation, aim direction)} as the controls are right now."""
    comp = _attached_rig(part)
    out = {}
    for name in names:
        world, axis = _frame(comp, part, name)
        out[name] = (_q(comp.get_control_transform(name, SPACE.LOCAL_SPACE).rotation), world, axis)
    return out


def _ordered(ops):
    """The controls of a pose, parents before children."""
    pending, out = list(ops), []
    while pending:
        for name in list(pending):
            if PARENT.get(name) not in pending:
                pending.remove(name)
                out.append(name)
    return out


def _pose_globals(ops, snapshot):
    """The global rotation each control of the pose ends up with, worked out on paper from the
    snapshot. Everything happens in the character's space, which is the same for both sides of the
    body; how a global rotation splits into the control's own rotation is left to the rig (see
    _set_globals). A control whose parent is turned too starts from where the parent's turn leaves it."""
    carried, out = {}, {}
    for name in _ordered(ops):
        op = ops[name]
        if op[0] == "local":
            continue
        _, world, axis = snapshot[name]
        inherited = carried.get(PARENT.get(name), REST)
        base = _q_mul(inherited, world)
        if op[0] == "aim":
            target = _unit(_to_rig(op[1]))
            delta = _q_between(_q_rotate(base, axis), target)
            if len(op) > 2 and op[2]:
                delta = _q_mul(_q_axis(target, math.radians(op[2])), delta)
        else:
            axis = AXES.get(op[1]) if isinstance(op[1], str) else tuple(op[1])
            delta = _q_axis(_unit(_to_rig(axis)), math.radians(op[2]))
        carried[name] = _q_mul(delta, inherited)
        out[name] = _q_mul(delta, base)
    return out


def _set_locals(comp, ops, snapshot):
    """The ("local", axis, angle) operations: rotations around the control's own axes, relative to
    the pose it is in right now. Returns {control: local rotation}."""
    out = {}
    for name in _ordered(ops):
        if ops[name][0] == "local":
            out[name] = _q_mul(snapshot[name][0], _q_axis(AXES[ops[name][1]], math.radians(ops[name][2])))
            transform = comp.get_control_transform(name, SPACE.LOCAL_SPACE)
            transform.rotation = unreal.Quat(*out[name])
            comp.set_control_transform(name, transform, SPACE.LOCAL_SPACE)
    return out


def _set_globals(comp, targets):
    """Gives controls global rotations (parents before children), letting the rig turn each one into
    the control's own rotation. Returns {control: local rotation}."""
    out = {}
    for name, rotation in targets.items():
        world = comp.get_control_transform(name, SPACE.RIG_SPACE)
        world.rotation = unreal.Quat(*rotation)
        comp.set_control_transform(name, world, SPACE.RIG_SPACE)
        comp.update(0.0)  # the next control is placed relative to this one
        out[name] = _q(comp.get_control_transform(name, SPACE.LOCAL_SPACE).rotation)
    return out


def _apply_globals(comp, ops, snapshot, part="body"):
    """Sets a pose the way _pose_globals works it out, then makes every aim exact. Returns
    {control: local rotation} for the controls that were set."""
    out = _set_globals(comp, _pose_globals(ops, snapshot))
    aims = [(name, ops[name][1]) for name in _ordered(ops) if ops[name][0] == "aim"]
    _refine(part, comp, aims)
    for name, _ in aims:
        out[name] = _q(comp.get_control_transform(name, SPACE.LOCAL_SPACE).rotation)
    return out


def _enter_phase(comp):
    _, ops = _action["phases"][_action["index"]]
    snapshot = _action["snapshot"]
    # A phase starts from where the body is now (how the previous phase left it) and has to end in the
    # pose the operations describe, which is always worked out from the stance.
    _action["from"] = {name: _q(comp.get_control_transform(name, SPACE.LOCAL_SPACE).rotation) for name in snapshot}
    if ops:
        _action["to"] = dict(_action["from"])
        _action["to"].update(_apply_globals(comp, ops, snapshot))
        _action["to"].update(_set_locals(comp, ops, snapshot))
    else:
        # Every named gesture ends with an empty phase such as (0.5, {}), meaning
        # "return to the pose this gesture started from" (the relaxed stance in
        # normal use).  Starting from `from` here used to hold the previous pose
        # forever: after a wave the arm stayed raised even though action=null.
        _action["to"] = {name: snapshot[name][0] for name in snapshot}
    for name in _action["from"]:  # back to where this phase starts until the frames move it on
        transform = comp.get_control_transform(name, SPACE.LOCAL_SPACE)
        transform.rotation = unreal.Quat(*_action["from"][name])
        comp.set_control_transform(name, transform, SPACE.LOCAL_SPACE)
    comp.update(0.0)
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
                if action["on_finished"] is not None:
                    action["on_finished"](action["name"])
                return
            _enter_phase(comp)
        return
    if _idle["on"] and _idle["base"] is not None and is_attached("body"):
        _idle["phase"] += delta
        local = _idle["base"]["chest_ctrl"][0]
        breath = 0.8 + 0.8 * math.sin(_idle["phase"] * 1.6)  # slow lean, about 3.9 seconds a cycle
        transform = comp.get_control_transform("chest_ctrl", SPACE.LOCAL_SPACE)
        transform.rotation = unreal.Quat(*local)
        comp.set_control_transform("chest_ctrl", transform, SPACE.LOCAL_SPACE)
        _apply_world_delta("body", comp, "chest_ctrl",
                           _q_axis(_unit(_to_rig(AXES["y"])), math.radians(breath)))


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


def walk_to(x, y, gait="walk", speed=None, on_finished=None):
    """Walks to a world position (centimetres). Returns an estimate of the time in seconds.
    on_finished(success) is called when the walk ends."""
    global _moving
    if gait not in GAIT_SPEED:
        raise ValueError("gait must be walk or run")
    clip_mode(gait)
    actor = character()
    distance = math.hypot(x - actor.get_actor_location().x, y - actor.get_actor_location().y)
    speed = speed or GAIT_SPEED[gait]
    _moving = {"target": (x, y), "yaw": None, "speed": float(speed), "on_finished": on_finished}
    _ensure_ticking()
    return round(distance / float(speed) + 0.5, 2)


def turn_to(actor_yaw, on_finished=None):
    """Turns in place to a world yaw in degrees (the character faces its own +Y). Returns the time.
    on_finished(success) is called when the turn ends."""
    global _moving
    clip_mode("idle")
    actor = character()
    _moving = {"target": None, "yaw": float(actor_yaw), "speed": 0.0, "on_finished": on_finished}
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
    """Unit vector the character faces for an actor yaw (she looks down her own +Y axis)."""
    radians = math.radians(actor_yaw)
    return -math.sin(radians), math.cos(radians)


def yaw_towards(dx, dy):
    """Actor yaw that makes her face the world direction (dx, dy)."""
    return math.degrees(math.atan2(-dx, dy))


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
    job, _moving = _moving, None
    actor.set_actor_location_and_rotation(
        unreal.Vector(x, y, actor.get_actor_location().z), unreal.Rotator(yaw=yaw), False, False)
    play_clip("idle")
    if job["on_finished"] is not None:
        job["on_finished"](success)
