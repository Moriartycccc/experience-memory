"""Strict loopback client for the local llama.cpp chat endpoint."""
from http.client import HTTPConnection, HTTPException
import json
from .settings import setting


class GenerationError(Exception):
    """Never include transcript, model response or credentials in an error."""


def _unique(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError("duplicate key")
        obj[k] = v
    return obj


class LocalChat:
    def __init__(self, port, model="local", timeout=75):
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("bad local port")
        self.port, self.model, self.timeout = port, model, timeout

    def __call__(self, system, data, schema):
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
        ]
        body = json.dumps({
            "model": self.model, "messages": messages,
            "stream": False, "temperature": 0, "seed": 37, "max_tokens": 650,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "episode", "strict": True, "schema": schema}
            }
        }, ensure_ascii=False).encode()
        headers = {"Content-Type": "application/json"}
        key = setting("LOCAL_KEY")
        if key:
            headers["Authorization"] = "Bearer " + key
        # A literal loopback destination, no proxy handling and no redirect following.
        conn = HTTPConnection("127.0.0.1", self.port, timeout=self.timeout)
        try:
            conn.request("POST", "/v1/chat/completions", body=body, headers=headers)
            response = conn.getresponse()
            if response.status != 200:
                raise GenerationError("local endpoint returned HTTP %d" % response.status)
            raw = response.read(65537)
            if len(raw) > 65536:
                raise GenerationError("oversize response")
            choice = json.loads(raw, object_pairs_hook=_unique)["choices"][0]
            if choice["finish_reason"] != "stop":
                raise GenerationError("incomplete response")
            return json.loads(choice["message"]["content"], object_pairs_hook=_unique)
        except (HTTPException, OSError, KeyError, IndexError, TypeError, ValueError, RecursionError):
            raise GenerationError("local model unavailable or invalid output") from None
        finally:
            conn.close()
