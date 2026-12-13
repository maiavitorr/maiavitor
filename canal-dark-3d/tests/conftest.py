import shutil
import subprocess
from pathlib import Path

import pytest

from cdark.config import load_config

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_3MF = REPO_ROOT / "AMS_DOG_CANDLE_dachshund_dapple.3mf"

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg ausente")


def _ff(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="session")
def small_video(tmp_path_factory) -> Path:
    """Vídeo sintético de 100 s (paisagem 320x180, 25 fps, GOP curto)."""
    p = tmp_path_factory.mktemp("media") / "dachshund_timelapse.mp4"
    _ff("-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25:duration=100", "-c:v", "libx264", "-g", "50",
        "-crf", "28", str(p))
    return p


@pytest.fixture(scope="session")
def music_dir(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("music")
    _ff("-f", "lavfi", "-i", "sine=frequency=440:duration=5", str(d / "tom.wav"))
    return d


@pytest.fixture
def cfg(tmp_path):
    c = load_config(None)
    c["_base"] = str(tmp_path)
    c["render"]["short"].update(max_seconds=6, max_speedup=2)
    c["render"]["long"].update(max_seconds=20, max_speedup=2)
    c["render"]["music_dir"] = str(tmp_path / "sem_musica")
    return c
