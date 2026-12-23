# -*- coding: utf-8 -*-
"""
多平台采集诊断脚本
测试每个平台的 API 是否能正常返回数据。
用法: python test_platforms.py [平台名]
  python test_platforms.py boss
  python test_platforms.py nowcoder
  python test_platforms.py shixiseng
  python test_platforms.py zhilian
  python test_platforms.py liepin
  python test_platforms.py all
"""
import sys
import json
import requests
import time
from urllib.parse import quote


def test_nowcoder():
    """测试牛客 API"""
    print("\n" + "=" * 60)
    print("[牛客] 测试 API...")
    print("=" * 60)

    headers = {
        "Accept": "application/json, text/plain, */*",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125.0.0.0 Safari/537.36",
        "Referer": "https://www.nowcoder.com/",
        "Origin": "https://www.nowcoder.com",
    }

    # 尝试多个可能的 API 端点
    endpoints = [
        {
            "name": "搜索API v1",
            "method": "POST",
            "url": "https://www.nowcoder.com/search/api/job",
            "data": {"keyword": "大模型", "city": "", "page": 1, "pageSize": 10, "type": "1"},
        },
        {
            "name": "搜索API v2",
            "method": "POST",
            "url": "https://www.nowcoder.com/nccommon/search/job",
            "data": {"keyword": "大模型", "page": 1, "pageSize": 10},
        },
        {
            "name": "搜索API v3",
            "method": "GET",
            "url": "https://www.nowcoder.com/search/api/job?keyword=大模型&page=1&pageSize=10",
            "data": None,
        },
        {
            "name": "职位列表API",
            "method": "GET",
            "url": "https://gw-c.nowcoder.com/api/sparta/job/search?keyword=大模型&page=1&pageSize=10",
            "data": None,
        },
    ]

    for ep in endpoints:
        print(f"\n  尝试: {ep['name']}")
        print(f"  {ep['method']} {ep['url']}")
        try:
            if ep["method"] == "POST":
                resp = requests.post(ep["url"], json=ep["data"], headers=headers, timeout=10)
            else:
                resp = requests.get(ep["url"], headers=headers, timeout=10)

            print(f"  状态码: {resp.status_code}")
            print(f"  响应前500字符: {resp.text[:500]}")

            if resp.status_code == 200:
                try:
                    data = resp.json()
                    print(f"  JSON keys: {list(data.keys()) if isinstance(data, dict) else 'not dict'}")
                except:
                    print("  不是 JSON 格式")
        except Exception as e:
            print(f"  请求失败: {e}")


def test_shixiseng():
    """测试实习僧 API"""
    print("\n" + "=" * 60)
    print("[实习僧] 测试 API...")
    print("=" * 60)

    headers = {
        "Accept": "application/json, text/plain, */*",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125.0.0.0 Safari/537.36",
        "Referer": "https://www.shixiseng.com/",
    }

    endpoints = [
        {
            "name": "搜索API v1",
            "method": "GET",
            "url": "https://www.shixiseng.com/api/position/search?keyword=大模型&page=1&type=intern",
        },
        {
            "name": "搜索API v2",
            "method": "POST",
            "url": "https://www.shixiseng.com/api/position/search",
            "data": {"keyword": "大模型", "page": 1, "type": "intern"},
        },
        {
            "name": "搜索API v3",
            "method": "GET",
            "url": "https://www.shixiseng.com/interns?keyword=大模型",
        },
        {
            "name": "移动端API",
            "method": "GET",
            "url": "https://app.shixiseng.com/app/v1/search?keyword=大模型&page=1",
        },
    ]

    for ep in endpoints:
        print(f"\n  尝试: {ep['name']}")
        print(f"  {ep['method']} {ep['url']}")
        try:
            if ep["method"] == "POST":
                resp = requests.post(ep["url"], json=ep.get("data"), headers=headers, timeout=10)
            else:
                resp = requests.get(ep["url"], headers=headers, timeout=10)

            print(f"  状态码: {resp.status_code}")
            print(f"  响应前500字符: {resp.text[:500]}")
        except Exception as e:
            print(f"  请求失败: {e}")


def test_zhilian():
    """测试智联 API"""
    print("\n" + "=" * 60)
    print("[智联] 测试 API...")
    print("=" * 60)

    headers = {
        "Accept": "application/json, text/plain, */*",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125.0.0.0 Safari/537.36",
        "Referer": "https://sou.zhaopin.com/",
    }

    endpoints = [
        {
            "name": "搜索API v1",
            "method": "GET",
            "url": "https://fe-api.zhaopin.com/c/i/sou?kw=大模型&cityId=530&pageSize=10&pageIndex=0",
        },
        {
            "name": "搜索API v2",
            "method": "POST",
            "url": "https://fe-api.zhaopin.com/c/i/sou",
            "data": {"kw": "大模型", "cityId": "530", "pageSize": 10, "pageIndex": 0},
        },
        {
            "name": "搜索API v3",
            "method": "GET",
            "url": "https://sou.zhaopin.com/?jl=530&kw=大模型&p=1",
        },
        {
            "name": "旧版API",
            "method": "GET",
            "url": "https://api.zhaopin.com/v1/job/search?keyword=大模型&city=北京&page=1",
        },
    ]

    for ep in endpoints:
        print(f"\n  尝试: {ep['name']}")
        print(f"  {ep['method']} {ep['url']}")
        try:
            if ep["method"] == "POST":
                resp = requests.post(ep["url"], json=ep.get("data"), headers=headers, timeout=10)
            else:
                resp = requests.get(ep["url"], headers=headers, timeout=10)

            print(f"  状态码: {resp.status_code}")
            print(f"  响应前500字符: {resp.text[:500]}")
        except Exception as e:
            print(f"  请求失败: {e}")


def test_liepin():
    """测试猎聘 API"""
    print("\n" + "=" * 60)
    print("[猎聘] 测试 API...")
    print("=" * 60)

    # 检查 Cookie 文件
    from pathlib import Path
    cookie_file = Path(__file__).resolve().parent / "data" / "liepin_cookies.json"
    print(f"  Cookie 文件: {cookie_file}")
    print(f"  Cookie 存在: {cookie_file.exists()}")

    if cookie_file.exists():
        with open(cookie_file, "r") as f:
            cookies = json.load(f)
        print(f"  Cookie 数量: {len(cookies)}")
        print(f"  关键 Cookie: {list(cookies.keys())[:10]}")
    else:
        print("  ⚠️ 无 Cookie 文件，猎聘需要登录")
        print("  请先运行一次猎聘采集任务，完成手动登录")

    # 测试 Playwright 是否可用
    print("\n  检查 Playwright...")
    try:
        from playwright.sync_api import sync_playwright
        print("  ✅ Playwright 已安装")
    except ImportError:
        print("  ❌ 未安装 Playwright")
        print("  请执行: pip install playwright && playwright install chromium")


def main():
    if len(sys.argv) < 2:
        print("用法: python test_platforms.py [boss|nowcoder|shixiseng|zhilian|liepin|all]")
        return

    platform = sys.argv[1].lower()

    if platform == "all":
        test_nowcoder()
        test_shixiseng()
        test_zhilian()
        test_liepin()
    elif platform == "nowcoder":
        test_nowcoder()
    elif platform == "shixiseng":
        test_shixiseng()
    elif platform == "zhilian":
        test_zhilian()
    elif platform == "liepin":
        test_liepin()
    elif platform == "boss":
        print("BOSS 直聘诊断请运行: python test_boss.py")
    else:
        print(f"未知平台: {platform}")


if __name__ == "__main__":
    main()
