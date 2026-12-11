"""大脑程序控制数字人的客户端：阶段一（编辑器里的本机通道）。

用法见同目录下的《01-数字人控制接口.md》。只依赖 Python 标准库。

只能在开着编辑器的那台电脑上用，不能用于发布版本。VR 版本会换一条运行时通道，
届时只需要换掉这个类里“把命令送过去”的部分（_post 和 call），命令和结果不变。
"""
import base64
import json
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


if __name__ == "__main__":
    dh = DigitalHuman()
    print(dh.call("get_version"))
    print(dh.call("set_emotion", label="happy", intensity=0.8))
    print(dh.call("set_emotion", label="idle"))
