"""语音输出接口的最小单元测试。

在大脑那一侧运行（编辑器要先进入播放或模拟）：

    python docs/speech_test.py

它用 Windows 自带的语音合成生成一句话，按接口文档的方式发给数字人（speak_start → speak_audio
→ speak_end），然后检查：每条命令都被接受、数字人报告“正在说话”、说完后收到 speech_finished
事件、说完后表情恢复；说话期间请求换表情会等到说完再生效，不打断下巴；再检查几种错误输入会被
拒绝而不是崩溃。全部通过时退出码为 0。运行时会从音箱里听到这句话。
"""
import os
import sys
import time
import unittest
import wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from brain_client_stage1 import DigitalHuman, make_test_speech, speak_wav  # noqa: E402


class SpeechTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dh = DigitalHuman()
        cls.wav = make_test_speech("大家好，这是语音接口的测试。")
        with wave.open(cls.wav, "rb") as audio:
            cls.rate, cls.frames = audio.getframerate(), audio.getnframes()
            cls.pcm = audio.readframes(cls.frames)
        cls.duration = cls.frames / float(cls.rate)

    def state(self):
        return self.dh.call("get_state")

    def wait_until_spoken(self, limit):
        waited = 0.0
        while waited < limit:
            state = self.state()
            if not state.get("speaking"):
                return state
            time.sleep(0.25)
            waited += 0.25
        return state

    def test_01_character_is_running(self):
        self.assertTrue(self.state().get("running"), "编辑器没有进入播放或模拟")

    def test_02_speaks_and_reports_finished(self):
        self.dh.call("poll_events")  # start with an empty queue
        show = self.dh.call("set_emotion", label="happy")
        self.assertTrue(show["ok"], show)
        duration, results = speak_wav(self.dh, self.wav)
        for result in results:
            self.assertTrue(result["ok"], result)
        self.assertAlmostEqual(duration, self.duration, places=2)
        self.assertAlmostEqual(results[-1]["duration"], self.duration, delta=0.1)
        self.assertTrue(self.state().get("speaking"), "speak_end 之后应该马上处于说话状态")
        state = self.wait_until_spoken(self.duration + 20.0)
        self.assertFalse(state.get("speaking"), "超过预期时间仍在说话")
        events = self.dh.call("poll_events")["events"]
        finished = [e for e in events if e["event"] == "speech_finished"]
        self.assertEqual(len(finished), 1, events)
        self.assertAlmostEqual(finished[0]["duration"], self.duration, delta=0.1)
        self.assertEqual(state.get("emotion"), "happy", "说完后表情应该恢复")

    def test_03_bad_input_is_refused(self):
        self.dh.call("poll_events")
        code = lambda result: result["error"]["code"] if result["error"] else None  # noqa: E731
        self.assertEqual(code(self.dh.call("speak_end")), "invalid_state")            # no audio yet
        self.assertEqual(code(self.dh.call("speak_start", encoding="mp3")), "invalid_argument")
        self.assertEqual(code(self.dh.call("speak_start", channels=2)), "invalid_argument")
        result = self.dh.call("speak_start", sample_rate=self.rate)
        self.assertTrue(result["ok"], result)
        self.assertEqual(code(self.dh.call("speak_audio", audio_base64="not base64!")), "invalid_argument")
        self.assertEqual(code(self.dh.call("speak_audio", audio_base64="AAA")), "invalid_argument")  # half a sample
        self.assertEqual(code(self.dh.call("speak_end")), "invalid_state")            # nothing valid was buffered
        self.assertFalse(self.state().get("speaking"))

    def test_04_second_speech_starts_cleanly(self):
        duration, results = speak_wav(self.dh, self.wav)
        self.assertTrue(results[-1]["ok"], results[-1])
        state = self.wait_until_spoken(duration + 20.0)
        self.assertFalse(state.get("speaking"))
        self.assertEqual([e["event"] for e in self.dh.call("poll_events")["events"]], ["speech_finished"])

    def test_05_expression_requested_during_speech_waits(self):
        self.dh.call("poll_events")
        duration, results = speak_wav(self.dh, self.wav)
        self.assertTrue(results[-1]["ok"], results[-1])
        result = self.dh.call("set_emotion", label="sad")
        self.assertTrue(result["ok"], result)
        self.assertTrue(any("speech" in warning for warning in result["warnings"]), result["warnings"])
        state = self.state()
        self.assertTrue(state.get("speaking"))
        self.assertTrue(state["body"]["face_rig"], "说话期间脸应该继续由控制器驱动下巴")
        state = self.wait_until_spoken(duration + 20.0)
        self.assertEqual(state.get("emotion"), "sad", "说完后应该是说话期间请求的表情")


if __name__ == "__main__":
    unittest.main(verbosity=2)
