"""Concise push digests for Feishu / mobile notifications.

The full Markdown reports keep being written to disk as archives.  This module
only builds the SHORT text that gets pushed, so a daily notification fits on one
phone screen and a period review reads as a retrospective instead of repeating
the daily market/evidence tables.

Two outputs:
* :func:`build_daily_push` - one compact snapshot card for the daily report.
* :func:`build_review_push` - a period review told as three stories:
  "阶段经验 / 学习方向 / 推荐方向".

Everything is derived from already-computed values (rows / learning summary).
Nothing is invented here: when data is missing the section says so plainly.
"""
from __future__ import annotations

from pathlib import Path

from shared.format_utils import fmt_num, fmt_pct

_GROUP_ORDER = ["继续持有", "可以跟进持有", "可以调整", "可以出货", "暂不动作"]
_GROUP_SHORT = {
    "继续持有": "继续持有",
    "可以跟进持有": "跟进持有",
    "可以调整": "调整",
    "可以出货": "出货",
    "暂不动作": "观察",
}


def push_mode(config: dict) -> str:
    """Push style: 'digest' (new default) | 'all' | 'review' | 'none'.

    'digest'  -> concise digest card (daily snapshot / three-section review)
    'all'     -> full report every time (legacy behaviour)
    'review'  -> full report for period reviews, short text for dailies
    'none'    -> short one-line summary only
    """
    mode = str(config.get("notify", {}).get("full_report", "digest")).lower()
    return mode if mode in {"digest", "all", "review", "none"} else "digest"


def digest_path_for(report_path) -> Path:
    """Sidecar path storing the concise push text next to a full report."""
    path = Path(report_path)
    return path.with_name(path.stem + ".digest.md")


def save_digest(report_path, text: str) -> Path:
    """Persist the concise digest next to the full report (archive-friendly)."""
    dpath = digest_path_for(report_path)
    dpath.parent.mkdir(parents=True, exist_ok=True)
    dpath.write_text(text, encoding="utf-8")
    return dpath


def dispatch_push(
    config: dict,
    notify_fn,
    notify_report_fn,
    *,
    title: str,
    summary: str,
    report_path,
    is_period: bool = False,
) -> bool:
    """Choose what to push based on notify.full_report mode.

    ``notify_fn`` / ``notify_report_fn`` are injected to keep this shared module
    free of dependency on either tracker's notify package (no circular import).

    Modes:
      digest -> concise digest card (falls back to short summary if no sidecar)
      all    -> full report (legacy)
      review -> full report for period reviews, short summary otherwise
      none   -> short summary only
    """
    mode = push_mode(config)
    dpath = digest_path_for(report_path)
    if mode == "digest" and dpath.exists():
        return notify_report_fn(
            config, title, summary, dpath.read_text(encoding="utf-8")
        )
    if mode == "all" or (mode == "review" and is_period):
        path = Path(report_path)
        if path.exists():
            return notify_report_fn(config, title, summary, path.read_text(encoding="utf-8"))
    return notify_fn(config, title, summary)


def _nonempty(lines) -> list[str]:
    return [str(line).strip() for line in lines if line is not None and str(line).strip()]


def _group_counts(rows) -> dict:
    counts: dict[str, int] = {}
    for row in rows or []:
        group = row.get("recommendation_group") or "暂不动作"
        counts[group] = counts.get(group, 0) + 1
    return counts


def market_brief(market, keys=("沪深300", "创业板指", "红利指数")) -> str:
    """One-line index snapshot from a market list (name + pct)."""
    wanted = {name: None for name in keys}
    for item in market or []:
        name = item.get("name")
        if name in wanted:
            wanted[name] = item.get("pct")
    short = {"沪深300": "沪深300", "创业板指": "创业板", "红利指数": "红利"}
    parts = []
    for name, pct in wanted.items():
        label = short.get(name, name)
        parts.append(f"{label} {fmt_pct(pct)}" if pct is not None else f"{label} —")
    return " · ".join(parts)


def _alert_line(alerts) -> str:
    high = [a for a in (alerts or []) if a.get("level") == "high"]
    warn = [a for a in (alerts or []) if a.get("level") == "warn"]
    if not high and not warn:
        return "无高优先级预警"
    parts = []
    if high:
        parts.append(f"高优先级 {len(high)} 条")
    if warn:
        parts.append(f"关注 {len(warn)} 条")
    lines = "；".join(parts)
    first = (high or warn)[0].get("message", "")
    return f"{lines}" + (f"：{first}" if first else "")


def _top_actions(rows, limit: int = 3) -> list[str]:
    """Pick the most actionable rows (adjust / exit / hold-buy first)."""
    priority = {
        "可以出货": 0,
        "可以调整": 1,
        "可以跟进持有": 2,
        "继续持有": 3,
        "暂不动作": 4,
    }
    candidates = [r for r in (rows or []) if r.get("review_action")]
    candidates.sort(
        key=lambda r: (
            priority.get(r.get("recommendation_group"), 9),
            -(r.get("score") or 0),
        )
    )
    out = []
    for row in candidates[:limit]:
        name = row.get("name") or row.get("code") or "—"
        action = row.get("review_action")
        reason = row.get("review_reason") or ""
        out.append(f"**{name}**：{action}" + (f"（{reason}）" if reason else ""))
    return out


def build_daily_push(
    update_date: str,
    market: list,
    rows: list,
    alerts: list,
    report_path: str = "",
    stale: bool = False,
) -> str:
    """One-screen daily snapshot.  ``rows`` are enriched recommendation rows."""
    counts = _group_counts(rows)
    group_line = "，".join(
        f"{_GROUP_SHORT[g]} {counts.get(g, 0)}" for g in _GROUP_ORDER
    )
    lines = [
        f"## 每日速览 · {update_date}",
        "",
    ]
    if stale:
        lines += ["> ⚠️ 数据不完整，本期结论仅供参考", ""]
    lines += [
        f"- **大盘**：{market_brief(market)}",
        f"- **四组**：{group_line}",
        f"- **预警**：{_alert_line(alerts)}",
    ]
    actions = _top_actions(rows)
    if actions:
        lines += ["", "**重点动作**"] + [f"- {item}" for item in actions]
    if report_path:
        lines += ["", f"完整报告：{report_path}"]
    return "\n".join(lines).strip() + "\n"


def _learning_direction_lines(learning_summary: dict | None) -> list[str]:
    """Turn the prediction scorecard into 1-3 'where to look next' bullets."""
    if not learning_summary:
        return ["学习样本仍在积累，本期先按规则记录、不调整判断口径。"]
    horizons = learning_summary.get("horizons") or {}
    out: list[str] = []
    for horizon in (2, 5, 20):
        bucket = horizons.get(horizon) or horizons.get(str(horizon))
        if not bucket:
            continue
        directional = int(bucket.get("directional") or 0)
        pending = int(bucket.get("pending") or 0)
        evaluated = int(bucket.get("evaluated") or 0)
        hit_rate = bucket.get("hit_rate")
        if directional >= 20 and hit_rate is not None:
            avg = bucket.get("avg_return")
            out.append(
                f"{horizon} 日方向命中 **{hit_rate:.0f}%**（已评估 {evaluated} 条）"
                + (f"，平均 {fmt_pct(avg)}" if avg is not None else "")
                + "。"
            )
        elif pending:
            neutral_evaluated = int(bucket.get("neutral_evaluated") or 0)
            if evaluated and neutral_evaluated >= evaluated * 0.5:
                out.append(
                    f"{horizon} 日窗口待评估 {pending} 条；已评估的 {evaluated} 条中"
                    f"观察类占 {neutral_evaluated / evaluated * 100.0:.0f}%"
                    f"（{neutral_evaluated} 条），方向性样本仅 {directional} 条，"
                    "不足 20 条门槛时只观察、不下结论。"
                )
            else:
                out.append(
                    f"{horizon} 日窗口待评估 {pending} 条，样本不足 20 条时只观察、不下结论。"
                )
    total = int(learning_summary.get("total") or 0)
    if total:
        out.append(f"累计已登记预测 {total} 条，按 2/5/20 日滚动回填、持续校准。")
    return out or ["学习样本仍在积累，本期先按规则记录、不调整判断口径。"]


def build_review_push(
    period_label: str,
    report_date: str,
    range_line: str,
    rows: list,
    market: list,
    alerts: list,
    *,
    weighted=None,
    basis: str = "",
    csi_window=None,
    learning_summary: dict | None = None,
    report_path: str = "",
    stale: bool = False,
) -> str:
    """Period review as three distinct sections (经验 / 方向 / 推荐)."""
    counts = _group_counts(rows)
    best, worst = None, None
    with_return = [r for r in (rows or []) if r.get("ret_window") is not None]
    if with_return:
        best = max(with_return, key=lambda r: r.get("ret_window"))
        worst = min(with_return, key=lambda r: r.get("ret_window"))

    lines = [f"## {period_label}复盘 · {report_date}", ""]
    if stale:
        lines += ["> ⚠️ 数据不完整，本期结论仅供参考", ""]

    # ---- 一、阶段经验 ----
    perf = ""
    if weighted is not None:
        perf = f"组合{period_label}加权 {fmt_pct(weighted)}（按{basis or '目标权重'}）"
        if csi_window is not None:
            perf += f"，沪深300 {fmt_pct(csi_window)}，相对 {weighted - csi_window:+.2f} 个百分点"
    lines += [
        f"> {range_line}",
        "",
        "**一、阶段经验**",
    ]
    experience: list[str] = []
    if perf:
        experience.append(perf + "。")
    if best and worst:
        experience.append(
            f"最强 **{best.get('name')}**（{fmt_pct(best.get('ret_window'))}）；"
            f"最弱 **{worst.get('name')}**（{fmt_pct(worst.get('ret_window'))}）。"
        )
    group_line = "，".join(f"{_GROUP_SHORT[g]} {counts.get(g, 0)}" for g in _GROUP_ORDER)
    experience.append(f"四组分布：{group_line}。")
    lines += [f"- {item}" for item in _nonempty(experience)[:4]]

    # ---- 二、学习方向 ----
    lines += ["", "**二、学习方向**"]
    lines += [f"- {item}" for item in _learning_direction_lines(learning_summary)[:4]]

    # ---- 三、推荐方向 ----
    lines += ["", "**三、推荐方向**"]
    rec: list[str] = []
    adjust = counts.get("可以调整", 0) + counts.get("可以出货", 0)
    follow = counts.get("可以跟进持有", 0) + counts.get("继续持有", 0)
    if follow:
        rec.append(f"延续：**{follow} 只**维持持有/跟进，作为组合底仓。")
    if adjust:
        rec.append(f"处置：**{adjust} 只**进入调整或出货，按执行清单分批处理。")
    # Tilt from the 2-day hit rate: if directional calls are near coin-flip,
    # emphasise patience rather than adding exposure.
    horizons = (learning_summary or {}).get("horizons") or {}
    b2 = horizons.get(2) or horizons.get("2") or {}
    hr = b2.get("hit_rate")
    if hr is not None and b2.get("directional", 0) >= 20:
        if hr < 55:
            rec.append("方向命中接近随机，下期以观察和小仓试探为主，暂不加快加仓节奏。")
        elif hr >= 65:
            rec.append("短周期命中较稳，可继续执行清单节奏，但仍按证据分设上限。")
    if not rec:
        rec.append("维持现有分组判断，等待下一期数据确认后再调权重。")
    lines += [f"- {item}" for item in _nonempty(rec)[:4]]

    lines += ["", "> 以上为机械规则的复盘归纳，不是预测，不构成投资建议。"]
    if report_path:
        lines += [f"完整复盘：{report_path}"]
    return "\n".join(lines).strip() + "\n"
