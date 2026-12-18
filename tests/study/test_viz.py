import os
from study.viz import plot_evaluation_results


def test_plot_evaluation_results(tmp_path):
    """测试评测图表能否正常生成。"""
    output_path = tmp_path / "test_evaluation_results.png"

    plot_evaluation_results(
        coverage_rate=1.0,
        support_rate=1.0,
        save_path=output_path
    )

    assert os.path.exists(output_path)
    assert os.path.getsize(output_path) > 0
