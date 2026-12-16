"""数字人控制接口：大脑程序调用的命令入口（分发器）。

接口说明见团队仓库 docs/01-数字人控制接口.md。文档里的每条命令这里都有同名函数：已经实现的走实现，
还没实现的返回 not_implemented 而不是报错，这样大脑那边可以一开始就按完整接口写代码。

这个模块只做“命令 → 结果”的映射，不含通信。通信由传输层负责（现在是编辑器里的本机通道），它把命令
转成一次调用，并把结果原样交给大脑：

    import digital_human_api as api
    print(api.report(api.call("set_emotion", label="happy", intensity=0.8)))

每条命令都立刻返回一个字典，不会弹窗、不会抛异常：ok 表示命令被接受，error 里是错误码。
身体怎么动在 digital_human_rig.py 里（控制绑定、手势、走路），脸的六种表情在 digital_human_commands.py 里。
"""
import json
import math

import unreal

import digital_human_commands as face
import digital_human_rig as rig
import digital_human_speech as speech

API_VERSION = "0.3.0"
EMOTIONS = ("idle", "happy", "sad", "fear", "surprise", "anger")
MODES = ("in_place", "interactive")
ACTIONS = ("wave", "nod", "shake_head", "point", "offer_hand", "custom")
GAITS = ("walk", "run")
PARTS = ("body", "face")
SPEECH_ENCODINGS = ("pcm_s16le",)
COMMANDS = (
    "get_version", "get_state", "poll_events", "set_mode",
    "set_emotion", "speak_start", "speak_audio", "speak_end", "stop_speech",
    "play_action", "stop_action", "move_to", "stop_move", "turn_to", "face_target",
    "get_skeleton", "get_controls", "get_control", "set_control", "turn_control", "aim_control",
    "reset_controls", "stand",
)
IMPLEMENTED = set(COMMANDS)

_state = {"mode": "in_place", "emotion": None, "world": None, "action": None}
_events = []


def _ok(command, warnings=(), **fields):
    return dict({"ok": True, "command": command, "error": None, "warnings": list(warnings)}, **fields)


def _err(command, code, message, **details):
    return dict({"ok": False, "command": command, "error": dict({"code": code, "message": message}, **details),
                 "warnings": []})


def _world():
    """The running world, or None. Starting or stopping Play/Simulate makes a new world, so everything
    remembered about it (emotion, stage origin, running action) is dropped."""
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_game_world()
    if world != _state["world"]:
        _state.update(world=world, emotion=None, action=None)
    return world


def _running():
    return _world() is not None


def _number(value):
    """True for int/float (bool excluded) and finite."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _vector(command, name, values, count):
    """The numbers in values, or an error result when it is not a list of `count` finite numbers."""
    if not isinstance(values, (list, tuple)) or len(values) != count or not all(_number(v) for v in values):
        return None, _err(command, "invalid_argument", "{} must be a list of {} numbers".format(name, count))
    return [float(v) for v in values], None


def _event(name, **fields):
    _events.append(dict({"event": name}, **fields))


def report(result):
    """One line the transport layer can hand to the brain unchanged."""
    return "DH_API " + json.dumps(result, ensure_ascii=False)


# ------------------------------------------------------------------ stage coordinates

def _origin():
    """Where she stood and which way she faced when this running world started. Stage coordinates are
    measured from here: +X is that facing, +Y her right hand, in centimetres.

    Kept on the unreal module and keyed by the world, so it lives through a reload of these Python
    files: otherwise wherever she happens to stand at the reload would become the new origin."""
    world = _world()
    remembered = getattr(unreal, "_digital_human_stage", None)
    if remembered is not None and remembered[0] == world:
        return remembered[1]
    character = rig.character()
    location = character.get_actor_location()
    origin = (location.x, location.y, character.get_actor_rotation().yaw)
    unreal._digital_human_stage = (world, origin)
    return origin


def _axes():
    """Her initial facing and right-hand directions as world unit vectors."""
    radians = math.radians(_origin()[2])
    return rig.forward(_origin()[2]), (-math.cos(radians), -math.sin(radians))


def _to_world(x, y):
    (fx, fy), (rx, ry) = _axes()
    ox, oy, _ = _origin()
    return ox + x * fx + y * rx, oy + x * fy + y * ry


def _to_stage(wx, wy):
    (fx, fy), (rx, ry) = _axes()
    ox, oy, _ = _origin()
    dx, dy = wx - ox, wy - oy
    return round(dx * fx + dy * fy, 1), round(dx * rx + dy * ry, 1)


def _stage_yaw():
    """Which way she faces now, in stage degrees (0 = initial facing, positive towards her right)."""
    yaw = math.radians(rig.character().get_actor_rotation().yaw)
    facing = rig.forward(rig.character().get_actor_rotation().yaw)
    (fx, fy), (rx, ry) = _axes()
    return round(math.degrees(math.atan2(facing[0] * rx + facing[1] * ry, facing[0] * fx + facing[1] * fy)), 1)


# ------------------------------------------------------------------ queries

def get_version():
    return _ok("get_version", api=API_VERSION, commands=list(COMMANDS), implemented=sorted(IMPLEMENTED))


def get_state():
    running = _running()
    if not running:
        return _ok("get_state", running=False, mode=_state["mode"], emotion=None, speaking=False,
                   action=None, moving=None, position=None, yaw=None, expression_fading=False)
    attached = rig.is_attached("body")
    gesture = rig.gesture()
    return _ok("get_state", running=True, mode=_state["mode"], emotion=_state["emotion"],
               action=None if gesture is None else gesture["name"], speaking=speech.speaking(),
               moving=rig.moving(),
               position=list(_to_stage(rig.character().get_actor_location().x, rig.character().get_actor_location().y)),
               yaw=_stage_yaw(), expression_fading=face.fading(),
               body={"driver": "rig" if attached else ("clip" if rig.clip() is not None else "none"),
                     "clip": None if attached else rig.clip(), "face_rig": rig.is_attached("face")})


def poll_events():
    """Events since the last call, oldest first; calling clears the queue."""
    events, _events[:] = list(_events), []
    return _ok("poll_events", events=events)


# ------------------------------------------------------------------ mode and face

def set_mode(mode):
    if mode not in MODES:
        return _err("set_mode", "invalid_argument", "mode must be one of {}".format(list(MODES)),
                    allowed=list(MODES))
    previous, _state["mode"] = _state["mode"], mode
    if previous != mode:
        _event("mode_changed", mode=mode)
    warnings = []
    if _running():
        if mode == "in_place":
            if not rig.is_attached("body") and not rig.moving():
                _ensure_rig()
        elif not rig.moving():
            if rig.gesture() is not None:
                _cancel_action()
            rig.clip_mode("idle")
    else:
        warnings.append("the body only changes over while Play or Simulate is running")
    return _ok("set_mode", mode=mode, warnings=warnings)


def set_emotion(label, intensity=1.0, fade_seconds=0.0):
    """Switches the facial expression. fade_seconds > 0 fades out to the neutral face, changes the
    clip and fades back in (the blending itself takes 0.1 seconds each way). intensity is accepted
    (and checked) but does not change anything yet."""
    if label not in EMOTIONS:
        return _err("set_emotion", "invalid_argument", "label must be one of {}".format(list(EMOTIONS)),
                    allowed=list(EMOTIONS))
    if not _number(intensity) or not 0.0 <= intensity <= 1.0:
        return _err("set_emotion", "invalid_argument", "intensity must be a number from 0 to 1")
    if not _number(fade_seconds) or fade_seconds < 0.0:
        return _err("set_emotion", "invalid_argument", "fade_seconds must be a number >= 0")
    if not _running():
        return _err("set_emotion", "not_running",
                    "the character only moves while Play or Simulate is running in the editor")
    previous, _state["emotion"] = _state["emotion"], label
    warnings = []
    if speech.speaking():
        warnings.append("applied when the speech ends: the face is busy moving the jaw")
    else:
        if rig.is_attached("face"):
            rig.detach("face")  # the face rig freezes the expression clips; a preset takes the face back
        face.emotion(label, fade_seconds)
    if previous != label:
        _event("emotion_changed", emotion=label)
    if intensity != 1.0:
        warnings.append("intensity was ignored: every expression plays at full strength for now")
    return _ok("set_emotion", emotion=label, intensity_applied=intensity == 1.0, fade_applied=fade_seconds > 0.0,
               warnings=warnings)


# ------------------------------------------------------------------ speech output
# Minimum viable version: the audio is collected until speak_end, then played from the character
# while the jaw follows its loudness. See digital_human_speech.py for what is simplified.


def _speech_error(command, error):
    return _err(command, "invalid_argument" if isinstance(error, ValueError) else "internal_error",
                "the audio could not be played: {}".format(error))


def speak_start(sample_rate=16000, channels=1, encoding="pcm_s16le"):
    """Begins an utterance and states the format of the audio that will be sent with speak_audio."""
    if not _running():
        return _err("speak_start", "not_running",
                    "the character only speaks while Play or Simulate is running in the editor")
    if speech.speaking():
        return _err("speak_start", "invalid_state", "the character is still speaking; wait for speech_finished")
    try:
        buffered = speech.start(sample_rate, channels, encoding)
    except (ValueError, TypeError) as error:
        return _speech_error("speak_start", error)
    return _ok("speak_start", sample_rate=sample_rate, channels=channels, encoding=encoding, buffered=buffered)


def speak_audio(audio_base64, **_):
    """Appends a chunk of 16-bit PCM, base64 encoded. Returns how many seconds are buffered."""
    if not isinstance(audio_base64, str):
        return _err("speak_audio", "invalid_argument", "audio_base64 must be a string of base64 text")
    try:
        buffered = speech.feed(audio_base64)
    except RuntimeError as error:
        return _err("speak_audio", "invalid_state", str(error))
    except ValueError as error:
        return _speech_error("speak_audio", error)
    return _ok("speak_audio", buffered=buffered)


def speak_end():
    """Finishes the utterance: the character plays it and moves her jaw. Returns how long it takes."""
    if not _running():
        return _err("speak_end", "not_running",
                    "the character only speaks while Play or Simulate is running in the editor")
    try:
        duration = speech.end()
    except RuntimeError as error:
        return _speech_error("speak_end", error)
    except ValueError as error:
        return _err("speak_end", "invalid_state", str(error))
    return _ok("speak_end", duration=duration)


def stop_speech():
    """Cuts the utterance short and brings the expression back."""
    if not _running():
        return _err("stop_speech", "not_running",
                    "the character only speaks while Play or Simulate is running in the editor")
    stopped = speech.speaking()
    speech.stop()
    if stopped:
        _event("speech_stopped")
    if _state["emotion"] is not None:
        face.emotion(_state["emotion"])
    return _ok("stop_speech", stopped=stopped)


def _on_speech_finished(duration):
    _event("speech_finished", duration=duration)
    if _state["emotion"] is not None:
        face.emotion(_state["emotion"])  # the face was busy moving the jaw; bring the expression back


speech.set_finished_callback(_on_speech_finished)


# ------------------------------------------------------------------ body actions

def _ensure_rig(part="body"):
    """Hands the part to its control rig; the body also goes into the relaxed stance."""
    if rig.is_attached(part) and not rig.is_ready(part):
        rig.detach(part)  # the control file was reloaded: start over from the rest pose
    if part == "body" and not rig.is_attached("body"):
        rig.attach("body")
        rig.stand("body")
    elif not rig.is_attached(part):
        rig.attach(part)


def _cancel_action():
    if rig.gesture() is not None:
        name = rig.gesture()["name"]
        rig.stop_gesture()
        _event("action_finished", action=name, success=False)


def _on_action_finished(name):
    _state["action"] = None
    _event("action_finished", action=name, success=True)


def _on_move_finished(success):
    _event("move_finished", success=success)


def play_action(name, direction=None, speed=1.0, phases=None, **_):
    """Plays a gesture. point takes direction=[x, y, z] in stage coordinates (default: straight ahead);
    custom takes phases, a list of [seconds, {control: operation}] (see docs/02, section 5.3)."""
    if name not in ACTIONS:
        return _err("play_action", "invalid_argument", "unknown action {!r}; available names are {}".format(
            name, list(ACTIONS)), allowed=list(ACTIONS))
    if not _number(speed) or speed <= 0.0:
        return _err("play_action", "invalid_argument", "speed must be a number > 0 (1 = normal)")
    if not _running():
        return _err("play_action", "not_running",
                    "the character only moves while Play or Simulate is running in the editor")
    if name == "point":
        vector, error = _vector("play_action", "direction", [1.0, 0.0, 0.0] if direction is None else direction, 3)
        if error:
            return error
        phases = rig.point_phases(vector)
    elif name == "custom":
        if not isinstance(phases, (list, tuple)) or not phases:
            return _err("play_action", "invalid_argument", "custom needs phases: a list of [seconds, pose]")
    if rig.moving():
        _stop_move(False)
    _cancel_action()
    _ensure_rig()
    try:
        duration = rig.play_gesture(name, phases, speed, _on_action_finished)
    except (KeyError, ValueError, TypeError, IndexError) as error:
        return _err("play_action", "invalid_argument", "the gesture could not be played: {}".format(error))
    return _ok("play_action", action=name, duration=duration)


def stop_action():
    if not _running():
        return _err("stop_action", "not_running",
                    "the character only moves while Play or Simulate is running in the editor")
    cancelled = rig.gesture() is not None
    _cancel_action()
    if rig.is_attached("body"):
        rig.stand("body")
    return _ok("stop_action", stopped=cancelled)


def move_to(x, y, gait="walk"):
    if not (_number(x) and _number(y)):
        return _err("move_to", "invalid_argument", "x and y must be numbers (centimetres)")
    if gait not in GAITS:
        return _err("move_to", "invalid_argument", "gait must be one of {}".format(list(GAITS)), allowed=list(GAITS))
    if not _running():
        return _err("move_to", "not_running",
                    "the character only moves while Play or Simulate is running in the editor")
    _cancel_action()
    world_x, world_y = _to_world(x, y)
    estimate = rig.walk_to(world_x, world_y, gait, on_finished=_on_move_finished)
    return _ok("move_to", target=[x, y], gait=gait, estimate=estimate)


def _stop_move(success):
    if rig.stop_moving():
        _event("move_finished", success=success)


def stop_move():
    if not _running():
        return _err("stop_move", "not_running",
                    "the character only moves while Play or Simulate is running in the editor")
    stopped = rig.moving() is not None
    _stop_move(False)
    return _ok("stop_move", stopped=stopped)


def turn_to(yaw_deg):
    """Turns in place. 0 is her initial facing, positive turns towards her right hand."""
    if not _number(yaw_deg):
        return _err("turn_to", "invalid_argument", "yaw_deg must be a number")
    return _turn(math.radians(yaw_deg), "turn_to")


def face_target(x, y):
    if not (_number(x) and _number(y)):
        return _err("face_target", "invalid_argument", "x and y must be numbers (centimetres)")
    if not _running():
        return _err("face_target", "not_running",
                    "the character only moves while Play or Simulate is running in the editor")
    here_x, here_y = _to_stage(rig.character().get_actor_location().x, rig.character().get_actor_location().y)
    if math.hypot(x - here_x, y - here_y) < 1.0:
        return _err("face_target", "invalid_argument", "the target is where she already stands")
    return _turn(math.atan2(y - here_y, x - here_x), "face_target", target=[x, y])


def _turn(angle, command, **fields):
    if not _running():
        return _err(command, "not_running",
                    "the character only moves while Play or Simulate is running in the editor")
    _cancel_action()
    end_x, end_y = _to_world(math.cos(angle), math.sin(angle))
    start_x, start_y = _to_world(0.0, 0.0)
    estimate = rig.turn_to(rig.yaw_towards(end_x - start_x, end_y - start_y), on_finished=_on_move_finished)
    return _ok(command, yaw_deg=round(math.degrees(angle), 1), estimate=estimate, **fields)


# ------------------------------------------------------------------ skeleton and controls

def _part(part):
    return part in PARTS


def get_skeleton(part="body", prefix=None):
    """Bones of one part as [[name, parent], ...], in hierarchy order (parents first)."""
    if not _part(part):
        return _err("get_skeleton", "invalid_argument", "part must be one of {}".format(list(PARTS)),
                    allowed=list(PARTS))
    if not _running():
        return _err("get_skeleton", "not_running",
                    "bones can only be read while Play or Simulate is running in the editor")
    return _ok("get_skeleton", part=part, bones=rig.skeleton(part, prefix))


def get_controls(part="body"):
    """Names of the rig's controls: what set_control can move."""
    if not _part(part):
        return _err("get_controls", "invalid_argument", "part must be one of {}".format(list(PARTS)),
                    allowed=list(PARTS))
    return _ok("get_controls", part=part, controls=rig.controls(part))


def get_control(part="body", name=None, space="local"):
    if not _part(part):
        return _err("get_control", "invalid_argument", "part must be one of {}".format(list(PARTS)),
                    allowed=list(PARTS))
    if not isinstance(name, str) or name not in rig.controls(part):
        return _err("get_control", "invalid_argument", "unknown control {!r} on the {} rig".format(name, part))
    if not _running():
        return _err("get_control", "not_running",
                    "controls can only be read while Play or Simulate is running in the editor")
    _ensure_rig(part)
    return _ok("get_control", part=part, control=name, **rig.get_control(part, name, space))


def set_control(part="body", name=None, rotation=None, position=None, value=None, space="local", **_):
    """Moves one control. rotation is [pitch, yaw, roll] in degrees, position [x, y, z] in centimetres,
    value 0..1 for the face controls and for switches. space: "local" (the control's own parent) or
    "character" (+X forward, +Y right hand, +Z up, origin at her feet)."""
    if not _part(part):
        return _err("set_control", "invalid_argument", "part must be one of {}".format(list(PARTS)),
                    allowed=list(PARTS))
    if not isinstance(name, str) or name not in rig.controls(part):
        return _err("set_control", "invalid_argument", "unknown control {!r} on the {} rig".format(name, part),
                    allowed_hint="call get_controls")
    if space not in ("local", "character"):
        return _err("set_control", "invalid_argument", "space must be local or character")
    if rotation is not None:
        rotation, error = _vector("set_control", "rotation", rotation, 3)
        if error:
            return error
    if position is not None:
        position, error = _vector("set_control", "position", position, 3)
        if error:
            return error
    if value is not None and not _number(value):
        return _err("set_control", "invalid_argument", "value must be a number")
    if rotation is None and position is None and value is None:
        return _err("set_control", "invalid_argument", "give at least one of rotation, position, value")
    if not _running():
        return _err("set_control", "not_running",
                    "the character only moves while Play or Simulate is running in the editor")
    if part == "body":
        _cancel_action()
    _ensure_rig(part)
    rig.set_control(part, name, rotation, position, value, space)
    return _ok("set_control", part=part, control=name)


def turn_control(part="body", name=None, axis="y", angle=0.0, **_):
    """Rotates a control further around an axis: "x" forward, "y" her right, "z" up, or a [x, y, z] vector."""
    if not _part(part) or not isinstance(name, str) or name not in rig.controls(part):
        return _err("turn_control", "invalid_argument", "unknown control {!r} for part {!r}".format(name, part))
    if not _number(angle):
        return _err("turn_control", "invalid_argument", "angle must be a number (degrees)")
    if not isinstance(axis, str) and not isinstance(axis, (list, tuple)):
        return _err("turn_control", "invalid_argument", "axis must be x, y, z or a [x, y, z] vector")
    if not _running():
        return _err("turn_control", "not_running",
                    "the character only moves while Play or Simulate is running in the editor")
    if part == "body":
        _cancel_action()
    _ensure_rig(part)
    rig.turn(part, name, axis, angle)
    return _ok("turn_control", part=part, control=name)


def aim_control(part="body", name=None, direction=None, roll=0.0, **_):
    """Points the control's bone along a direction in character space, optionally twisted by roll degrees."""
    vector, error = _vector("aim_control", "direction", direction, 3)
    if error:
        return error
    if not _part(part) or not isinstance(name, str) or name not in rig.controls(part):
        return _err("aim_control", "invalid_argument", "unknown control {!r} for part {!r}".format(name, part))
    if not _number(roll):
        return _err("aim_control", "invalid_argument", "roll must be a number (degrees)")
    if not _running():
        return _err("aim_control", "not_running",
                    "the character only moves while Play or Simulate is running in the editor")
    if part == "body":
        _cancel_action()
    _ensure_rig(part)
    rig.aim(part, name, vector, roll)
    return _ok("aim_control", part=part, control=name)


def reset_controls(part="body", names=None, **_):
    """Without names: the body goes back to the relaxed stance, the face back to its preset animation.
    With names: only those controls go back to rest."""
    if not _part(part):
        return _err("reset_controls", "invalid_argument", "part must be one of {}".format(list(PARTS)),
                    allowed=list(PARTS))
    if not _running():
        return _err("reset_controls", "not_running",
                    "the character only moves while Play or Simulate is running in the editor")
    if names is None:
        if part == "body":
            return stand()
        rig.detach("face")
        return _ok("reset_controls", part=part)
    if not isinstance(names, (list, tuple)) or not all(isinstance(n, str) for n in names):
        return _err("reset_controls", "invalid_argument", "names must be a list of control names")
    if part == "body":
        _cancel_action()
    _ensure_rig(part)
    rig.reset_controls(part, set(names) & set(rig.controls(part)))
    return _ok("reset_controls", part=part)


def stand():
    """Puts the body into the relaxed stance and cancels whatever it was doing, except walking."""
    if not _running():
        return _err("stand", "not_running",
                    "the character only moves while Play or Simulate is running in the editor")
    if rig.moving():
        _stop_move(False)
    _cancel_action()
    _ensure_rig()
    rig.stand("body")
    return _ok("stand")


# ------------------------------------------------------------------ dispatch

def call(command, **arguments):
    """Runs one documented command by name; never raises, never shows a dialog."""
    if command not in COMMANDS:
        return _err(str(command), "unknown_command", "unknown command {!r}".format(command),
                    commands=list(COMMANDS))
    try:
        return globals()[command](**arguments)
    except TypeError as error:
        return _err(command, "invalid_argument", "wrong arguments for {}: {}".format(command, error))
    except Exception as error:  # a bug on the digital human side must not break the brain
        unreal.log_warning("[DigitalHuman] {} failed: {}".format(command, error))
        return _err(command, "internal_error", "{}: {}".format(type(error).__name__, error))
