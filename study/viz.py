import matplotlib.pyplot as plt


def plot_evaluation_results(
    coverage_rate,
    support_rate,
    save_path="evaluation_results.png"
):
    """绘制重点覆盖率和来源支持率。"""

    names = ["Important Coverage", "Source Support"]
    values = [
        coverage_rate * 100,
        support_rate * 100
    ]

    plt.figure(figsize=(8, 5))

    bars = plt.bar(names, values)

    plt.ylim(0, 110)
    plt.ylabel("Rate (%)")
    plt.title("Knowledge Management Evaluation")

    # 在柱状图上显示具体百分比
    for bar, value in zip(bars, values):
        plt.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height() + 2,
            f"{value:.2f}%",
            ha="center"
        )

    plt.tight_layout()

    plt.savefig(save_path, dpi=300)
    plt.close()

    print(f"评测图表已保存：{save_path}")
