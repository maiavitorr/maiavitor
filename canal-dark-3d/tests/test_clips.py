import pytest

from cdark.clips import Window, analyze, make_plan, probe
from conftest import needs_ffmpeg


def W(i, motion, luma=128.0, size=4.0):
    return Window(i * size, (i + 1) * size, motion, luma)


def test_plan_fits_target_untouched():
    p = make_plan(30, [W(i, 0.1) for i in range(8)], 4, target_s=55, max_speedup=20)
    assert p.segments == [(0.0, 30)] and p.speed == 1.0 and p.out_seconds == pytest.approx(30)


def test_plan_speeds_up_whole_video_within_budget():
    p = make_plan(300, [W(i, 0.1) for i in range(75)], 4, target_s=55, max_speedup=20)
    assert len(p.segments) == 1 and p.out_seconds == pytest.approx(55)


def test_plan_long_footage_picks_most_active_windows_in_order():
    # 400 janelas de 4 s (1600 s); só as janelas 100..149 têm movimento
    ws = [W(i, 0.9 if 100 <= i < 150 else 0.01) for i in range(400)]
    p = make_plan(1600, ws, 4, target_s=10, max_speedup=20)   # orçamento = 200 s de origem
    assert p.speed <= 20 and p.out_seconds == pytest.approx(10, rel=0.02)
    starts = [a for a, _ in p.segments]
    assert starts == sorted(starts)
    assert all(a < b for a, b in p.segments)
    assert all(p.segments[i][1] <= p.segments[i + 1][0] for i in range(len(p.segments) - 1))
    assert p.segments[0][0] == 400.0 and p.segments[-1][1] == 600.0   # exatamente o trecho ativo


def test_plan_ignores_black_frames():
    ws = [W(i, 0.9, luma=2.0) for i in range(10)] + [W(i, 0.2) for i in range(10, 400)]
    p = make_plan(1600, ws, 4, target_s=10, max_speedup=20)
    assert all(a >= 40.0 for a, _ in p.segments)      # nada das janelas pretas (0..40 s)


@needs_ffmpeg
def test_probe_and_analyze(small_video):
    pr = probe(small_video)
    assert (pr.width, pr.height) == (320, 180) and pr.duration == pytest.approx(100, abs=0.5)
    ws = analyze(small_video, 4.0)
    assert len(ws) == 25 and ws[0].start == 0.0
    assert all(0 <= w.motion <= 1 and 0 <= w.brightness <= 255 for w in ws)
