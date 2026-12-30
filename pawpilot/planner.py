"""Break a goal into steps using the local model + current screen."""
import json
from .ollama_client import chat

PROMPT = """You control a computer. Given the goal and a screenshot, output ONLY JSON:
{"done": bool, "action": {"type": "click|type|key|scroll|wait", "x": int, "y": int, "text": str}, "reason": str}
Coordinates are pixels in the screenshot."""

def next_step(model: str, goal: str, history: list, screenshot) -> dict:
    msgs = [{"role": "system", "content": PROMPT},
            {"role": "user", "content": f"Goal: {goal}\nHistory: {history}\nWhat is the next single action?"}]
    raw = chat(model, msgs, image=screenshot)
    start, end = raw.find("{"), raw.rfind("}") + 1
    return json.loads(raw[start:end])
