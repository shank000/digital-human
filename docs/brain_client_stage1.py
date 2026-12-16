"""大脑程序控制数字人的客户端：阶段一（编辑器里的本机通道）。

用法见同目录下的《01-数字人控制接口.md》。只依赖 Python 标准库。

只能在开着编辑器的那台电脑上用，不能用于发布版本。VR 版本会换一条运行时通道，
届时只需要换掉这个类里“把命令送过去”的部分（_post 和 call），命令和结果不变。

直接运行会做一轮演示（编辑器要先进入播放或模拟）：
    python docs/brain_client_stage1.py           表情：开心（带淡入淡出），再回到待机
    python docs/brain_client_stage1.py body      身体：站姿、点头、摇头、挥手、伸手、走一米、转回来
    python docs/brain_client_stage1.py speech    说话：把一段本机合成的语音发过去，数字人开口说出来
"""
import base64
import json
import math
import os
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave


class DigitalHuman:
    def __init__(self, url="http://127.0.0.1:8000/mcp"):
        self.url, self.session, self.next_id = url, None, 0
        self._post({"jsonrpc": "2.0", "id": self._id(), "method": "initialize", "params": {
            "protocolVersion": "2025-03-26", "capabilities": {},
            "clientInfo": {"name": "brain", "version": "0.1"}}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"}, has_body=False)

    def call(self, command, **arguments):
        """调用一条接口命令，返回结果字典：ok、command、error、warnings，以及这条命令自己的字段。

        连不上编辑器、或编辑器那边出错时抛 RuntimeError；接口自己的错误（参数不对、未实现）
        不会抛异常，而是通过返回值里的 ok 和 error 表示。
        """
        source = "import digital_human_api as api\nprint(api.report(api.call({!r}, **{!r})))".format(
            command, arguments)
        # The editor loads any code that contains ".py" as a file path, so the code travels base64-encoded.
        code = "import base64;exec(base64.b64decode({!r}))".format(
            base64.b64encode(source.encode("utf-8")).decode("ascii"))
        reply = self._post({"jsonrpc": "2.0", "id": self._id(), "method": "tools/call",
                            "params": {"name": "execute_python", "arguments": {"python": code}}})
        if reply.get("error"):
            raise RuntimeError("transport error: {}".format(reply["error"]))
        text = "".join(part.get("text", "") for part in reply["result"].get("content", []))
        if reply["result"].get("isError"):
            raise RuntimeError("editor error: {}".format(text[-500:]))
        for line in text.splitlines():
            if line.startswith("DH_API "):
                return json.loads(line[len("DH_API "):])
        raise RuntimeError("no DH_API line in the reply: {}".format(text[-500:]))

    def _id(self):
        self.next_id += 1
        return self.next_id

    def _post(self, payload, has_body=True):
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        request = urllib.request.Request(self.url, json.dumps(payload).encode("utf-8"), headers, "POST")
        with urllib.request.urlopen(request, timeout=60) as response:
            self.session = response.headers.get("Mcp-Session-Id") or self.session
            text = response.read().decode("utf-8", errors="replace")
        data = None
        for line in text.splitlines():  # the reply is either plain JSON or SSE frames
            if line.startswith("data:"):
                data = json.loads(line[5:].strip())
        if data is None and text.strip().startswith("{"):
            data = json.loads(text)
        if data is None and has_body:
            raise RuntimeError("empty reply for " + payload.get("method", ""))
        return data


def show(result):
    """Prints one result compactly: what was accepted, or why it was not."""
    fields = {k: v for k, v in result.items() if k not in ("ok", "command", "error", "warnings", "commands")}
    if result["error"]:
        print("  {:<13} refused: {} ({})".format(result["command"], result["error"]["code"],
                                               result["error"]["message"]))
    else:
        print("  {:<13} {}".format(result["command"], json.dumps(fields, ensure_ascii=False)))
    for warning in result["warnings"]:
        print("  {:<13} warning: {}".format("", warning))
    return result


def demo_face(dh):
    show(dh.call("set_emotion", label="happy", fade_seconds=0.6))   # fades through the neutral face
    settled(dh)
    show(dh.call("set_emotion", label="idle"))


def speak_wav(dh, path, chunk_seconds=0.5):
    """Reads a WAV file (16-bit PCM, one channel) and sends it as an utterance. Returns (duration, results).

    This is the whole speaking interface: speak_start says what format the audio is in, speak_audio
    carries the sound in chunks, speak_end makes the character say it. A real brain streams the chunks
    as its speech synthesizer produces them instead of reading a file.
    """
    with wave.open(path, "rb") as audio:
        rate, width, channels = audio.getframerate(), audio.getsampwidth(), audio.getnchannels()
        if width != 2 or channels != 1:
            raise ValueError("need 16-bit mono PCM (convert with an audio library first)")
        pcm = audio.readframes(audio.getnframes())
    results = [dh.call("speak_start", sample_rate=rate, channels=1, encoding="pcm_s16le")]
    if not results[-1]["ok"]:
        return 0.0, results
    size = max(2, int(rate * chunk_seconds) * 2)
    for start in range(0, len(pcm), size):
        chunk = base64.b64encode(pcm[start:start + size]).decode("ascii")
        results.append(dh.call("speak_audio", audio_base64=chunk))
        if not results[-1]["ok"]:
            return 0.0, results
    results.append(dh.call("speak_end"))
    return len(pcm) / (2.0 * rate), results


def make_test_speech(text="Hello, this is the digital human speaking."):
    """Writes a short test utterance to a temporary WAV and returns its path. Uses the speech
    synthesizer that comes with Windows; without it, a few tones stand in for speech."""
    path = os.path.join(tempfile.gettempdir(), "digital_human_speech_test.wav")
    quoted = text.replace("'", "''")
    # A Chinese voice when Windows has one: the default voice may be English.
    pick = ("try { $s.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::NotSet, "
            "[System.Speech.Synthesis.VoiceAge]::NotSet, 0, "
            "[System.Globalization.CultureInfo]::GetCultureInfo('zh-CN')) } catch {}; ")
    command = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
               + pick
               + "$s.SetOutputToWaveFile('{}'); $s.Speak('{}'); $s.Dispose()".format(path, quoted))
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", command], check=True,
                       capture_output=True, timeout=60)
        with wave.open(path, "rb"):
            return path
    except Exception:
        pass
    rate = 16000
    with wave.open(path, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        for step in range(rate * 3 // int(rate * 0.25)):
            frequency = 220 if step % 2 else 330
            frames = b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * frequency * i / rate)))
                              for i in range(int(rate * 0.25)))
            out.writeframes(frames)
    return path


def settled(dh, limit=12.0):
    """Waits until no action, move or expression fade is running and returns the state. Commands are
    asynchronous, and how long a gesture takes in wall-clock time depends on the frame rate, so ask
    instead of guessing."""
    waited = 0.0
    while waited < limit:
        state = dh.call("get_state")
        if state.get("action") is None and state.get("moving") is None and not state.get("expression_fading"):
            return state
        time.sleep(0.25)
        waited += 0.25
    return state


def demo_body(dh):
    """One round of what the body can do now."""
    show(dh.call("set_mode", mode="in_place"))
    show(dh.call("stand"))
    for name in ("nod", "shake_head", "wave", "offer_hand"):
        show(dh.call("play_action", name=name))
        settled(dh)                                      # or poll_events until action_finished arrives
    show(dh.call("move_to", x=100, y=0, gait="walk"))   # forward one metre in stage coordinates
    show(settled(dh))
    show(dh.call("face_target", x=0, y=0))              # look back at where she started
    settled(dh)
    show(dh.call("turn_to", yaw_deg=0))
    show(settled(dh))
    print("  events:", show(dh.call("poll_events"))["events"])


def wait_until_spoken(dh, limit=30.0):
    """Waits until the utterance has played and returns the state."""
    waited = 0.0
    while waited < limit:
        state = dh.call("get_state")
        if not state.get("speaking"):
            return state
        time.sleep(0.25)
        waited += 0.25
    return state


def demo_speech(dh):
    """The character says a sentence made on this computer, then the expression comes back."""
    path = make_test_speech("你好，我是数字人。很高兴认识你。")
    show(dh.call("set_emotion", label="happy"))
    duration, results = speak_wav(dh, path)
    for result in results[-1:]:
        show(result)
    state = dh.call("get_state")
    print("  speaking right after speak_end:", state.get("speaking"), "| audio length: {:.2f} s".format(duration))
    show(wait_until_spoken(dh, duration + 20.0))
    print("  events:", show(dh.call("poll_events"))["events"])


if __name__ == "__main__":
    dh = DigitalHuman()
    show(dh.call("get_version"))
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "body":
        demo_body(dh)
    elif mode == "speech":
        demo_speech(dh)
    else:
        demo_face(dh)
