"""Screenshot capture — kept in RAM only, never written to disk by default."""
from PIL import ImageGrab

def capture():
    return ImageGrab.grab()
