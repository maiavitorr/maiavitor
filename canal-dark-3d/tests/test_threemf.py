import pytest

from cdark.threemf import extract_thumbnail, read_3mf
from conftest import SAMPLE_3MF

pytestmark = pytest.mark.skipif(not SAMPLE_3MF.exists(), reason="3mf de exemplo ausente")


def test_reads_real_project():
    info = read_3mf(SAMPLE_3MF)
    assert info.name == "dog candle"
    assert info.printer_model == "Bambu Lab A1"
    assert info.nozzle_mm == pytest.approx(0.4)
    assert info.layer_height_mm == pytest.approx(0.2)
    assert info.filaments[0] == "PLA Matte"
    assert len(info.colors) == 4 and info.colors[0].startswith("#")


def test_facts_never_contain_unknowns():
    facts = read_3mf(SAMPLE_3MF).facts()
    # o projeto não foi fatiado: não pode haver tempo/peso inventado
    assert "tempo_estimado_s" not in facts and "peso_estimado_g" not in facts
    assert all(v not in (None, "", []) for v in facts.values())


def test_thumbnail(tmp_path):
    out = extract_thumbnail(SAMPLE_3MF, tmp_path / "plate.png")
    assert out and out.read_bytes()[:4] == b"\x89PNG"
