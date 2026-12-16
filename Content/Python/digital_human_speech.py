"""数字人说话：把大脑送来的语音 PCM 写成临时 WAV，从数字人身上播出来，并让下巴跟着音量张合。

这是最小可行性实现，用来把“大脑 → 数字人开口”这条链路跑通并留给大脑组对接，不是最终方案：
  - 音频先攒齐，speak_end 之后才开始播放（不是边收边播），所以开口有一段延迟；
  - 嘴巴按音量张合，不是按音素的口型；
  - 说话期间脸交给脸部控制绑定（表情片段暂停），说完恢复原来的表情；
  - 声音不随距离衰减。打包成 VR 版本时应换成能直接吃 PCM 的方案
    （SoundWaveProcedural、Runtime Audio Importer 等），接口不变。
"""
import base64
import os
import struct
import wave

import unreal

import digital_human_rig as rig

ENCODINGS = ("pcm_s16le",)
MAX_SECONDS = 120        # longest utterance accepted
WINDOW = 0.02            # seconds per loudness sample
JAW = "CTRL_C_jaw_openExtreme"
JAW_TRAVEL = 0.55        # how far the jaw opens at the loudest moment

_state = {"buffer": None, "rate": 16000, "channels": 1, "player": None, "component": None,
          "envelope": [], "phase": None, "jaw": 0.0, "started": 0.0, "duration": 0.0}


def start(sample_rate=16000, channels=1, encoding="pcm_s16le"):
    """Begins an utterance and states the format of the audio that follows."""
    if encoding not in ENCODINGS:
        raise ValueError("encoding must be one of {}".format(list(ENCODINGS)))
    if not isinstance(sample_rate, int) or not 8000 <= sample_rate <= 48000:
        raise ValueError("sample_rate must be a whole number from 8000 to 48000")
    if channels != 1:
        raise ValueError("only one channel is accepted for now")
    _state.update(buffer=bytearray(), rate=sample_rate, channels=channels, encoding=encoding)
    return buffered_seconds()


def feed(audio_base64):
    """Appends a chunk of audio (base64 of 16-bit little-endian PCM). Returns the seconds buffered."""
    if _state["buffer"] is None:
        raise RuntimeError("speak_start has not been called")
    try:
        chunk = base64.b64decode(audio_base64, validate=True)
    except Exception:
        raise ValueError("audio_base64 is not valid base64")
    if len(chunk) % (2 * _state["channels"]):
        raise ValueError("the audio chunk cuts a sample in half")
    if buffered_seconds() + len(chunk) / (2 * _state["channels"] * _state["rate"]) > MAX_SECONDS:
        raise ValueError("an utterance may not be longer than {} seconds".format(MAX_SECONDS))
    _state["buffer"] += chunk
    return buffered_seconds()


def end():
    """Finishes the utterance: plays it and moves the jaw. Returns how long it takes in seconds."""
    data = bytes(_state["buffer"] or b"")
    _state["buffer"] = None
    if not data:
        raise ValueError("no audio was sent between speak_start and speak_end")
    _state["envelope"] = _loudness(data)
    _state["duration"] = len(data) / (2 * _state["channels"] * _state["rate"])
    _state["phase"], _state["started"], _state["jaw"] = "opening", 0.0, 0.0
    player = _player()
    path = _write_wav(data)
    if not player.open_file(path):
        _state["phase"] = None
        raise RuntimeError("the media player could not open " + path)
    if not rig.is_attached("face"):
        rig.attach("face")
    _ensure_ticking()
    return round(_state["duration"], 2)


def stop():
    """Stops the playback and the jaw movement. No callback runs; the caller brings the face back."""
    _state["phase"] = None
    if _state["player"] is not None:
        _state["player"].close()
    _release_face()


def speaking():
    return _state["phase"] is not None


def set_finished_callback(callback):
    """callback(duration_seconds) runs when an utterance has played to its end."""
    global _finish_callback
    _finish_callback = callback


def buffered_seconds():
    return round(len(_state["buffer"] or b"") / (2 * _state["channels"] * _state["rate"]), 3)


def _loudness(data):
    """Loudness of each 20 ms window, scaled so the loudest windows open the jaw fully."""
    samples = struct.unpack("<{}h".format(len(data) // 2), data)
    width = max(1, int(_state["rate"] * WINDOW))
    values = []
    for start in range(0, len(samples), width):
        window = samples[start:start + width]
        values.append((sum(s * s for s in window) / len(window)) ** 0.5)
    peak = sorted(values)[int(len(values) * 0.95)] or 1.0
    return [min(1.0, (v / peak) ** 0.6) for v in values]


def _write_wav(data):
    folder = os.path.join(unreal.Paths.project_saved_dir(), "Speech")
    if not os.path.isdir(folder):
        os.makedirs(folder)
    path = os.path.join(folder, "speech_{}.wav".format(_counter()))
    with wave.open(path, "wb") as out:
        out.setnchannels(_state["channels"])
        out.setsampwidth(2)
        out.setframerate(_state["rate"])
        out.writeframes(data)
    return path


def _counter():
    value = getattr(unreal, "_digital_human_speech_counter", 0) + 1
    unreal._digital_human_speech_counter = value
    return value


def _player():
    """The media player and its sound component on the character (made once per running world)."""
    player, component = _state["player"], _state["component"]
    alive = player is not None and component is not None and not component.is_being_destroyed() \
        and component.get_owner() == rig.character()
    if alive:
        player.close()
    else:
        player = unreal.MediaPlayer()
        component = rig._add_component(rig.character(), unreal.MediaSoundComponent)
        component.set_media_player(player)
        _state.update(player=player, component=component)
    return player


def _seconds(span):
    days, hours, minutes, seconds, millis = span.to_tuple()
    return ((days * 24 + hours) * 60 + minutes) * 60 + seconds + millis / 1000.0


def _ensure_ticking():
    # The handle lives on the unreal module so that reloading this file does not register a second tick.
    if getattr(unreal, "_digital_human_speech_tick", None) is None:
        unreal._digital_human_speech_tick = unreal.register_slate_post_tick_callback(_tick)


def _tick(delta):
    global _finish_callback
    phase = _state["phase"]
    if phase is None:
        return
    player = _state["player"]
    if player is None or rig.character() is None:
        _state["phase"] = None
        return
    if phase == "opening":
        if not player.is_ready():
            return
        _state["phase"] = "playing"
        player.play()
        return
    elapsed = _seconds(player.get_time())
    if player.is_playing() or _state["started"] < 0.25:
        _state["started"] += delta
        _move_jaw(elapsed, delta)
        return
    duration, _state["phase"] = _state["duration"], None
    _release_face()
    if _finish_callback is not None:
        _finish_callback(round(duration, 2))


def _move_jaw(elapsed, delta):
    comp = rig.rig_component("face")
    if comp is None:
        return
    envelope = _state["envelope"]
    index = min(int(elapsed / WINDOW), len(envelope) - 1)
    target = JAW_TRAVEL * (envelope[index] if index >= 0 else 0.0)
    jaw = max(target, _state["jaw"] - delta * 2.5)  # opens at once, closes more slowly
    _state["jaw"] = jaw
    comp.set_control_float(JAW, jaw)


def _release_face():
    if rig.is_attached("face"):
        rig.detach("face")
    _state["jaw"] = 0.0


_finish_callback = None
