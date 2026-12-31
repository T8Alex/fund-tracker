from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from shared.push_digest import (
    build_daily_push,
    build_review_push,
    digest_path_for,
    dispatch_push,
    push_mode,
    save_digest,
)


SAMPLE_ROWS = [
    {
        "code": "000001",
        "name": "测试红利",
        "score": 88.0,
        "ret_window": 2.5,
        "recommendation_group": "继续持有",
        "review_action": "持有",
        "review_reason": "评分高、证据中等",
    },
    {
        "code": "000002",
        "name": "测试成长",
        "score": 62.0,
        "ret_window": -3.1,
        "recommendation_group": "可以调整",
        "review_action": "减仓/复核",
        "review_reason": "证据偏弱",
    },
]

SAMPLE_MARKET = [
    {"name": "沪深300", "pct": 0.18, "pct_window": 0.10},
    {"name": "创业板指", "pct": 0.85, "pct_window": -0.36},
    {"name": "红利指数", "pct": 0.45, "pct_window": 0.19},
]

SAMPLE_SCORECARD = {
    "total": 120,
    "horizons": {
        2: {"directional": 77, "evaluated": 77, "hit": 40, "hit_rate": 51.9,
            "avg_return": 0.31, "pending": 23},
        5: {"directional": 63, "evaluated": 63, "hit": 33, "hit_rate": 52.4,
            "avg_return": 0.22, "pending": 42},
        20: {"directional": 0, "evaluated": 0, "pending": 140},
    },
}

NEUTRAL_HEAVY_SCORECARD = {
    "total": 600,
    "horizons": {
        2: {"directional": 0, "evaluated": 100, "hit": 0, "hit_rate": None,
            "neutral_evaluated": 100, "pending": 100},
        5: {"directional": 0, "evaluated": 100, "hit": 0, "hit_rate": None,
            "neutral_evaluated": 100, "pending": 100},
        20: {"directional": 0, "evaluated": 0, "pending": 140},
    },
}


class PushModeTest(unittest.TestCase):
    def test_default_and_known_modes(self) -> None:
        self.assertEqual(push_mode({}), "digest")
        self.assertEqual(push_mode({"notify": {"full_report": "all"}}), "all")
        self.assertEqual(push_mode({"notify": {"full_report": "review"}}), "review")
        self.assertEqual(push_mode({"notify": {"full_report": "none"}}), "none")

    def test_unknown_mode_falls_back_to_digest(self) -> None:
        self.assertEqual(push_mode({"notify": {"full_report": "weird"}}), "digest")


class DailyDigestTest(unittest.TestCase):
    def test_contains_key_blocks(self) -> None:
        text = build_daily_push(
            "2026-11-18", SAMPLE_MARKET, SAMPLE_ROWS,
            [{"level": "high", "message": "经理变更"}],
            report_path="reports/2026-11-18.md",
        )
        self.assertIn("每日速览", text)
        self.assertIn("沪深300", text)
        self.assertIn("创业板", text)
        self.assertIn("四组", text)
        self.assertIn("高优先级 1 条", text)
        self.assertIn("重点动作", text)
        self.assertIn("完整报告", text)

    def test_stale_banner(self) -> None:
        text = build_daily_push("2026-11-18", SAMPLE_MARKET, SAMPLE_ROWS, [], stale=True)
        self.assertIn("数据不完整", text)

    def test_no_tables(self) -> None:
        text = build_daily_push("2026-11-18", SAMPLE_MARKET, SAMPLE_ROWS, [])
        self.assertNotIn("|---", text)


class ReviewDigestTest(unittest.TestCase):
    def test_three_sections(self) -> None:
        text = build_review_push(
            "2 日", "2026-11-18", "2026-11-13 → 2026-11-18",
            SAMPLE_ROWS, SAMPLE_MARKET, [],
            weighted=0.5, basis="目标权重", csi_window=0.10,
            learning_summary=SAMPLE_SCORECARD,
            report_path="reports/review-2026-11-18.md",
        )
        self.assertIn("复盘", text)
        self.assertIn("一、阶段经验", text)
        self.assertIn("二、学习方向", text)
        self.assertIn("三、推荐方向", text)
        self.assertIn("相对 +0.40 个百分点", text)
        self.assertIn("命中", text)
        self.assertIn("不构成投资建议", text)
        # Should NOT dump market/evidence tables like the full report.
        self.assertNotIn("关键指标", text)
        self.assertNotIn("证据面板", text)
        self.assertNotIn("|---", text)

    def test_low_hit_rate_emphasises_patience(self) -> None:
        text = build_review_push(
            "2 日", "2026-11-18", "range",
            SAMPLE_ROWS, SAMPLE_MARKET, [], learning_summary=SAMPLE_SCORECARD,
        )
        self.assertIn("观察", text)

    def test_neutral_heavy_scorecard_explains_gap(self) -> None:
        """观察类占已评估多数时，digest 要解释方向样本缺口来自观察为主。"""
        text = build_review_push(
            "2 日", "2026-11-18", "range",
            SAMPLE_ROWS, SAMPLE_MARKET, [],
            learning_summary=NEUTRAL_HEAVY_SCORECARD,
        )
        self.assertIn("观察类占 100%", text)
        self.assertIn("方向性样本仅 0 条", text)
        self.assertIn("不足 20 条门槛时只观察", text)

    def test_empty_summary_is_graceful(self) -> None:
        text = build_review_push(
            "本周", "2026-11-18", "range", [], [], [], learning_summary=None
        )
        self.assertIn("学习样本仍在积累", text)
        self.assertIn("维持现有分组判断", text)


class DispatchPushTest(unittest.TestCase):
    def test_digest_mode_uses_sidecar(self) -> None:
        with TemporaryDirectory() as tmp:
            report = Path(tmp) / "2026-11-18.md"
            report.write_text("FULL REPORT", encoding="utf-8")
            save_digest(report, "CONCISE DIGEST")
            self.assertEqual(digest_path_for(report).name, "2026-11-18.digest.md")

            calls = []
            def notify_fn(config, title, message):
                calls.append(("short", title, message)); return True
            def report_fn(config, title, message, text):
                calls.append(("full", title, text)); return True

            config = {"notify": {"full_report": "digest"}}
            dispatch_push(config, notify_fn, report_fn,
                          title="基金跟踪日报", summary="SUMMARY", report_path=report)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][0], "full")
            self.assertEqual(calls[0][2], "CONCISE DIGEST")

    def test_digest_mode_falls_back_to_short(self) -> None:
        with TemporaryDirectory() as tmp:
            report = Path(tmp) / "2026-11-18.md"
            report.write_text("FULL", encoding="utf-8")
            calls = []
            def notify_fn(config, title, message):
                calls.append(("short", message)); return True
            def report_fn(config, title, message, text):
                calls.append(("full", text)); return True
            config = {"notify": {"full_report": "digest"}}
            dispatch_push(config, notify_fn, report_fn,
                          title="T", summary="S", report_path=report)
            self.assertEqual(calls, [("short", "S")])

    def test_all_mode_pushes_full(self) -> None:
        with TemporaryDirectory() as tmp:
            report = Path(tmp) / "2026-11-18.md"
            report.write_text("FULL", encoding="utf-8")
            calls = []
            def notify_fn(config, title, message):
                calls.append(("short", message)); return True
            def report_fn(config, title, message, text):
                calls.append(("full", text)); return True
            config = {"notify": {"full_report": "all"}}
            dispatch_push(config, notify_fn, report_fn,
                          title="T", summary="S", report_path=report)
            self.assertEqual(calls, [("full", "FULL")])


if __name__ == "__main__":
    unittest.main()
