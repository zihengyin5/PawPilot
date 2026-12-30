import unittest

import requests

from pawpilot.ollama_client import ModelNotFound, OllamaClient, OllamaNotRunning


class FakeResponse:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code = status
        self._payload = payload or {}
        self.text = text

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, get=None, post=None, exc=None):
        self._get, self._post, self._exc = get, post, exc
        self.posted = None

    def get(self, url, timeout=None):
        if self._exc:
            raise self._exc
        return self._get

    def post(self, url, json=None, timeout=None):
        if self._exc:
            raise self._exc
        self.posted = (url, json)
        return self._post


MODELS = FakeResponse(payload={"models": [{"name": "qwen2.5vl:7b"},
                                          {"name": "llama3.2:latest"}]})


class TestOllamaClient(unittest.TestCase):
    def test_check_ok_and_missing(self):
        client = OllamaClient(session=FakeSession(get=MODELS))
        self.assertIn("qwen2.5vl:7b", client.check("qwen2.5vl:7b"))
        client.check("llama3.2")  # bare name matches :latest
        with self.assertRaises(ModelNotFound) as ctx:
            client.check("nope:1b")
        self.assertIn("ollama pull nope:1b", str(ctx.exception))

    def test_not_running_message(self):
        client = OllamaClient(session=FakeSession(exc=requests.ConnectionError()))
        with self.assertRaises(OllamaNotRunning) as ctx:
            client.list_models()
        self.assertIn("ollama serve", str(ctx.exception))

    def test_chat_sends_json_format_and_image(self):
        class Img:
            def save(self, buf, format=None):
                buf.write(b"png-bytes")
        session = FakeSession(post=FakeResponse(
            payload={"message": {"content": '{"done": true}'}}))
        client = OllamaClient(session=session)
        out = client.chat("m", [{"role": "user", "content": "hi"}], image=Img())
        self.assertEqual(out, '{"done": true}')
        url, payload = session.posted
        self.assertTrue(url.endswith("/api/chat"))
        self.assertEqual(payload["format"], "json")
        self.assertIn("images", payload["messages"][-1])

    def test_chat_404_is_model_not_found(self):
        client = OllamaClient(session=FakeSession(post=FakeResponse(status=404)))
        with self.assertRaises(ModelNotFound):
            client.chat("ghost", [{"role": "user", "content": "hi"}])


if __name__ == "__main__":
    unittest.main()
