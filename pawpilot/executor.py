"""Mouse & keyboard execution via pyautogui."""
import pyautogui
pyautogui.FAILSAFE = True  # slam mouse to corner to abort

def execute(action: dict):
    t = action["type"]
    if t == "click": pyautogui.click(action["x"], action["y"])
    elif t == "type": pyautogui.typewrite(action["text"], interval=0.02)
    elif t == "key": pyautogui.press(action["text"])
    elif t == "scroll": pyautogui.scroll(action.get("y", -5))
    elif t == "wait": pyautogui.sleep(1)
    else: raise ValueError(f"unknown action {t}")
