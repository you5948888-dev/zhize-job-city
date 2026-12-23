# -*- coding: utf-8 -*-
"""反解接口（测算面板）的守卫测试。

它和报告里的可支配收入是同一条式子的两个方向：

    可支配 = 税前 − 租金 − 消费          （calc.disposable）
    税前   = 租金 + 消费 + 储蓄目标       （requirement.required_gross）

两边一旦口径不一致，「报告说可支配 2000」和「测算说要 8000」就会对不上，
而用户只会觉得系统自相矛盾。所以这里的核心断言是**反解结果代回可支配**。
"""
import pytest

from api.routes import advisor
from services.advisor.calc import disposable
from services.advisor.requirement import required_gross


class _User:
    def __init__(self, uid: int = 990101):
        self.id = uid


def test_required_salary_is_disposable_inverse():
    """反解值代回可支配收入，必须正好等于储蓄目标（口径互逆的唯一证明）。"""
    out = required_gross(rent=3500, living=2500, target_saving=2000)

    assert out["required_monthly_gross"] == 8000
    assert out["required_annual_gross"] == 96000

    left, why = disposable(out["required_monthly_gross"], 3500, 2500)
    assert why == "ok"
    assert left == 2000, "反解值与可支配公式的口径不一致"
    assert out["identity"]["ok"] is True


def test_pay_months_only_changes_monthly_fixed():
    """13 薪只压低月固定工资，年总额不变 —— 用户问的正是「月薪能低到多少」。"""
    twelve = required_gross(rent=3500, living=2500, target_saving=2000, pay_months=12)
    thirteen = required_gross(rent=3500, living=2500, target_saving=2000, pay_months=13)

    assert thirteen["required_annual_gross"] == twelve["required_annual_gross"] == 96000
    assert thirteen["monthly_fixed_by_pay_months"] == 7380
    assert thirteen["monthly_fixed_by_pay_months"] < twelve["monthly_fixed_by_pay_months"]
    assert thirteen["warnings"] == []


def test_out_of_range_values_warn_but_still_compute():
    """量级越界只提示不拒答：北上 25000 的房租可能是真的。"""
    out = required_gross(rent=25000, living=2000, target_saving=0)

    assert out["required_monthly_gross"] == 27000, "越界不该改变计算结果"
    assert any("超出常见量级" in w for w in out["warnings"])


def test_abnormal_pay_months_falls_back_to_12():
    """25 薪、0 薪这类输入归一成 12 并明确说明，不静默改写。"""
    out = required_gross(rent=3000, living=2000, target_saving=1000, pay_months=25)

    assert out["pay_months"] == 12
    assert out["monthly_fixed_by_pay_months"] == 6000
    assert any("年发薪月数" in w for w in out["warnings"])


def test_zero_input_is_explained_not_divided():
    """三项全 0 时不能拿 0 当结论，要说明「无法反解」。"""
    out = required_gross(rent=0, living=0, target_saving=0)

    assert out["required_monthly_gross"] == 0
    assert out["saving_rate"] == 0
    assert any("无法反解" in w for w in out["warnings"])


def test_endpoint_without_city_returns_no_market_block():
    """不带城市/岗位时只做纯计算，不能凭空去查库。"""
    out = advisor.estimate(advisor.EstimateRequest(rent=3000, living=2500), _User())

    assert out["required_monthly_gross"] == 5500
    assert "market" not in out


def test_endpoint_attaches_market_reference(monkeypatch):
    """带 city + job 时把反解值放进真实薪资分布里对照。"""
    from services.advisor.tools import jobdb

    monkeypatch.setattr(
        jobdb, "stats_jobs",
        lambda job, city: {
            "n": 3, "total": 3, "points": [10000, 12000, 14000],
            "mins": [9000, 11000, 13000], "maxs": [11000, 13000, 15000],
            "platforms": {"BOSS直聘": 3}, "companies": 3,
            "sampled": False, "sufficient": False,
        },
    )

    out = advisor.estimate(
        advisor.EstimateRequest(rent=3000, living=2500, city="杭州", job="后端开发"), _User()
    )

    market = out["market"]
    assert market["available"] is True
    assert market["p50"] == 12000
    assert market["p25"] == 11000 and market["p75"] == 13000
    # 反解 5500 拿不到该岗位的中位薪资 → 差额为负，说明「有富余」
    assert market["gap"] == -6500
    assert market["gap_ratio"] == pytest.approx(-0.542, abs=0.001)


def test_market_block_degrades_when_db_empty(monkeypatch):
    """库里没有样本时明确说「没有对照」，不能拿 0 条算出一个分位。"""
    from services.advisor.tools import jobdb

    monkeypatch.setattr(
        jobdb, "stats_jobs",
        lambda job, city: {
            "n": 0, "total": 0, "points": [], "platforms": {},
            "companies": 0, "sampled": False, "sufficient": False,
        },
    )

    out = advisor.estimate(
        advisor.EstimateRequest(rent=3000, living=2500, city="郑州", job="数据分析"), _User()
    )

    assert out["market"]["available"] is False
    assert out["market"]["note"]
    # 反解部分不受影响：对照失败只是少一块增强信息
    assert out["required_monthly_gross"] == 5500
