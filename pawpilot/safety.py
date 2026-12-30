"""Safety gate: risky actions need explicit human confirmation."""
RISKY = {"click", "type", "key"}

def confirm(action: dict, auto: bool = False) -> bool:
    if auto or action.get("type") not in RISKY:
        return True
    ans = input(f"🐾 PawPilot wants to {action}. Allow? [y/N] ").strip().lower()
    return ans == "y"
