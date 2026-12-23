# -*- coding: utf-8 -*-
"""
BOSS 采集诊断脚本
单独运行，测试采集是否正常工作。
用法: python test_boss.py
"""
import sys
import time
from pathlib import Path
from urllib.parse import quote

# 添加项目路径
sys.path.insert(0, str(Path(__file__).resolve().parent))


def main():
    print("=" * 60)
    print("BOSS 直聘采集诊断")
    print("=" * 60)

    # 第1步：检查 DrissionPage
    print("\n[1/4] 检查 DrissionPage 是否安装...")
    try:
        from DrissionPage import ChromiumPage, ChromiumOptions
        print("  ✅ DrissionPage 已安装")
    except ImportError:
        print("  ❌ 未安装 DrissionPage")
        print("  请执行: pip install DrissionPage")
        return

    # 第2步：启动浏览器
    print("\n[2/4] 启动浏览器...")
    co = ChromiumOptions()
    co.set_argument("--start-maximized")

    try:
        page = ChromiumPage(co)
        print("  ✅ 浏览器启动成功")
    except Exception as e:
        print(f"  ❌ 浏览器启动失败: {e}")
        print("  请检查是否有 Edge 或 Chrome 浏览器")
        return

    # 第3步：打开 BOSS 页面
    keyword = "大模型"
    city_code = "101010100"  # 北京
    url = f"https://www.zhipin.com/web/geek/jobs?query={quote(keyword)}&city={city_code}"

    print(f"\n[3/4] 打开 BOSS 页面...")
    print(f"  URL: {url}")

    try:
        page.listen.start("joblist")
        print("  ✅ 开始监听 joblist 接口")
    except Exception as e:
        print(f"  ⚠️ 监听启动异常: {e}")

    try:
        page.get(url)
        print("  ✅ 页面已加载，等待接口响应...")
    except Exception as e:
        print(f"  ❌ 页面加载失败: {e}")
        page.quit()
        return

    # 第4步：等待接口数据
    print("\n[4/4] 等待 joblist 接口返回数据（最多30秒）...")
    try:
        resp = page.listen.wait(timeout=30)
        json_data = resp.response.body
        job_list = json_data.get("zpData", {}).get("jobList", [])

        if job_list:
            print(f"  ✅ 成功获取 {len(job_list)} 条岗位数据!")
            print(f"\n  前3条数据预览:")
            for i, job in enumerate(job_list[:3]):
                title = job.get("jobName", "?")
                company = job.get("brandName", "?")
                salary = job.get("salaryDesc", "?")
                print(f"    {i+1}. {title} | {company} | {salary}")
        else:
            print("  ❌ 接口返回了但 jobList 为空")
            print(f"  返回数据: {str(json_data)[:500]}")

    except Exception as e:
        print(f"  ❌ 等待接口超时或异常: {e}")
        print("  可能原因:")
        print("    - BOSS 直聘要求验证码（请查看浏览器是否有弹窗）")
        print("    - 网络连接问题")
        print("    - 接口地址已变更")

    # 清理
    print("\n关闭浏览器...")
    try:
        page.quit()
    except Exception:
        pass

    print("\n诊断完成。")


if __name__ == "__main__":
    main()
