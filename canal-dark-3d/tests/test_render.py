import pytest

from cdark.clips import Plan, probe
from cdark.render import extract_frame, pick_music, render
from conftest import needs_ffmpeg

pytestmark = needs_ffmpeg

# Contexto: a 1ª versão usava um `trim` por segmento sobre UMA entrada e, num arquivo sintético de
# 395 MB (720p, alta entropia), perdeu 40 s de segmentos em silêncio (35,0 s em vez de 55,0 s).
# Hoje cada segmento é uma entrada com seek (-ss/-t); com esse arquivo grande deu 55,00 s (validado
# à mão — o arquivo é grande demais para ficar no teste). Este teste NÃO reproduz aquela falha (o
# código antigo também passava num arquivo pequeno): ele só garante que a duração de saída bate com
# o plano em múltiplos segmentos e que ninguém reintroduza um erro de contagem grosseiro.
SEGS = [(0.0, 3.0), (10.0, 14.0), (30.0, 33.0), (50.0, 52.0), (80.0, 100.0)]   # 32 s de origem


def test_multi_segment_duration_is_exact(small_video, cfg, tmp_path):
    plan = Plan(SEGS, speed=2.0)                       # 16 s de saída
    out = render(small_video, tmp_path / "s.mp4", plan, "short", cfg, hook_text="Teste de abertura")
    pr = probe(out)
    assert (pr.width, pr.height) == (1080, 1920)
    assert pr.duration == pytest.approx(plan.out_seconds, abs=0.2)
    assert not pr.has_audio


def test_horizontal_format(small_video, cfg, tmp_path):
    out = render(small_video, tmp_path / "l.mp4", Plan([(0.0, 10.0)], 1.0), "long", cfg)
    pr = probe(out)
    assert (pr.width, pr.height) == (1920, 1080) and pr.duration == pytest.approx(10, abs=0.2)


def test_crop_fit_mode(small_video, cfg, tmp_path):
    cfg["render"]["fit"] = "crop"
    out = render(small_video, tmp_path / "c.mp4", Plan([(0.0, 4.0)], 1.0), "short", cfg)
    assert (probe(out).width, probe(out).height) == (1080, 1920)


def test_music_is_mixed_and_trimmed(small_video, cfg, music_dir, tmp_path):
    cfg["render"]["music_dir"] = str(music_dir)
    music = pick_music(cfg, "chave")
    assert music and music.name == "tom.wav"                 # arquivo de 5 s, vídeo de 8 s -> precisa repetir
    out = render(small_video, tmp_path / "m.mp4", Plan([(0.0, 8.0)], 1.0), "short", cfg, music=music)
    pr = probe(out)
    assert pr.has_audio and pr.duration == pytest.approx(8, abs=0.3)


def test_no_music_dir_means_silent(cfg):
    assert pick_music(cfg, "x") is None


def test_extract_frame(small_video, tmp_path):
    f = extract_frame(small_video, 5.0, tmp_path / "f.jpg", width=640)
    assert f.exists() and f.stat().st_size > 1000
