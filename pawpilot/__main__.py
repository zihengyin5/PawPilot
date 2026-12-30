import sys
from .screen import capture
from .planner import next_step
from .safety import confirm
from .executor import execute

def main():
    goal = " ".join(sys.argv[1:]) or input("Goal: ")
    model = "qwen2.5vl:7b"
    history = []
    for _ in range(50):
        step = next_step(model, goal, history, capture())
        print(step.get("reason", ""))
        if step.get("done"): print("✅ Done"); break
        if not confirm(step["action"]): print("⛔ Stopped by user"); break
        execute(step["action"]); history.append(step)

if __name__ == "__main__":
    main()
