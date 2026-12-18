import numpy as np

from ml.core import PCADetector, binary_metrics, calibrate, first_sustained, windows


def test_windows_are_causal():
    run = np.arange(10, dtype=float)[:, None]
    w = windows(run, 3)
    assert w.shape == (10, 3, 1)
    assert w[0, :, 0].tolist() == [0, 0, 0] and w[5, :, 0].tolist() == [3, 4, 5]


def test_calibration_gives_one_percent_on_validation():
    rng = np.random.default_rng(0)
    stats = {"a": rng.chisquare(3, 20000), "b": rng.chisquare(5, 20000)}
    cal = calibrate(stats)
    assert abs(cal.alarm(stats).mean() - 0.01) < 0.002


def test_pca_detects_mean_shift():
    rng = np.random.default_rng(1)
    cov = np.eye(6) + 0.8
    normal = [rng.multivariate_normal(np.zeros(6), cov, 3000)]
    det = PCADetector(0.9).fit(normal)
    cal = calibrate(det.stats([rng.multivariate_normal(np.zeros(6), cov, 3000)]))
    shifted = rng.multivariate_normal(np.zeros(6), cov, 500) + np.array([0, 0, 4, -4, 0, 0])
    assert cal.alarm(det.stats([shifted])).mean() > 0.9


def test_metrics_and_delay():
    y = np.array([0, 0, 1, 1, 1, 1], bool)
    a = np.array([0, 1, 0, 1, 1, 1], bool)
    m = binary_metrics(y, a, a.astype(float))
    assert m["tp"] == 3 and m["fp"] == 1 and round(m["recall"], 2) == 0.75
    assert first_sustained(a, 3) == 3
