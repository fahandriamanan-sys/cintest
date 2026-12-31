import os
import sys
from pathlib import Path

os.environ["CINTEST_LANG"] = "fr"       # ces tests lisent les messages en français ; voir test_english.py
sys.path.insert(0, str(Path(__file__).parent.parent))
