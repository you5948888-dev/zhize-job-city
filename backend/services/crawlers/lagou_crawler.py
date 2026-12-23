# -*- coding: utf-8 -*-
"""
拉勾网爬虫
拉勾是互联网招聘平台，主要面向技术岗位
"""
import time
import random
from typing import List, Optional
from datetime import datetime

from core.logger import get_logger
from services.skill_extractor import normalize_skills
from services.crawlers.anti_crawl import random_delay
from services.crawlers.human_behavior import human_sleep

logger = get_logger("crawler.lagou")


def crawl_lagou(
    keywords: List[str],
    cities: List[str],
    target_count: int = 100,
    cancel_event=None,
    task_id: Optional[int] = None,
    headless: bool = False,
) -> List[dict]:
    """
    拉勾网采集入口
    
    Args:
        keywords: 关键词列表
        cities: 城市列表
        target_count: 目标采集数量
        cancel_event: 取消事件
        task_id: 任务ID
        headless: 是否无头模式
    
    Returns:
        采集到的岗位数据列表
    """
    logger.info(f"[拉勾] 开始采集: keywords={keywords}, cities={cities}, target={target_count}")
    
    results = []
    
    try:
        from DrissionPage import ChromiumPage, ChromiumOptions
        
        # 配置浏览器
        co = ChromiumOptions()
        if headless:
            co.headless()
        co.set_argument('--disable-blink-features=AutomationControlled')
        co.set_argument('--disable-infobars')
        
        page = ChromiumPage(co)
        
        for keyword in keywords:
            if cancel_event and cancel_event.is_set():
                logger.info("[拉勾] 任务被取消")
                break
            
            for city in cities:
                if cancel_event and cancel_event.is_set():
                    break
                
                try:
                    # 构建搜索 URL
                    city_code = _get_city_code(city)
                    url = f"https://www.lagou.com/wn/zhaopin?city={city}&kd={keyword}"
                    
                    logger.info(f"[拉勾] 访问: {url}")
                    page.get(url)
                    time.sleep(random.uniform(2, 4))
                    
                    # 解析岗位列表
                    page_results = _parse_job_list(page, city, keyword)
                    results.extend(page_results)
                    
                    logger.info(f"[拉勾] {city} - {keyword}: 获取 {len(page_results)} 条")
                    
                    # 翻页采集
                    page_num = 1
                    while len(results) < target_count and page_num < 5:
                        if cancel_event and cancel_event.is_set():
                            break
                        
                        # 点击下一页
                        try:
                            next_btn = page.ele('css:.pager_next')
                            if next_btn and next_btn.attr('class') and 'disabled' not in next_btn.attr('class'):
                                next_btn.click()
                                time.sleep(random.uniform(2, 4))
                                page_results = _parse_job_list(page, city, keyword)
                                results.extend(page_results)
                                page_num += 1
                                logger.info(f"[拉勾] 第 {page_num} 页: 获取 {len(page_results)} 条")
                            else:
                                break
                        except Exception as e:
                            logger.warning(f"[拉勾] 翻页失败: {e}")
                            break
                        
                        # 随机延迟
                        random_delay(2, 5)
                    
                    if len(results) >= target_count:
                        break
                    
                    human_sleep(1, 3)
                    
                except Exception as e:
                    logger.error(f"[拉勾] 采集 {city} - {keyword} 失败: {e}")
                    continue
        
        page.quit()
        
    except Exception as e:
        logger.error(f"[拉勾] 采集失败: {e}")
    
    # 截断到目标数量
    results = results[:target_count]
    logger.info(f"[拉勾] 采集完成: 共 {len(results)} 条")
    
    return results


def _parse_job_list(page, city: str, keyword: str) -> List[dict]:
    """解析拉勾网岗位列表"""
    jobs = []
    
    try:
        # 查找岗位卡片
        job_cards = page.eles('css:.con_list_item')
        
        for card in job_cards:
            try:
                # 岗位名称
                title_elem = card.ele('css:.position_link')
                job_title = title_elem.text.strip() if title_elem else ""
                
                # 公司名称
                company_elem = card.ele('css:.company_name')
                company = company_elem.text.strip() if company_elem else ""
                
                # 薪资
                salary_elem = card.ele('css:.money')
                salary = salary_elem.text.strip() if salary_elem else "面议"
                
                # 工作地点
                location_elem = card.ele('css:.position')
                location = location_elem.text.strip() if location_elem else city
                if '/' in location:
                    location = location.split('/')[0].strip()
                
                # 经验要求
                experience_elem = card.ele('css:.experience')
                experience = experience_elem.text.strip() if experience_elem else ""
                
                # 学历要求
                education_elem = card.ele('css:.education')
                education = education_elem.text.strip() if education_elem else ""
                
                # 技能标签：原先用「、」拼接，下游按分号解析会把整串当成一个技能
                skill_elems = card.eles('css:.li_b_l span')
                skills = normalize_skills([s.text.strip() for s in skill_elems if s.text.strip()])
                
                # 公司规模
                size_elem = card.ele('css:.industry')
                company_size = size_elem.text.strip() if size_elem else ""
                
                # 岗位链接
                link_elem = card.ele('css:.position_link a')
                job_url = link_elem.attr('href') if link_elem else ""
                if job_url and not job_url.startswith('http'):
                    job_url = f"https://www.lagou.com{job_url}"
                
                if job_title:
                    jobs.append({
                        "platform": "拉勾",
                        "job_title": job_title,
                        "company": company,
                        "city": location,
                        "salary": salary,
                        "experience": experience,
                        "education": education,
                        "skills": skills,
                        "company_size": company_size,
                        "job_url": job_url,
                        "job_type": "社招",  # 拉勾主要是社招
                        "publish_date": datetime.now().strftime("%Y-%m-%d"),
                    })
                    
            except Exception as e:
                logger.warning(f"[拉勾] 解析岗位卡片失败: {e}")
                continue
                
    except Exception as e:
        logger.error(f"[拉勾] 查找岗位列表失败: {e}")
    
    return jobs


def _get_city_code(city: str) -> str:
    """获取拉勾城市代码"""
    city_codes = {
        "北京": "北京", "上海": "上海", "广州": "广州", "深圳": "深圳",
        "杭州": "杭州", "成都": "成都", "南京": "南京", "武汉": "武汉",
        "西安": "西安", "厦门": "厦门", "长沙": "长沙", "苏州": "苏州",
        "天津": "天津", "重庆": "重庆", "郑州": "郑州", "青岛": "青岛",
        "合肥": "合肥", "济南": "济南", "福州": "福州", "昆明": "昆明",
    }
    return city_codes.get(city, city)
