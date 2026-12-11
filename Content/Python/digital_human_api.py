"""数字人控制接口：大脑程序调用的命令入口（分发器）。

接口说明见团队仓库 docs/01-数字人控制接口.md。文档里的每条命令这里都有同名函数：已经实现的走实现，
还没实现的返回 not_implemented 而不是报错，这样大脑那边可以一开始就按完整接口写代码。

这个模块只做“命令 → 结果”的映射，不含通信。通信由传输层负责（现在是编辑器里的本机通道），它把命令
转成一次调用，并把结果原样交给大脑：

    import digital_human_api as api
    print(api.report(api.call("set_emotion", label="happy", intensity=0.8)))

每条命令都立刻返回一个字典，不会弹窗、不会抛异常：ok 表示命令被接受，error 里是错误码。
"""
import json
import math

import unreal

import digital_human_commands as face

API_VERSION = "0.1.0"
EMOTIONS = ("idle", "happy", "sad", "fear", "surprise", "anger")
MODES = ("in_place", "interactive")
# Names reserved by the interface document. No body animation exists for them yet.
ACTIONS = ("wave", "nod", "shake_head", "point", "offer_hand")
SPEECH_ENCODINGS = ("pcm_s16le",)
COMMANDS = (
    "get_version", "get_state", "poll_events", "set_mode",
    "set_emotion", "speak_start", "speak_audio", "speak_end",
    "play_action", "stop_action", "move_to", "stop_move", "turn_to", "face_target",
)
IMPLEMENTED = {"get_version", "get_state", "poll_events", "set_mode", "set_emotion"}

_state = {"mode": "in_place", "emotion": None, "world": None}
_events = []


def _ok(command, warnings=(), **fields):
    return dict({"ok": True, "command": command, "error": None, "warnings": list(warnings)}, **fields)


def _err(command, code, message, **details):
    return dict({"ok": False, "command": command, "error": dict({"code": code, "message": message}, **details),
                 "warnings": []})


def _world():
    """The running world, or None. Starting or stopping Play/Simulate makes a new world, and the
    face is back at its default expression in it, so the remembered emotion is dropped."""
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_game_world()
    if world != _state["world"]:
        _state["world"], _state["emotion"] = world, None
    return world


def _running():
    return _world() is not None


def _number(value):
    """True for int/float (bool excluded) and finite."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _event(name, **fields):
    _events.append(dict({"event": name}, **fields))


def report(result):
    """One line the transport layer can hand to the brain unchanged."""
    return "DH_API " + json.dumps(result, ensure_ascii=False)


# ------------------------------------------------------------------ queries

def get_version():
    return _ok("get_version", api=API_VERSION, commands=list(COMMANDS), implemented=sorted(IMPLEMENTED))


def get_state():
    return _ok("get_state", running=_running(), mode=_state["mode"], emotion=_state["emotion"],
               speaking=False, action=None, moving=False, position=None)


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
    return _ok("set_mode", mode=mode, warnings=(
        "both modes behave the same for now: the character has no body actions yet",))


def set_emotion(label, intensity=1.0, fade_seconds=0.0):
    """Switches the facial expression. The switch is a hard cut: intensity and fade_seconds are
    accepted (and checked) but do not change anything until the expression component exists."""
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
    face.emotion(label)
    previous, _state["emotion"] = _state["emotion"], label
    warnings = []
    if previous != label:
        _event("emotion_changed", emotion=label)
    if intensity != 1.0 or fade_seconds != 0.0:
        warnings.append("intensity and fade_seconds were ignored: switching is a hard cut for now")
    return _ok("set_emotion", emotion=label, intensity_applied=False, fade_applied=False, warnings=warnings)


# ------------------------------------------------------------------ speech (not built yet)

def speak_start(sample_rate=16000, channels=1, encoding="pcm_s16le"):
    if encoding not in SPEECH_ENCODINGS:
        return _err("speak_start", "invalid_argument", "encoding must be one of {}".format(
            list(SPEECH_ENCODINGS)), allowed=list(SPEECH_ENCODINGS))
    return _err("speak_start", "not_implemented", "speech and lip sync are not built yet")


def speak_audio(audio_base64, sample_rate=16000, channels=1, encoding="pcm_s16le"):
    return _err("speak_audio", "not_implemented", "speech and lip sync are not built yet")


def speak_end():
    return _err("speak_end", "not_implemented", "speech and lip sync are not built yet")


# ------------------------------------------------------------------ body (not built yet)

def play_action(name, **params):
    if name not in ACTIONS:
        return _err("play_action", "invalid_argument", "unknown action {!r}; reserved names are {}".format(
            name, list(ACTIONS)), allowed=list(ACTIONS))
    return _err("play_action", "not_implemented", "body actions are not built yet")


def stop_action():
    return _err("stop_action", "not_implemented", "body actions are not built yet")


def move_to(x, y):
    if not (_number(x) and _number(y)):
        return _err("move_to", "invalid_argument", "x and y must be numbers (centimetres)")
    return _err("move_to", "not_implemented", "walking is not built yet")


def stop_move():
    return _err("stop_move", "not_implemented", "walking is not built yet")


def turn_to(yaw_deg):
    if not _number(yaw_deg):
        return _err("turn_to", "invalid_argument", "yaw_deg must be a number")
    return _err("turn_to", "not_implemented", "turning is not built yet")


def face_target(x, y):
    if not (_number(x) and _number(y)):
        return _err("face_target", "invalid_argument", "x and y must be numbers (centimetres)")
    return _err("face_target", "not_implemented", "turning is not built yet")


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
