# -*- coding: utf-8 -*-
"""
应届生求职网爬虫
应届生求职网是专注于应届毕业生的招聘平台
"""
import time
import random
from typing import List, Optional
from datetime import datetime
from bs4 import BeautifulSoup

from core.logger import get_logger
from services.skill_extractor import normalize_skills
from services.crawlers.anti_crawl import random_delay
from services.crawlers.human_behavior import human_sleep

logger = get_logger("crawler.yingjiesheng")


def crawl_yingjiesheng(
    keywords: List[str],
    cities: List[str],
    target_count: int = 100,
    cancel_event=None,
    task_id: Optional[int] = None,
    headless: bool = False,
) -> List[dict]:
    """
    应届生求职网采集入口
    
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
    logger.info(f"[应届生] 开始采集: keywords={keywords}, cities={cities}, target={target_count}")
    
    results = []
    
    try:
        import httpx
        
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
        }
        
        for keyword in keywords:
            if cancel_event and cancel_event.is_set():
                logger.info("[应届生] 任务被取消")
                break
            
            for city in cities:
                if cancel_event and cancel_event.is_set():
                    break
                
                try:
                    # 构建搜索 URL
                    city_code = _get_city_code(city)
                    url = f"https://www.yingjiesheng.com/search/?keyword={keyword}&city={city_code}"
                    
                    logger.info(f"[应届生] 访问: {url}")
                    
                    with httpx.Client(headers=headers, timeout=30, follow_redirects=True) as client:
                        response = client.get(url)
                        
                        if response.status_code == 200:
                            page_results = _parse_job_list(response.text, city, keyword)
                            results.extend(page_results)
                            logger.info(f"[应届生] {city} - {keyword}: 获取 {len(page_results)} 条")
                        else:
                            logger.warning(f"[应届生] 请求失败: HTTP {response.status_code}")
                    
                    if len(results) >= target_count:
                        break
                    
                    # 随机延迟
                    random_delay(3, 6)
                    human_sleep(2, 4)
                    
                except Exception as e:
                    logger.error(f"[应届生] 采集 {city} - {keyword} 失败: {e}")
                    continue
        
    except Exception as e:
        logger.error(f"[应届生] 采集失败: {e}")
    
    # 截断到目标数量
    results = results[:target_count]
    logger.info(f"[应届生] 采集完成: 共 {len(results)} 条")
    
    return results


def _parse_job_list(html: str, city: str, keyword: str) -> List[dict]:
    """解析应届生求职网岗位列表"""
    jobs = []
    
    try:
        soup = BeautifulSoup(html, 'html.parser')
        
        # 查找岗位列表
        job_items = soup.select('.job_item, .job-item, .position-item')
        
        for item in job_items:
            try:
                # 岗位名称
                title_elem = item.select_one('.job_title, .job-name, h3 a')
                job_title = title_elem.get_text(strip=True) if title_elem else ""
                
                # 公司名称
                company_elem = item.select_one('.company_name, .company-name, .company')
                company = company_elem.get_text(strip=True) if company_elem else ""
                
                # 薪资
                salary_elem = item.select_one('.salary, .money, .job_salary')
                salary = salary_elem.get_text(strip=True) if salary_elem else "面议"
                
                # 工作地点
                location_elem = item.select_one('.location, .city, .job_location')
                location = location_elem.get_text(strip=True) if location_elem else city
                
                # 经验要求
                experience_elem = item.select_one('.experience, .job_experience')
                experience = experience_elem.get_text(strip=True) if experience_elem else ""
                
                # 学历要求
                education_elem = item.select_one('.education, .job_education')
                education = education_elem.get_text(strip=True) if education_elem else ""
                
                # 技能标签：原先用「、」拼接，下游按分号解析会把整串当成一个技能
                skill_elems = item.select('.tag, .skill, .job_tag')
                skills = normalize_skills([s.get_text(strip=True) for s in skill_elems if s.get_text(strip=True)])
                
                # 岗位链接
                link_elem = item.select_one('a[href*="job"], a[href*="position"]')
                job_url = link_elem['href'] if link_elem and link_elem.get('href') else ""
                if job_url and not job_url.startswith('http'):
                    job_url = f"https://www.yingjiesheng.com{job_url}"
                
                # 发布日期
                date_elem = item.select_one('.date, .publish_time, .time')
                publish_date = date_elem.get_text(strip=True) if date_elem else ""
                
                if job_title:
                    # 应届生网站默认为校招类型
                    jobs.append({
                        "platform": "应届生求职网",
                        "job_title": job_title,
                        "company": company,
                        "city": city,
                        "salary": salary,
                        "experience": experience,
                        "education": education,
                        "skills": skills,
                        "company_size": "",
                        "job_url": job_url,
                        "job_type": "校招",  # 应届生网站主要是校招
                        "publish_date": publish_date or datetime.now().strftime("%Y-%m-%d"),
                    })
                    
            except Exception as e:
                logger.warning(f"[应届生] 解析岗位项失败: {e}")
                continue
                
    except Exception as e:
        logger.error(f"[应届生] 解析HTML失败: {e}")
    
    return jobs


def _get_city_code(city: str) -> str:
    """获取应届生求职网城市代码"""
    city_codes = {
        "北京": "beijing", "上海": "shanghai", "广州": "guangzhou", "深圳": "shenzhen",
        "杭州": "hangzhou", "成都": "chengdu", "南京": "nanjing", "武汉": "wuhan",
        "西安": "xian", "厦门": "xiamen", "长沙": "changsha", "苏州": "suzhou",
        "天津": "tianjin", "重庆": "chongqing", "郑州": "zhengzhou", "青岛": "qingdao",
        "合肥": "hefei", "济南": "jinan", "福州": "fuzhou", "昆明": "kunming",
    }
    return city_codes.get(city, city)
