"""Paths and settings. Everything machine-specific comes from the project's .env file."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


def _path(name, default):
    value = os.getenv(name, "").strip()
    p = Path(os.path.expandvars(value)).expanduser() if value else Path(default)
    return p if p.is_absolute() else (ROOT / p).resolve()


DATA_DIR = _path("SOLARSITE_DATA_DIR", Path.home() / "SolarSiteAI" / "data")
IMAGERY_DIR = _path("SOLARSITE_IMAGERY_DIR", DATA_DIR / "mumbai_rgb")
ARCHIVE = _path("SOLARSITE_ARCHIVE", ROOT.parent / "SN5_roads_train_AOI_8_Mumbai.tar.gz")
CHECKPOINT = _path("SOLARSITE_CHECKPOINT", ROOT / "solarsite_unet_resnet34_best.pt")
SCENES_DIR = DATA_DIR / "scenes"
DB_PATH = DATA_DIR / "solarsite.db"
FRONTEND_DIST = _path("SOLARSITE_FRONTEND_DIST", ROOT / "frontend" / "dist")

# Resize factor applied before inference; see README, "Choosing the inference scale".
INFERENCE_SCALE = float(os.getenv("SOLARSITE_INFERENCE_SCALE") or 1.0)
WINDOW_M = float(os.getenv("SOLARSITE_WINDOW_M") or 220)
MAX_UPLOAD_MB = 60


def geoapify_key():
    return os.getenv("GEOAPIFY_API_KEY", "").strip()
