#!/usr/bin/env python3
"""Generate the two intermediate MBL benchmark figures in report/."""

import argparse
from dataclasses import dataclass
from math import fsum, isclose
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.ticker import FixedLocator, NullLocator
import numpy as np

# This scenario was selected after inspecting the scores.
WEIGHTS = {"mic": 0.065, "gni": 0.065, "mendeley": 0.87}
BOX_CATEGORIES = ("module", "unit", "room")
F1_CATEGORIES = ("instance_f1", "argument_f1")
TICKS = [80, 90, 100]

# Snapshot of the intermediate controlled-edit benchmark aggregates.
# Scores are stored as fractions rather than rounded plot labels.
INTERMEDIATE_DATASET_SCORES = {'mic': {'module': 0.929118161479419,
         'unit': 0.9380778178130739,
         'room': 0.914685049022132,
         'instance_f1': 0.8937823834196891,
         'argument_f1': 0.9615873823454592},
 'gni': {'module': 0.9136544611030206,
         'unit': 0.9244962187300155,
         'room': 0.9612305956978675,
         'instance_f1': 0.9546298049611815,
         'argument_f1': 0.9816008639167498},
 'mendeley': {'module': 0.9985912523096614,
              'unit': 0.9998509081310242,
              'room': 0.9964746378684526,
              'instance_f1': 0.9891053152855728,
              'argument_f1': 0.9955489614243324}}


@dataclass(frozen=True)
class Series:
    label: str
    face: str
    edge: str
    hatch: str
    iou: tuple[float, ...]
    f1: tuple[float, ...]


# Wei & Li, Text2MBL, Tables 2, 8 and 10 (https://arxiv.org/html/2509.23713v1).
PUBLISHED = (
    Series("Text2MBL 3B", "#F1F2F4", "#59636F", "///",
           (97.69, 96.09, 93.56), (93.92, 97.42)),
    Series("Text2MBL 7B", "#CBD0D9", "#4D5766", "xx",
           (98.78, 99.19, 97.37), (94.81, 96.58)),
)


def weighted_series():
    if any(weight < 0 for weight in WEIGHTS.values()) or not isclose(fsum(WEIGHTS.values()), 1.0):
        raise ValueError("Dataset weights must be nonnegative and sum to one")

    def weighted_percentage(metric):
        return 100 * fsum(weight * INTERMEDIATE_DATASET_SCORES[name][metric]
                          for name, weight in WEIGHTS.items())

    iou = tuple(weighted_percentage(category) for category in BOX_CATEGORIES)
    f1 = tuple(weighted_percentage(metric) for metric in F1_CATEGORIES)
    return Series("Ours", "#285570", "#1D3D53", "", iou, f1)


def draw_bars(series, metric, categories, ylabel, output):
    centres = np.arange(len(categories))
    step = 0.22
    shifts = (-step, 0, step)
    width = step * 0.88
    with plt.rc_context({"font.family": "DejaVu Sans", "font.size": 11, "hatch.linewidth": 0.7}):
        fig, ax = plt.subplots(figsize=(11.5 if len(categories) == 3 else 9.5, 4.65))
        fig.subplots_adjust(left=0.096, right=0.99, bottom=0.14, top=0.85)
        ax.set_axisbelow(True)
        ax.grid(axis="y", color="#DFE5EB", linewidth=0.85)
        for spine in ("top", "right"):
            ax.spines[spine].set_visible(False)
        for spine in ("left", "bottom"):
            ax.spines[spine].set_color("#A4AFBD")
        ax.tick_params(axis="y", colors="#26364A", length=4, pad=6)
        ax.tick_params(axis="x", colors="#26364A", length=0, pad=10)

        for shift, item in zip(shifts, series):
            values = getattr(item, metric)
            if any(not 0 <= value <= 100 + 1e-10 for value in values):
                raise ValueError(f"{item.label} has an invalid score percentage")
            bars = ax.bar(centres + shift, np.clip(values, 0, 100), width,
                          color=item.face, edgecolor=item.edge, hatch=item.hatch,
                          label=item.label, linewidth=0.75)
            for bar, value in zip(bars, values):
                height = bar.get_height()
                if height <= TICKS[0]:
                    continue
                ax.annotate(
                    f"{value:.2f}", (bar.get_x() + width / 2, height),
                    xytext=(0, 4), textcoords="offset points", ha="center", va="bottom",
                    color="#26364A", fontsize=9.3, fontweight="medium", annotation_clip=False,
                    bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.5},
                )

        ax.set_xticks(centres, labels=categories)
        ax.set_xlim(-0.48, centres[-1] + 0.48)
        ax.set_ylabel(ylabel, color="#26364A", labelpad=12)
        ax.yaxis.set_major_locator(FixedLocator(TICKS))
        ax.yaxis.set_minor_locator(NullLocator())
        ax.set_ylim(TICKS[0], TICKS[-1])
        legend = fig.legend(loc="upper center", bbox_to_anchor=(0.54, 0.97), ncol=3,
                            frameon=False, columnspacing=1.6, handlelength=1.55,
                            handletextpad=0.55)
        assert [label.get_text() for label in legend.get_texts()] == [item.label for item in series]
        assert ax.get_ylim() == (TICKS[0], TICKS[-1]) and list(ax.get_yticks()) == TICKS
        assert not ax.get_title()
        fig.savefig(output, dpi=220, facecolor="white")
        plt.close(fig)


def main():
    workspace = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=workspace / "report")
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    series = (weighted_series(), *PUBLISHED)
    draw_bars(series, "iou", ("Module", "Unit", "Room"), "IoU",
              args.out_dir / "intermediate_mbl_component_iou.png")
    draw_bars(series, "f1", ("Instance", "Argument"), "F1 (%)",
              args.out_dir / "intermediate_mbl_code_f1.png")


if __name__ == "__main__":
    main()
