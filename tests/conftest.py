import os
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp()
os.environ["CCI_DATA_DIR"] = _tmp
os.environ["CCI_AUTO_FILE"] = os.path.join(_tmp, "branches_auto.yaml")
os.environ.pop("DATABASE_URL", None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
