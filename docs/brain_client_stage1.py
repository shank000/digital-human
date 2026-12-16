"""大脑程序控制数字人的客户端：阶段一（编辑器里的本机通道）。

用法见同目录下的《01-数字人控制接口.md》。只依赖 Python 标准库。

只能在开着编辑器的那台电脑上用，不能用于发布版本。VR 版本会换一条运行时通道，
届时只需要换掉这个类里“把命令送过去”的部分（_post 和 call），命令和结果不变。

直接运行会做一轮演示（编辑器要先进入播放或模拟）：
    python docs/brain_client_stage1.py           表情：开心，再回到待机
    python docs/brain_client_stage1.py body      身体：站姿、点头、摇头、挥手、伸手、走一米、转回来
"""
import base64
import json
import sys
import time
import urllib.request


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
    show(dh.call("set_emotion", label="happy", intensity=0.8))
    show(dh.call("set_emotion", label="idle"))


def settled(dh, limit=12.0):
    """Waits until no action or move is running and returns the state. Commands are asynchronous, and
    how long a gesture takes in wall-clock time depends on the frame rate, so ask instead of guessing."""
    waited = 0.0
    while waited < limit:
        state = dh.call("get_state")
        if state.get("action") is None and state.get("moving") is None:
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


if __name__ == "__main__":
    dh = DigitalHuman()
    show(dh.call("get_version"))
    if len(sys.argv) > 1 and sys.argv[1] == "body":
        demo_body(dh)
    else:
        demo_face(dh)
