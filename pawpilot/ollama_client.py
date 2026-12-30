"""Talk to a local Ollama model. Nothing leaves the machine."""
import base64, io, requests

OLLAMA = "http://127.0.0.1:11434"

def chat(model: str, messages: list, image=None) -> str:
    if image is not None:
        buf = io.BytesIO(); image.save(buf, format="PNG")
        messages[-1]["images"] = [base64.b64encode(buf.getvalue()).decode()]
    r = requests.post(f"{OLLAMA}/api/chat", json={
        "model": model, "messages": messages, "stream": False}, timeout=300)
    r.raise_for_status()
    return r.json()["message"]["content"]
