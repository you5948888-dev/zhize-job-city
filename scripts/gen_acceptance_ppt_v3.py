# -*- coding: utf-8 -*-
"""
项目验收演示 PPT 生成器 v3 - 内容完善版
AI 岗位智能分析系统 v2.0 验收演示
新增：需求分析、功能模块、数据库设计、接口清单、安全规范、项目边界、平台定制化
"""
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
from datetime import datetime

# ===== 主题配色 =====
C_PRIMARY     = RGBColor(0x1A, 0x3C, 0x6E)
C_PRIMARY_LT  = RGBColor(0x2D, 0x6C, 0xB0)
C_PRIMARY_LT2 = RGBColor(0x4A, 0x90, 0xD9)
C_ACCENT      = RGBColor(0xE8, 0x6A, 0x33)
C_ACCENT2     = RGBColor(0x27, 0xAE, 0x60)
C_DARK        = RGBColor(0x1F, 0x2D, 0x3D)
C_BODY        = RGBColor(0x4A, 0x55, 0x68)
C_LIGHT       = RGBColor(0x8C, 0x98, 0xA8)
C_WHITE       = RGBColor(0xFF, 0xFF, 0xFF)
C_BG          = RGBColor(0xF0, 0xF3, 0xF8)
C_CARD        = RGBColor(0xFF, 0xFF, 0xFF)
C_BORDER      = RGBColor(0xE2, 0xE8, 0xF0)
C_TAG_BG      = RGBColor(0xEB, 0xF1, 0xFA)
C_DECO1       = RGBColor(0x34, 0x7E, 0xC8)
C_DECO2       = RGBColor(0xE8, 0x6A, 0x33)
C_DECO3       = RGBColor(0x27, 0xAE, 0x60)
C_DECO4       = RGBColor(0x8E, 0x44, 0xAD)
C_RED_BG      = RGBColor(0xFD, 0xED, 0xED)
C_RED_BD      = RGBColor(0xE8, 0xC8, 0xC8)
C_RED_TX      = RGBColor(0xC0, 0x39, 0x2B)
C_GREEN_BG    = RGBColor(0xE8, 0xF5, 0xE9)
C_GREEN_BD    = RGBColor(0xB8, 0xDA, 0xBE)
C_BLUE_BG     = RGBColor(0xE3, 0xF2, 0xFD)
C_BLUE_BD     = RGBColor(0xB3, 0xDB, 0xFC)
C_YELLOW_BG   = RGBColor(0xFF, 0xF8, 0xE1)
C_YELLOW_BD   = RGBColor(0xFF, 0xE0, 0x82)

SLIDE_W = Inches(13.333)
SLIDE_H = Inches(7.5)

# ===== 基础工具函数 =====
def add_page_bg(slide, color=C_BG):
    bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, SLIDE_W, SLIDE_H)
    bg.fill.solid(); bg.fill.fore_color.rgb = color; bg.line.fill.background()
    return bg

def add_circle(slide, cx, cy, r, color):
    c = slide.shapes.add_shape(MSO_SHAPE.OVAL, cx-r, cy-r, 2*r, 2*r)
    c.fill.solid(); c.fill.fore_color.rgb = color; c.line.fill.background()
    return c

def add_rect(slide, left, top, width, height, color, line_color=None):
    r = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, left, top, width, height)
    r.fill.solid(); r.fill.fore_color.rgb = color
    if line_color: r.line.color.rgb = line_color; r.line.width = Pt(1)
    else: r.line.fill.background()
    return r

def add_round_rect(slide, left, top, width, height, color, border_color=None):
    r = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height)
    r.fill.solid(); r.fill.fore_color.rgb = color
    if border_color: r.line.color.rgb = border_color; r.line.width = Pt(1)
    else: r.line.fill.background()
    return r

def add_tb(slide, left, top, width, height, text, fs=14, color=C_BODY, bold=False, align=PP_ALIGN.LEFT, fn="微软雅黑"):
    tb = slide.shapes.add_textbox(left, top, width, height)
    tf = tb.text_frame; tf.word_wrap = True
    p = tf.paragraphs[0]; p.alignment = align
    run = p.add_run(); run.text = text; run.font.size = Pt(fs)
    run.font.bold = bold; run.font.color.rgb = color; run.font.name = fn
    return tb

def add_header(slide, title, page_num=None):
    add_rect(slide, 0, 0, SLIDE_W, Inches(0.08), C_ACCENT)
    add_rect(slide, Inches(0.5), Inches(0.5), Inches(0.08), Inches(0.55), C_PRIMARY)
    add_tb(slide, Inches(0.75), Inches(0.42), Inches(10), Inches(0.7), title, fs=28, color=C_DARK, bold=True)
    add_rect(slide, Inches(0.5), Inches(1.15), Inches(12.3), Pt(1.5), C_BORDER)
    if page_num:
        add_tb(slide, Inches(11.8), Inches(7.0), Inches(1.2), Inches(0.4),
               f"{page_num:02d}", fs=11, color=C_LIGHT, align=PP_ALIGN.RIGHT)
    add_rect(slide, Inches(0.5), Inches(7.05), Inches(12.3), Pt(0.8), C_BORDER)

# ===== 封面 =====
def add_cover(prs):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s, C_PRIMARY)
    add_circle(s, Inches(12.2), Inches(0.8), Inches(2.5), C_PRIMARY_LT)
    add_circle(s, Inches(11.5), Inches(1.8), Inches(1.2), C_ACCENT)
    add_circle(s, Inches(0.8), Inches(6.5), Inches(1.8), RGBColor(0x22,0x4D,0x82))
    add_circle(s, Inches(1.8), Inches(6.0), Inches(0.6), C_ACCENT2)
    add_circle(s, Inches(0.3), Inches(5.5), Inches(0.3), C_ACCENT)
    add_rect(s, Inches(1.2), Inches(2.2), Pt(4), Inches(2.8), C_ACCENT)
    add_round_rect(s, Inches(1.6), Inches(2.0), Inches(2.2), Inches(0.4), C_ACCENT)
    add_tb(s, Inches(1.6), Inches(2.02), Inches(2.2), Inches(0.4),
           "AI POWERED", fs=13, color=C_WHITE, bold=True, align=PP_ALIGN.CENTER)
    add_tb(s, Inches(1.5), Inches(2.6), Inches(8), Inches(1.2),
           "AI 岗位智能分析系统", fs=48, color=C_WHITE, bold=True)
    add_tb(s, Inches(1.5), Inches(3.8), Inches(8), Inches(0.6),
           "v2.1.0  项目验收演示", fs=24, color=RGBColor(0xB0,0xC4,0xDE))
    add_rect(s, Inches(1.5), Inches(4.6), Inches(5), Pt(1), RGBColor(0x4A,0x6E,0xA0))
    tags = ["6平台爬虫","RAG检索","Agent对话","字体反爬","多轮上下文","HyDE重写"]
    for i,t in enumerate(tags):
        x = Inches(1.5 + i*1.5)
        add_round_rect(s, x, Inches(4.9), Inches(1.35), Inches(0.35), C_PRIMARY_LT)
        add_tb(s, x, Inches(4.92), Inches(1.35), Inches(0.35),
               t, fs=10, color=C_WHITE, align=PP_ALIGN.CENTER, bold=True)
    today = datetime.now().strftime("%Y.%m.%d")
    add_tb(s, Inches(1.5), Inches(5.8), Inches(4), Inches(0.4),
           f"演示日期：{today}", fs=14, color=RGBColor(0x8A,0xA8,0xCC))

# ===== 目录 =====
def add_toc(prs):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s); add_header(s, "演示目录", 2)
    secs = [
        ("01","项目概述与需求分析","项目背景·痛点解决·v2.0演进·目标用户"),
        ("02","功能模块与技术栈","10大模块·20+功能·技术选型"),
        ("03","系统架构设计","分层架构·请求管道·数据库·接口清单"),
        ("04","6平台智能爬虫","平台定制化·反检测四层·字体反爬"),
        ("05","RAG两阶段检索增强","字段加权·向量召回·HyDE·多轮上下文"),
        ("06","Agent Function Calling","ReAct迭代·工具注册·模式对比"),
        ("07","技术难点与工程规范","难点攻坚·异常体系·日志·安全"),
        ("08","验收演示与总结","演示路径·项目规模·技术亮点"),
    ]
    for i,(no,t,d) in enumerate(secs):
        col,row = i//4, i%4
        x = Inches(0.8 + col*6.2); y = Inches(1.45 + row*1.35)
        add_round_rect(s, x, y, Inches(5.6), Inches(1.15), C_CARD, C_BORDER)
        add_round_rect(s, x+Inches(0.2), y+Inches(0.18), Inches(0.75), Inches(0.75), C_PRIMARY)
        add_tb(s, x+Inches(0.2), y+Inches(0.2), Inches(0.75), Inches(0.7),
               no, fs=22, color=C_WHITE, bold=True, align=PP_ALIGN.CENTER)
        add_tb(s, x+Inches(1.15), y+Inches(0.15), Inches(4.2), Inches(0.45),
               t, fs=16, color=C_DARK, bold=True)
        add_tb(s, x+Inches(1.15), y+Inches(0.6), Inches(4.2), Inches(0.4),
               d, fs=11, color=C_LIGHT)
        add_circle(s, x+Inches(5.2), y+Inches(0.55), Inches(0.12), C_ACCENT)

# ===== 章节过渡页 =====
def add_section(prs, no, title, subtitle, pn):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s, C_PRIMARY)
    add_circle(s, Inches(11.5), Inches(6.5), Inches(3.0), RGBColor(0x22,0x4D,0x82))
    add_circle(s, Inches(10.0), Inches(5.8), Inches(1.5), C_PRIMARY_LT)
    add_circle(s, Inches(2.0), Inches(1.0), Inches(0.8), C_ACCENT)
    add_tb(s, Inches(1.0), Inches(1.8), Inches(4), Inches(2.0),
           "PART", fs=20, color=RGBColor(0x7A,0x9C,0xC8), bold=True, fn="Arial")
    add_tb(s, Inches(1.0), Inches(2.2), Inches(5), Inches(2.5),
           no, fs=100, color=C_WHITE, bold=True, fn="Arial")
    add_rect(s, Inches(5.2), Inches(3.5), Inches(1.0), Pt(3), C_ACCENT)
    add_tb(s, Inches(5.2), Inches(2.8), Inches(7), Inches(1.0),
           title, fs=36, color=C_WHITE, bold=True)
    add_tb(s, Inches(5.2), Inches(3.9), Inches(7), Inches(0.6),
           subtitle, fs=16, color=RGBColor(0xB0,0xC4,0xDE))

# ===== 01 项目概述 =====
def add_background(prs, pn):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s); add_header(s, "项目背景与痛点分析", pn)
    # 痛点
    add_round_rect(s, Inches(0.6), Inches(1.4), Inches(5.8), Inches(5.2), C_RED_BG, C_RED_BD)
    add_rect(s, Inches(0.6), Inches(1.4), Inches(5.8), Inches(0.5), C_RED_TX)
    add_tb(s, Inches(0.8), Inches(1.45), Inches(5.4), Inches(0.4),
           "😤 现有痛点", fs=16, color=C_WHITE, bold=True)
    pains = [
        ("信息分散","AI/大模型岗位散落在6+招聘平台，需逐个搜索"),
        ("搜索低效","传统关键词难以匹配专业岗位描述，技术栈更新快"),
        ("数据孤岛","无法跨平台对比薪资、城市分布、技能需求"),
        ("分析困难","手动筛选后难以统计分析、趋势洞察"),
        ("筛选耗时","实习/校招/社招混杂，需手动过滤无关岗位"),
    ]
    for i,(t,d) in enumerate(pains):
        y = Inches(2.1 + i*0.88)
        add_round_rect(s, Inches(0.9), y, Inches(5.2), Inches(0.75), C_CARD, C_BORDER)
        add_tb(s, Inches(1.1), y+Inches(0.08), Inches(1.2), Inches(0.3),
               t, fs=12, color=C_RED_TX, bold=True)
        add_tb(s, Inches(1.1), y+Inches(0.38), Inches(4.8), Inches(0.35),
               d, fs=10, color=C_BODY)
    # 方案
    add_round_rect(s, Inches(6.8), Inches(1.4), Inches(5.8), Inches(5.2), C_GREEN_BG, C_GREEN_BD)
    add_rect(s, Inches(6.8), Inches(1.4), Inches(5.8), Inches(0.5), C_DECO3)
    add_tb(s, Inches(7.0), Inches(1.45), Inches(5.4), Inches(0.4),
           "💡 解决方案", fs=16, color=C_WHITE, bold=True)
    sols = [
        ("6平台统一采集","反检测爬虫自动采集BOSS/智联/51job/牛客/实习僧/猎聘"),
        ("RAG智能问答","自然语言提问，AI基于真实数据回答+引用来源"),
        ("多维筛选统计","8维度筛选+8类统计图表，薪资/城市/技能一键分析"),
        ("Agent工具调用","Function Calling让AI主动查询统计，复杂问题精准"),
        ("字段标准化","薪资/学历/经验/规模自动归一化，数据质量保障"),
    ]
    for i,(t,d) in enumerate(sols):
        y = Inches(2.1 + i*0.88)
        add_round_rect(s, Inches(7.1), y, Inches(5.2), Inches(0.75), C_CARD, C_BORDER)
        add_tb(s, Inches(7.3), y+Inches(0.08), Inches(1.5), Inches(0.3),
               t, fs=12, color=C_DECO3, bold=True)
        add_tb(s, Inches(7.3), y+Inches(0.38), Inches(4.8), Inches(0.35),
               d, fs=10, color=C_BODY)

def add_v2_evolution(prs, pn):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s); add_header(s, "v2.0 版本演进", pn)
    add_round_rect(s, Inches(0.6), Inches(1.4), Inches(12.1), Inches(0.8), C_TAG_BG)
    add_tb(s, Inches(0.9), Inches(1.5), Inches(11.5), Inches(0.6),
           "v1.2 完成基础能力（6平台+RAG+Provider+异常体系）后，暴露4个新痛点，v2.0针对性增强，完全向后兼容。",
           fs=12, color=C_BODY)
    evos = [
        ("🔧","Prompt模板配置化","改system prompt要改业务代码、重启",
         "PROMPT_TEMPLATES字典+get_prompt()变量填充，改prompt无需改代码", C_DECO1),
        ("🔄","多轮上下文检索","多轮\"它/那个\"指代消解失败",
         "multi_turn_query拼接最近N轮，RAG_MULTI_TURN_HISTORY控制", C_ACCENT),
        ("🎭","HyDE查询重写","模糊问题向量召回率低",
         "LLM生成假设文档做embedding，提升召回率5-15%", C_DECO3),
        ("🤖","Agent Function Calling","复杂统计答不准(如对比北京上海薪资)",
         "ReAct调用search/count/salary_stats，精准统计", C_DECO4),
    ]
    for i,(ic,t,p,sol,c) in enumerate(evos):
        col,row = i%2, i//2
        x = Inches(0.6 + col*6.2); y = Inches(2.5 + row*2.3)
        add_round_rect(s, x, y, Inches(5.8), Inches(2.0), C_CARD, C_BORDER)
        add_rect(s, x, y, Inches(5.8), Inches(0.08), c)
        add_tb(s, x+Inches(0.2), y+Inches(0.2), Inches(0.5), Inches(0.5),
               ic, fs=24, fn="Segoe UI Emoji")
        add_tb(s, x+Inches(0.8), y+Inches(0.2), Inches(4.8), Inches(0.4),
               t, fs=15, color=C_DARK, bold=True)
        add_tb(s, x+Inches(0.3), y+Inches(0.75), Inches(0.5), Inches(0.3),
               "痛点：", fs=10, color=C_RED_TX, bold=True)
        add_tb(s, x+Inches(0.85), y+Inches(0.75), Inches(4.7), Inches(0.3),
               p, fs=10, color=C_BODY)
        add_tb(s, x+Inches(0.3), y+Inches(1.2), Inches(0.5), Inches(0.3),
               "方案：", fs=10, color=C_DECO3, bold=True)
        add_tb(s, x+Inches(0.85), y+Inches(1.2), Inches(4.7), Inches(0.6),
               sol, fs=10, color=C_BODY)

def add_target_users(prs, pn):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s); add_header(s, "目标用户与角色权限", pn)
    users = [
        ("🎓","AI方向实习生","查找实习校招岗位\n对比薪资技能要求\n了解市场趋势", C_DECO1),
        ("🏫","高校就业指导","分析就业市场\n岗位需求统计\n技能要求洞察", C_ACCENT),
        ("📊","市场研究者","招聘趋势分析\n跨平台对比研究\n数据导出分析", C_DECO3),
    ]
    for i,(ic,t,d,c) in enumerate(users):
        x = Inches(0.6 + i*4.2); y = Inches(1.4)
        add_round_rect(s, x, y, Inches(3.9), Inches(1.8), C_CARD, C_BORDER)
        add_rect(s, x, y, Inches(3.9), Inches(0.08), c)
        add_tb(s, x, y+Inches(0.2), Inches(3.9), Inches(0.5),
               ic, fs=32, align=PP_ALIGN.CENTER, fn="Segoe UI Emoji")
        add_tb(s, x, y+Inches(0.8), Inches(3.9), Inches(0.35),
               t, fs=15, color=C_DARK, bold=True, align=PP_ALIGN.CENTER)
        add_tb(s, x+Inches(0.3), y+Inches(1.2), Inches(3.3), Inches(0.5),
               d, fs=10, color=C_LIGHT, align=PP_ALIGN.CENTER)
    add_tb(s, Inches(0.6), Inches(3.5), Inches(12), Inches(0.4),
           "角色权限体系", fs=16, color=C_DARK, bold=True)
    hdrs = ["功能模块","普通用户","管理员"]
    cws = [Inches(4.0), Inches(3.8), Inches(3.8)]
    cxs = [Inches(0.6), Inches(4.6), Inches(8.4)]
    add_rect(s, cxs[0], Inches(4.0), sum(cws, start=Emu(0)) if False else Inches(11.6), Inches(0.45), C_PRIMARY)
    for j,h in enumerate(hdrs):
        add_tb(s, cxs[j]+Inches(0.15), Inches(4.05), cws[j]-Inches(0.3), Inches(0.35),
               h, fs=12, color=C_WHITE, bold=True, align=PP_ALIGN.CENTER)
    perms = [
        ("浏览岗位/筛选/统计/导出","✅","✅"),
        ("智能问答（RAG/Agent）","✅","✅"),
        ("数据总览（Dashboard）","✅","✅"),
        ("创建/取消采集任务","❌","✅"),
        ("查看采集任务列表","❌","✅"),
        ("同步RAG向量库","❌","✅"),
        ("用户管理/日志查询","❌","✅"),
    ]
    for i,(m,u,a) in enumerate(perms):
        y = Inches(4.45 + i*0.35)
        bg = C_CARD if i%2==0 else C_TAG_BG
        add_rect(s, cxs[0], y, Inches(11.6), Inches(0.35), bg)
        add_tb(s, cxs[0]+Inches(0.15), y+Inches(0.04), cws[0]-Inches(0.3), Inches(0.28),
               m, fs=10, color=C_DARK)
        uc = C_DECO3 if u=="✅" else C_LIGHT
        add_tb(s, cxs[1], y+Inches(0.04), cws[1], Inches(0.28),
               u, fs=11, color=uc, bold=True, align=PP_ALIGN.CENTER)
        add_tb(s, cxs[2], y+Inches(0.04), cws[2], Inches(0.28),
               a, fs=11, color=C_DECO3, bold=True, align=PP_ALIGN.CENTER)

# ===== 02 功能模块 =====
def add_feature_modules(prs, pn):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s); add_header(s, "功能模块总览（10大模块 · 20+功能点）", pn)
    mods = [
        ("📊","数据总览","Dashboard 6图表汇总\n关键指标一目了然","P0", C_DECO1),
        ("🔐","用户认证","注册登录·JWT鉴权\n双角色权限管理","P0", C_DECO4),
        ("🕷️","岗位采集","6平台爬虫·反检测四层\n任务管理·进度监控","P0", C_RED_TX),
        ("🔍","岗位筛选","8维度筛选·分页排序\nCSV/Excel导出","P0", C_ACCENT),
        ("📈","统计分析","8类统计图表\n薪资/城市/技能/公司","P1", C_DECO3),
        ("💬","RAG智能问答","两阶段检索·流式SSE\n抗幻觉·引用来源","P1", C_PRIMARY_LT),
        ("🤖","Agent模式","Function Calling\nReAct迭代·工具调用","P1", C_DECO4),
        ("📝","字段标准化","薪资/学历/经验/规模\n自动归一化处理","P1", C_DECO3),
        ("⚠️","异常处理","ExceptionFactory\n12业务异常·trace_id","P1", C_ACCENT),
        ("📋","日志系统","文件+DB双写\n按天轮转·条件查询","P1", C_DARK),
    ]
    for i,(ic,t,d,pri,c) in enumerate(mods):
        col,row = i%5, i//5
        x = Inches(0.4 + col*2.55); y = Inches(1.4 + row*2.85)
        add_round_rect(s, x, y, Inches(2.4), Inches(2.6), C_CARD, C_BORDER)
        add_rect(s, x, y, Inches(2.4), Inches(0.08), c)
        pc = C_RED_TX if pri=="P0" else (C_ACCENT if pri=="P1" else C_LIGHT)
        add_round_rect(s, x+Inches(1.75), y+Inches(0.15), Inches(0.5), Inches(0.25), pc)
        add_tb(s, x+Inches(1.75), y+Inches(0.16), Inches(0.5), Inches(0.23),
               pri, fs=8, color=C_WHITE, bold=True, align=PP_ALIGN.CENTER)
        add_tb(s, x, y+Inches(0.35), Inches(2.4), Inches(0.5),
               ic, fs=28, align=PP_ALIGN.CENTER, fn="Segoe UI Emoji")
        add_tb(s, x, y+Inches(0.95), Inches(2.4), Inches(0.35),
               t, fs=14, color=C_DARK, bold=True, align=PP_ALIGN.CENTER)
        add_rect(s, x+Inches(0.5), y+Inches(1.35), Inches(1.4), Pt(0.8), C_BORDER)
        add_tb(s, x+Inches(0.15), y+Inches(1.5), Inches(2.1), Inches(0.9),
               d, fs=10, color=C_LIGHT, align=PP_ALIGN.CENTER)

def add_tech_stack(prs, pn):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s); add_header(s, "技术栈选型与选型理由", pn)
    layers = [
        ("前端层","Vue 3 · Vite · Element Plus · ECharts",
         "响应式组件化 · 企业级UI库 · 中文图表生态成熟", C_DECO4),
        ("API层","FastAPI · JWT · SSE流式 · 全局异常",
         "异步高性能 · 自带OpenAPI文档 · 原生流式响应支持", C_DECO1),
        ("服务层","RAG检索 · Agent调度 · Provider抽象 · 字段标准化",
         "两阶段检索 · ReAct模式 · 解耦模型调用 · 数据归一化", C_ACCENT),
        ("LLM层","MiMo-v2.5/pro · BAAI/bge-base-zh · bge-reranker",
         "中文语义优化 · 多模态支持 · 向量召回+重排两阶段", C_DECO3),
        ("爬虫层","Playwright · DrissionPage · stealth · fontTools",
         "跨浏览器自动化 · 反检测四层策略 · 动态字体解密", C_RED_TX),
        ("数据层","MySQL 8.0 · ChromaDB · SQLAlchemy 2.0",
         "关系型复杂查询 · 本地向量库 · Python成熟ORM", C_DARK),
    ]
    for i,(name,tech,reason,c) in enumerate(layers):
        y = Inches(1.4 + i*0.9)
        add_round_rect(s, Inches(0.6), y, Inches(1.4), Inches(0.7), c)
        add_tb(s, Inches(0.6), y+Inches(0.15), Inches(1.4), Inches(0.4),
               name, fs=13, color=C_WHITE, bold=True, align=PP_ALIGN.CENTER)
        add_round_rect(s, Inches(2.2), y, Inches(10.5), Inches(0.7), C_CARD, C_BORDER)
        add_tb(s, Inches(2.5), y+Inches(0.08), Inches(10), Inches(0.3),
               tech, fs=12, color=C_DARK, bold=True)
        add_tb(s, Inches(2.5), y+Inches(0.38), Inches(10), Inches(0.3),
               reason, fs=10, color=C_LIGHT)
        if i<5: add_circle(s, Inches(1.3), y+Inches(0.85), Inches(0.05), c)

# ===== 03 系统架构 =====
def add_architecture(prs, pn):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s); add_header(s, "系统架构设计（请求管道+分层）", pn)
    # 前端
    add_round_rect(s, Inches(0.6), Inches(1.35), Inches(12.1), Inches(0.7), C_DECO4)
    add_tb(s, Inches(0.8), Inches(1.42), Inches(2), Inches(0.3),
           "用户端 Vue 3", fs=11, color=C_WHITE, bold=True)
    for i,item in enumerate(["岗位浏览","智能问答","统计图表","采集管理","日志查询","Dashboard"]):
        x = Inches(2.8 + i*1.6)
        add_round_rect(s, x, Inches(1.45), Inches(1.4), Inches(0.5), C_WHITE)
        add_tb(s, x, Inches(1.5), Inches(1.4), Inches(0.4),
               item, fs=10, color=C_DECO4, align=PP_ALIGN.CENTER, bold=True)
    a1 = s.shapes.add_shape(MSO_SHAPE.DOWN_ARROW, Inches(6.4), Inches(2.1), Inches(0.3), Inches(0.25))
    a1.fill.solid(); a1.fill.fore_color.rgb = C_BORDER; a1.line.fill.background()
    # 请求管道
    add_round_rect(s, Inches(0.6), Inches(2.4), Inches(12.1), Inches(0.9), C_DECO1)
    add_tb(s, Inches(0.8), Inches(2.45), Inches(2), Inches(0.3),
           "FastAPI 请求管道", fs=11, color=C_WHITE, bold=True)
    pipes = [("CORS","跨域"),("日志中间件","请求日志"),("JWT鉴权","角色校验"),("全局异常","统一格式")]
    for i,(n,d) in enumerate(pipes):
        x = Inches(2.5 + i*2.5)
        add_round_rect(s, x, Inches(2.5), Inches(2.2), Inches(0.7), C_WHITE)
        add_tb(s, x, Inches(2.55), Inches(2.2), Inches(0.3),
               n, fs=10, color=C_DECO1, bold=True, align=PP_ALIGN.CENTER)
        add_tb(s, x, Inches(2.82), Inches(2.2), Inches(0.3),
               d, fs=8, color=C_LIGHT, align=PP_ALIGN.CENTER)
    a2 = s.shapes.add_shape(MSO_SHAPE.DOWN_ARROW, Inches(6.4), Inches(3.35), Inches(0.3), Inches(0.25))
    a2.fill.solid(); a2.fill.fore_color.rgb = C_BORDER; a2.line.fill.background()
    # 服务层
    svcs = [
        ("认证服务","auth_service\nJWT+bcrypt", C_DECO4),
        ("采集服务","crawl_service\n6平台调度", C_RED_TX),
        ("岗位服务","job_service\n筛选/统计/导出", C_ACCENT),
        ("RAG检索","rag_service\n两阶段检索", C_DECO1),
        ("Agent服务","agent_service\n工具调用", C_DECO3),
        ("LLM抽象","llm/provider\n模型切换", C_PRIMARY_LT),
    ]
    for i,(n,d,c) in enumerate(svcs):
        x = Inches(0.6 + i*2.08)
        add_round_rect(s, x, Inches(3.7), Inches(1.9), Inches(1.1), C_CARD, C_BORDER)
        add_rect(s, x, Inches(3.7), Inches(1.9), Inches(0.08), c)
        add_tb(s, x, Inches(3.85), Inches(1.9), Inches(0.3),
               n, fs=11, color=c, bold=True, align=PP_ALIGN.CENTER)
        add_tb(s, x+Inches(0.1), Inches(4.15), Inches(1.7), Inches(0.5),
               d, fs=9, color=C_LIGHT, align=PP_ALIGN.CENTER)
    a3 = s.shapes.add_shape(MSO_SHAPE.DOWN_ARROW, Inches(6.4), Inches(4.85), Inches(0.3), Inches(0.25))
    a3.fill.solid(); a3.fill.fore_color.rgb = C_BORDER; a3.line.fill.background()
    # 数据层
    dbs = [
        ("MySQL","业务数据\nusers/jobs/conversations\ncrawl_tasks/token_usages", C_DECO1),
        ("ChromaDB","向量数据\nbge-base-zh embedding\ncosine距离检索", C_DECO3),
        ("本地文件","文件存储\nuploads/images / logs", C_DARK),
    ]
    for i,(n,d,c) in enumerate(dbs):
        x = Inches(0.6 + i*4.2)
        add_round_rect(s, x, Inches(5.2), Inches(3.9), Inches(1.1), c)
        add_tb(s, x, Inches(5.3), Inches(3.9), Inches(0.3),
               n, fs=14, color=C_WHITE, bold=True, align=PP_ALIGN.CENTER)
        add_tb(s, x+Inches(0.2), Inches(5.6), Inches(3.5), Inches(0.6),
               d, fs=9, color=RGBColor(0xD0,0xE0,0xF0), align=PP_ALIGN.CENTER)

def add_database(prs, pn):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s); add_header(s, "数据库设计（MySQL 8.0 · 8张表）", pn)
    tbls = [
        ("users 用户表",["id PK","username UNIQUE","password_hash","role(user/admin)","created_at"], C_DECO4),
        ("crawl_tasks 采集任务",["id PK","platform","keywords JSON","cities JSON","status/count","created_by FK"], C_RED_TX),
        ("jobs 岗位表★",["id PK","platform/task_id FK","job_title/company/city","salary(min/max/unit)","job_type/edu/exp","skills/desc/url"], C_ACCENT),
        ("conversations",["id PK","user_id FK","title/model_name","created_at"], C_DECO1),
        ("messages 消息",["id PK","conv_id FK","role/content","model_name/image_id","created_at"], C_DECO1),
        ("token_usages",["id PK","user_id FK","platform/model_name","prompt/completion","duration/call_type","created_at"], C_DECO3),
        ("uploaded_files",["id PK","user_id FK","file_url/mime","file_size/type","created_at"], C_DARK),
        ("log_entries",["id PK","user_id/username","op_type/level","method/path/status","duration/created_at"], C_PRIMARY_LT),
    ]
    for i,(name,fields,c) in enumerate(tbls):
        col,row = i%4, i//4
        x = Inches(0.4 + col*3.2); y = Inches(1.4 + row*2.85)
        add_round_rect(s, x, y, Inches(3.0), Inches(2.6), C_CARD, C_BORDER)
        add_rect(s, x, y, Inches(3.0), Inches(0.4), c)
        add_tb(s, x+Inches(0.15), y+Inches(0.05), Inches(2.7), Inches(0.3),
               name, fs=10, color=C_WHITE, bold=True)
        for j,f in enumerate(fields):
            fy = y + Inches(0.5 + j*0.32)
            add_tb(s, x+Inches(0.2), fy, Inches(2.6), Inches(0.28),
                   f"▸ {f}", fs=9, color=C_BODY)
    add_round_rect(s, Inches(0.4), Inches(6.9), Inches(12.5), Inches(0.35), C_TAG_BG)
    add_tb(s, Inches(0.6), Inches(6.93), Inches(12), Inches(0.3),
           "ER关系：users 1──N crawl_tasks 1──N jobs  |  users 1──N conversations 1──N messages  |  users 1──N token_usages/files/logs",
           fs=9, color=C_BODY)

def add_api_list(prs, pn):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s); add_header(s, "接口清单（30+ RESTful API）", pn)
    grps = [
        ("认证接口","5个",["/api/auth/register","/api/auth/login","/api/auth/me","/api/auth/users","角色管理"], C_DECO4),
        ("采集接口","4个·管理员",["/crawl 创建任务","/crawl/login 预热","/crawl/tasks 列表","取消/详情任务"], C_RED_TX),
        ("岗位接口","3个·公开",["/search 8维筛选","/filter-options","/{id} 详情","分页/排序/标签"], C_ACCENT),
        ("统计接口","8个·公开",["dashboard汇总","skills/cities/salary","platforms/companies","skill-combinations"], C_DECO3),
        ("问答接口","9个·JWT",["conversations CRUD","messages SSE流式","models 模型列表","recommend 推荐","agent/tools + rag/enh"], C_DECO1),
        ("导出接口","2个·公开",["/export/csv","/export/excel","UTF-8·冻结首行","自动列宽·筛选"], C_DECO2),
        ("上传接口","2个·JWT",["/upload/image ≤10MB","/upload/file ≤50MB","UUID重命名·MIME","用户隔离·5格式"], C_PRIMARY_LT),
        ("日志/系统","5个·管理员",["/api/logs 8维查询","/health 健康检查","/docs Swagger","/redoc ReDoc","/uploads 静态"], C_DARK),
    ]
    for i,(name,cnt,items,c) in enumerate(grps):
        col,row = i%4, i//4
        x = Inches(0.4 + col*3.2); y = Inches(1.4 + row*2.85)
        add_round_rect(s, x, y, Inches(3.0), Inches(2.6), C_CARD, C_BORDER)
        add_rect(s, x, y, Inches(3.0), Inches(0.4), c)
        add_tb(s, x+Inches(0.15), y+Inches(0.05), Inches(2.0), Inches(0.3),
               name, fs=11, color=C_WHITE, bold=True)
        add_round_rect(s, x+Inches(2.25), y+Inches(0.07), Inches(0.65), Inches(0.25), C_WHITE)
        add_tb(s, x+Inches(2.25), y+Inches(0.08), Inches(0.65), Inches(0.23),
               cnt, fs=8, color=c, bold=True, align=PP_ALIGN.CENTER)
        for j,item in enumerate(items):
            fy = y + Inches(0.55 + j*0.45)
            add_tb(s, x+Inches(0.15), fy, Inches(2.7), Inches(0.4),
                   f"▸ {item}", fs=9, color=C_BODY)

# ===== 04 6平台爬虫 =====
def add_crawler_platforms(prs, pn):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s); add_header(s, "6 平台定制化采集策略总览", pn)
    plats = [
        ("BOSS直聘","DrissionPage","接口监听\n(joblist API)",
         "profile持久化+无条件cookie加载\nexpiry字段兼容+域名过滤\n风控熔断检测+风险页识别\nSingletonLock清理+profile重置重试", C_ACCENT),
        ("智联招聘","Playwright","API拦截+DOM降级",
         "预热登录(首页非login页)\nAPI响应拦截优先获取结构化数据\nAPI失败自动降级DOM解析\n字段缺失走_sanitize_field兜底", C_DECO1),
        ("前程无忧","Playwright","API拦截模式",
         "api/job/search接口响应拦截\n直接获取JSON结构化数据\n规避DOM选择器脆弱问题\n数据字段完整性高", C_DECO3),
        ("牛客网","Playwright","管道解析\n(详见下页)",
         "★job-info-item管道\"|\"拆分\n33城白名单+学历/届/天周月关键词\nfull_text=标题+公司+双info提取技能\nF12 5卡片验证：拼多/联想/蚂蚁/京东/小米", C_DECO4),
        ("实习僧","Playwright","DOM解析模式",
         "字体反爬破解(woff动态·98字符映射)\n详情页深度采集+重建字体映射\n2-5s随机延迟+人类滚动模拟\n风控熔断+失败自动兜底", C_RED_TX),
        ("猎聘","Playwright","DOM解析模式",
         "Cookie持久化+手动登录后自动保存\nDOM选择器适配页面结构\n公司规模/学历/经验标准化\n采集节奏控制防封禁", RGBColor(0x2C,0x3E,0x50)),
    ]
    for i,(name,tech,mode,custom,c) in enumerate(plats):
        col,row = i%3, i//3
        x = Inches(0.5 + col*4.25); y = Inches(1.45 + row*2.8)
        w, h = Inches(3.9), Inches(2.55)
        add_round_rect(s, x, y, w, h, C_CARD, C_BORDER)
        add_rect(s, x, y, w, Inches(0.08), c)
        # 平台名+技术
        add_tb(s, x+Inches(0.2), y+Inches(0.18), Inches(1.6), Inches(0.35),
               name, fs=15, color=C_DARK, bold=True)
        add_round_rect(s, x+Inches(2.0), y+Inches(0.2), Inches(0.85), Inches(0.25), C_TAG_BG)
        add_tb(s, x+Inches(2.0), y+Inches(0.21), Inches(0.85), Inches(0.22),
               tech, fs=8, color=C_PRIMARY_LT, align=PP_ALIGN.CENTER, bold=True)
        add_round_rect(s, x+Inches(2.95), y+Inches(0.2), Inches(0.85), Inches(0.25), c)
        add_tb(s, x+Inches(2.95), y+Inches(0.21), Inches(0.85), Inches(0.22),
               mode.split("\n")[0], fs=7, color=C_WHITE, align=PP_ALIGN.CENTER, bold=True)
        # 分割线
        add_rect(s, x+Inches(0.2), y+Inches(0.65), w-Inches(0.4), Pt(0.8), C_BORDER)
        # 定制化策略
        add_tb(s, x+Inches(0.2), y+Inches(0.75), w-Inches(0.4), Inches(0.25),
               "定制化策略", fs=9, color=c, bold=True)
        lines = custom.split("\n")
        for j,line in enumerate(lines[:4]):
            add_tb(s, x+Inches(0.25), y+Inches(1.05 + j*0.35), w-Inches(0.5), Inches(0.32),
                   f"▸ {line}", fs=8.5, color=C_BODY)

def add_nowcoder_detail(prs, pn):
    """牛客网爬虫详情页 - 管道分隔文本智能解析优化 (v2.0 基于真实DOM数据)"""
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s); add_header(s, "牛客网爬虫 - 管道分隔文本智能解析（v2.0 重点修复·真实DOM）", pn)

    # ===== 上半部分：问题 vs 方案 =====
    # 左侧：问题诊断（基于真实调试数据）
    add_round_rect(s, Inches(0.5), Inches(1.35), Inches(6.1), Inches(2.5), C_RED_BG, C_RED_BD)
    add_rect(s, Inches(0.5), Inches(1.35), Inches(6.1), Inches(0.45), C_RED_TX)
    add_tb(s, Inches(0.7), Inches(1.38), Inches(5.7), Inches(0.38),
           "⚠ 修复前·真实F12调试发现5个问题", fs=13, color=C_WHITE, bold=True)
    problems = [
        ("① job-info-item 只取首项","query_selector只拿到第1个item(\"兼顾学业\"),丢失城市/学历/经验"),
        ("② 管道文本未拆分","\"上海 | 2027届 | 硕士\" 作为整串存入 tags，city/edu/exp全空"),
        ("③ 公司选择器太窄","只用 .company-name 偶尔未命中 → 实际可用 .company-right > .company-name"),
        ("④ 技能只看标题","仅从 job-name 提取(如\"agent\")，缺少完整卡片上下文"),
        ("⑤ 城市默认值掩盖问题","city空→填\"全国\"，实际 .job-info-item 管道里就有城市"),
    ]
    for i,(field,desc) in enumerate(problems):
        y = Inches(1.88 + i*0.38)
        add_tb(s, Inches(0.75), y, Inches(2.2), Inches(0.22),
               field, fs=8.8, color=C_RED_TX, bold=True)
        add_tb(s, Inches(2.95), y, Inches(3.5), Inches(0.36),
               desc, fs=8.2, color=C_DARK)

    # 右侧：解决方案（4步管道解析）
    add_round_rect(s, Inches(6.8), Inches(1.35), Inches(6.0), Inches(2.5), C_GREEN_BG, C_GREEN_BD)
    add_rect(s, Inches(6.8), Inches(1.35), Inches(6.0), Inches(0.45), C_DECO3)
    add_tb(s, Inches(7.0), Inches(1.38), Inches(5.6), Inches(0.38),
           "✓ 修复方案·_parse_job_info_items() 四步法", fs=13, color=C_WHITE, bold=True)
    sols = [
        ("Step 1 管道拆分","按 \"|\" 分割 .job-info-item 全部 innerText 为片段数组"),
        ("Step 2 城市识别","33城市白名单匹配(北京/上海/深圳/杭州/广州/成都...)"),
        ("Step 3 学历经验分类","学历关键词(本科/硕士/博士/大专) + 经验关键词(届/年/天/周/月)"),
        ("Step 4 完整技能提取","full_text = 标题+公司+job-info+company-info，增强提取"),
    ]
    for i,(step,desc) in enumerate(sols):
        y = Inches(1.88 + i*0.45)
        add_round_rect(s, Inches(7.0), y, Inches(1.4), Inches(0.38), C_DECO3)
        add_tb(s, Inches(7.0), y+Inches(0.04), Inches(1.4), Inches(0.3),
               step, fs=7.8, color=C_WHITE, bold=True, align=PP_ALIGN.CENTER)
        add_tb(s, Inches(8.5), y+Inches(0.04), Inches(4.15), Inches(0.38),
               desc, fs=8.5, color=C_DARK)

    # ===== 中部：真实卡片DOM结构 + 数据流（2张真实案例） =====
    add_round_rect(s, Inches(0.5), Inches(4.0), Inches(12.3), Inches(2.95), C_CARD, C_BORDER)
    add_tb(s, Inches(0.7), Inches(4.05), Inches(12), Inches(0.3),
           "📋 基于真实F12 DOM数据 · 2张卡片完整解析流（拼多多集团-PDD / 联想（北京）有限公司）",
           fs=11, color=C_DARK, bold=True)

    # --- 真实案例 1：拼多多 ---
    add_round_rect(s, Inches(0.7), Inches(4.42), Inches(5.9), Inches(1.15), C_BLUE_BG, C_BLUE_BD)
    add_tb(s, Inches(0.85), Inches(4.46), Inches(5.6), Inches(0.22),
           "【真实案例1】校招 | 大模型算法工程师(2027届) · 拼多多集团-PDD",
           fs=9, color=C_DECO1, bold=True)
    # 原始管道文本
    add_round_rect(s, Inches(0.85), Inches(4.72), Inches(2.2), Inches(0.4), C_TAG_BG)
    add_tb(s, Inches(0.88), Inches(4.75), Inches(2.14), Inches(0.18),
           "job-info-item 原文", fs=7.5, color=C_PRIMARY_LT, bold=True)
    add_tb(s, Inches(0.88), Inches(4.92), Inches(2.14), Inches(0.18),
           "兼顾学业|HR刚处理|上海|2027届|硕士", fs=7, color=C_BODY, fn="Consolas")
    # 箭头1
    a1 = s.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(3.08), Inches(4.82), Inches(0.22), Inches(0.15))
    a1.fill.solid(); a1.fill.fore_color.rgb = C_ACCENT; a1.line.fill.background()
    # 拆分后
    add_round_rect(s, Inches(3.33), Inches(4.72), Inches(1.45), Inches(0.4), C_TAG_BG)
    add_tb(s, Inches(3.36), Inches(4.75), Inches(1.39), Inches(0.18),
           "split 5片段", fs=7.5, color=C_PRIMARY_LT, bold=True)
    add_tb(s, Inches(3.36), Inches(4.92), Inches(1.39), Inches(0.18),
           "[兼顾学业,HR刚处理简历,上海,2027届,硕士]", fs=6.2, color=C_BODY, fn="Consolas")
    # 箭头2
    a2 = s.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(4.82), Inches(4.82), Inches(0.22), Inches(0.15))
    a2.fill.solid(); a2.fill.fore_color.rgb = C_DECO3; a2.line.fill.background()
    # 结果
    add_round_rect(s, Inches(5.08), Inches(4.72), Inches(1.4), Inches(0.82), C_GREEN_BG)
    add_tb(s, Inches(5.12), Inches(4.74), Inches(1.32), Inches(0.18),
           "归类结果 ✓", fs=7.5, color=C_DECO3, bold=True)
    add_tb(s, Inches(5.12), Inches(4.92), Inches(1.32), Inches(0.58),
           "城市:上海\n学历:硕士\n经验:2027届\ntags:[兼顾学业,HR刚处理简历]",
           fs=6.8, color=C_DARK, fn="Consolas")
    # company-info-item
    add_round_rect(s, Inches(0.85), Inches(5.18), Inches(5.63), Inches(0.35), C_YELLOW_BG)
    add_tb(s, Inches(0.9), Inches(5.2), Inches(2.6), Inches(0.18),
           "company-info-item: 电商 | 1000-9999人 | 校招高薪榜  →  技能提取: 大模型,算法,工程师,校招,拼多多,电商",
           fs=7.2, color=C_DARK, fn="Consolas")

    # --- 真实案例 2：联想 ---
    add_round_rect(s, Inches(6.8), Inches(4.42), Inches(5.9), Inches(1.15), C_YELLOW_BG, C_YELLOW_BD)
    add_tb(s, Inches(6.95), Inches(4.46), Inches(5.6), Inches(0.22),
           "【真实案例2】实习 | 大模型agent工程师 · 联想（北京）有限公司",
           fs=9, color=C_ACCENT, bold=True)
    # 原始管道文本
    add_round_rect(s, Inches(6.95), Inches(4.72), Inches(2.2), Inches(0.4), C_TAG_BG)
    add_tb(s, Inches(6.98), Inches(4.75), Inches(2.14), Inches(0.18),
           "job-info-item 原文", fs=7.5, color=C_PRIMARY_LT, bold=True)
    add_tb(s, Inches(6.98), Inches(4.92), Inches(2.14), Inches(0.18),
           "暑假可投|HR今日在线|北京|4天/周|最少2个月|本科",
           fs=6.5, color=C_BODY, fn="Consolas")
    # 箭头1
    b1 = s.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(9.18), Inches(4.82), Inches(0.22), Inches(0.15))
    b1.fill.solid(); b1.fill.fore_color.rgb = C_ACCENT; b1.line.fill.background()
    # 拆分后
    add_round_rect(s, Inches(9.43), Inches(4.72), Inches(1.45), Inches(0.4), C_TAG_BG)
    add_tb(s, Inches(9.46), Inches(4.75), Inches(1.39), Inches(0.18),
           "split 6片段", fs=7.5, color=C_PRIMARY_LT, bold=True)
    add_tb(s, Inches(9.46), Inches(4.92), Inches(1.39), Inches(0.18),
           "[暑假可投,HR今日在线,北京,4天/周,最少2个月,本科]",
           fs=5.8, color=C_BODY, fn="Consolas")
    # 箭头2
    b2 = s.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(10.92), Inches(4.82), Inches(0.22), Inches(0.15))
    b2.fill.solid(); b2.fill.fore_color.rgb = C_DECO3; b2.line.fill.background()
    # 结果
    add_round_rect(s, Inches(11.18), Inches(4.72), Inches(1.42), Inches(0.82), C_GREEN_BG)
    add_tb(s, Inches(11.22), Inches(4.74), Inches(1.34), Inches(0.18),
           "归类结果 ✓", fs=7.5, color=C_DECO3, bold=True)
    add_tb(s, Inches(11.22), Inches(4.92), Inches(1.34), Inches(0.58),
           "城市:北京\n学历:本科\n经验:4天/周|最少2个月\ntags:[暑假可投,HR今日在线]",
           fs=6.8, color=C_DARK, fn="Consolas")
    # company-info-item
    add_round_rect(s, Inches(6.95), Inches(5.18), Inches(5.63), Inches(0.35), C_BLUE_BG)
    add_tb(s, Inches(7.0), Inches(5.2), Inches(5.5), Inches(0.18),
           "company-info-item: 零售 | 1000-9999人 | 高新技术  →  技能提取: 大模型,agent,工程师,实习,联想,零售",
           fs=7.2, color=C_DARK, fn="Consolas")

    # DOM选择器速查表
    dom_hdr_y = Inches(5.62)
    add_rect(s, Inches(0.7), dom_hdr_y, Inches(12.0), Inches(0.3), C_DECO4)
    dom_hdrs = ["DOM 选择器", ".job-name", ".company-name", ".job-salary", ".job-info-item (管道)", ".company-info-item (管道)", "详情链接"]
    dom_ws = [Inches(2.1), Inches(2.0), Inches(1.6), Inches(1.5), Inches(2.6), Inches(2.4)]
    dom_x = Inches(0.7)
    for hdr, hw in zip(dom_hdrs, dom_ws):
        add_tb(s, dom_x+Inches(0.08), dom_hdr_y+Inches(0.05), hw-Inches(0.16), Inches(0.2),
               hdr, fs=7.8, color=C_WHITE, bold=True, align=PP_ALIGN.CENTER)
        dom_x += hw
    # 真实值
    dom_x = Inches(0.7)
    dvals = [
        "真实取值示例",
        "实习|大模型agent工程师",
        "联想（北京）有限公司",
        "220-280元/天",
        "[暑假可投,北京,4天/周,本科...]",
        "[零售,1000-9999人,高新技术]",
        "/jobs/detail/357622?..."
    ]
    dvals_colors = [C_DARK, C_DECO4, C_ACCENT, C_DECO3, C_BLUE_BD, C_YELLOW_BD, C_PRIMARY_LT]
    dom_bg = C_TAG_BG
    add_rect(s, Inches(0.7), Inches(5.94), Inches(12.0), Inches(0.3), dom_bg)
    for val, hw, vc in zip(dvals, dom_ws, dvals_colors):
        add_tb(s, dom_x+Inches(0.08), Inches(5.96), hw-Inches(0.16), Inches(0.24),
               val, fs=7.2, color=vc, bold=(val=="真实取值示例"), align=PP_ALIGN.CENTER, fn="Consolas")
        dom_x += hw
    # 关键词匹配规则
    kw_x = Inches(0.7)
    add_rect(s, kw_x, Inches(6.26), Inches(12.0), Inches(0.3), C_WHITE)
    kws = [
        ("匹配规则", C_DARK),
        ("job-title 前缀清洗", C_RED_TX),
        ("多选择器兜底(.company-right等)", C_ACCENT),
        ("薪资原样保留", C_DECO3),
        ("城市∈33白名单 / 学历∈5关键词 / 经验含届年天周月", C_DECO1),
        ("行业+规模+标签增强技能提取", C_DECO4),
        ("自动补全 https 前缀", C_PRIMARY_LT),
    ]
    kw_ws_same = dom_ws
    kx = kw_x
    for (kword, kcolor), khw in zip(kws, kw_ws_same):
        add_tb(s, kx+Inches(0.06), Inches(6.28), khw-Inches(0.12), Inches(0.24),
               kword, fs=6.8, color=kcolor, bold=True, align=PP_ALIGN.CENTER)
        kx += khw

    # ===== 底部：修复前后5卡片真实数据对比 =====
    add_round_rect(s, Inches(0.5), Inches(7.0), Inches(12.3), Inches(0.28), C_TAG_BG)
    add_tb(s, Inches(0.7), Inches(7.02), Inches(11.8), Inches(0.24),
           "💡 修复成果（F12 5卡片验证）：拼多多/联想/蚂蚁/京东/小米 → 公司名100%命中 · 城市/学历/经验从管道文本中精确提取 · 技能标签从平均1个提升到5+个",
           fs=8.5, color=C_BODY, bold=True)

def add_anti_detect(prs, pn):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s); add_header(s, "反检测四层策略（爬虫核心）", pn)
    layers = [
        ("L1","持久化Context",
         "launch_persistent_context复用Cookies/localStorage/IndexedDB\n"
         "BOSS: set_user_data_path · 其他: Playwright persistent context\n"
         "避免每次新指纹触发风控，减少登录频率", C_DECO1),
        ("L2","Stealth反检测",
         "playwright-stealth覆盖navigator.webdriver/chrome.runtime等几十检测点\n"
         "4套真实设备画像(UA+viewport+语言+时区+WebGL一致对齐)\n"
         "Windows+GTX1660 / Mac+Apple M1 / Firefox+Iris Xe等", C_DECO2),
        ("L3","行为模拟",
         "贝塞尔曲线鼠标轨迹(15-30步插值,控制点随机偏移)\n"
         "人类滚动节奏(小步多次+偶尔大步+随机停顿,非均匀分布)\n"
         "随机键盘敲击间隔 + 采集间隔随机动作批次", C_DECO3),
        ("L4","节奏控制",
         "UA轮换(7个主流浏览器) + 随机视口(5种分辨率)\n"
         "翻页间隔CRAWL_PAGE_INTERVAL=2.0s + random_delay(2,5s)\n"
         "Cookie池健康检查 + 断点续爬checkpoint + BOSS风控熔断", C_DECO4),
    ]
    for i,(tag,t,d,c) in enumerate(layers):
        y = Inches(1.4 + i*1.35)
        ind = i*Inches(0.3)
        w = SLIDE_W - Inches(1.2) - ind*2
        add_round_rect(s, Inches(0.6)+ind, y, w, Inches(1.15), C_CARD, C_BORDER)
        add_round_rect(s, Inches(0.8)+ind, y+Inches(0.2), Inches(0.7), Inches(0.65), c)
        add_tb(s, Inches(0.8)+ind, y+Inches(0.25), Inches(0.7), Inches(0.55),
               tag, fs=18, color=C_WHITE, bold=True, align=PP_ALIGN.CENTER)
        add_tb(s, Inches(1.7)+ind, y+Inches(0.15), w-Inches(1.3), Inches(0.35),
               t, fs=15, color=C_DARK, bold=True)
        add_tb(s, Inches(1.7)+ind, y+Inches(0.5), w-Inches(1.3), Inches(0.6),
               d, fs=10, color=C_BODY)

def add_font_crawl(prs, pn):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s); add_header(s, "字体反爬破解 + 数据清洗", pn)
    # 问题
    add_round_rect(s, Inches(0.6), Inches(1.4), Inches(5.8), Inches(2.3), C_RED_BG, C_RED_BD)
    add_tb(s, Inches(0.9), Inches(1.5), Inches(5.2), Inches(0.35),
           "⚠ 实习僧字体加密问题", fs=14, color=C_RED_TX, bold=True)
    probs = [
        "薪资Unicode私有区乱码（-/天）",
        "经验/规模数字同样加密显示",
        "每次请求woff字体不同(rand参数)",
        "inner_text()拿到加密字符非明文",
    ]
    for i,p in enumerate(probs):
        add_tb(s, Inches(1.0), Inches(1.95+i*0.32), Inches(5.2), Inches(0.3),
               f"● {p}", fs=10, color=C_DARK)
    # 方案
    add_round_rect(s, Inches(6.8), Inches(1.4), Inches(5.8), Inches(2.3), C_GREEN_BG, C_GREEN_BD)
    add_tb(s, Inches(7.1), Inches(1.5), Inches(5.2), Inches(0.35),
           "✓ fontTools 动态映射方案", fs=14, color=C_DECO3, bold=True)
    sols = [
        "正则匹配@font-face:myFont提取字体URL",
        "requests下载动态woff字体文件",
        "fontTools解析woff+cmap表建立映射",
        "支持uniXXXX/英文名/单字符三种格式",
    ]
    for i,sol in enumerate(sols):
        add_tb(s, Inches(7.2), Inches(1.95+i*0.32), Inches(5.2), Inches(0.3),
               f"● {sol}", fs=10, color=C_DARK)
    # 详情页
    add_round_rect(s, Inches(0.6), Inches(4.0), Inches(5.8), Inches(2.7), C_CARD, C_BORDER)
    add_rect(s, Inches(0.6), Inches(4.0), Inches(0.12), Inches(2.7), C_ACCENT2)
    add_tb(s, Inches(1.0), Inches(4.1), Inches(5), Inches(0.35),
           "📄 详情页深度采集（反检测）", fs=14, color=C_DARK, bold=True)
    feats1 = [
        ("2-5s随机延迟","反检测节奏控制"),
        ("人类滚动模拟","小步+大步+停顿"),
        ("风控熔断检测","安全防护机制"),
        ("字体映射重建","每页字体不同需重建"),
        ("描述+技能提取","提升RAG质量"),
        ("失败自动兜底","不中断整体采集"),
    ]
    for i,(t,d) in enumerate(feats1):
        col,row = i%3, i//3
        x = Inches(1.0 + col*1.7); y = Inches(4.6 + row*0.95)
        add_circle(s, x+Inches(0.15), y+Inches(0.15), Inches(0.12), C_DECO3)
        add_tb(s, x+Inches(0.08), y+Inches(0.05), Inches(0.2), Inches(0.2),
               "✓", fs=8, color=C_WHITE, bold=True, align=PP_ALIGN.CENTER)
        add_tb(s, x+Inches(0.4), y+Inches(0.05), Inches(1.2), Inches(0.3),
               t, fs=9.5, color=C_DARK, bold=True)
        add_tb(s, x+Inches(0.4), y+Inches(0.35), Inches(1.2), Inches(0.3),
               d, fs=8.5, color=C_LIGHT)
    # 清洗
    add_round_rect(s, Inches(6.8), Inches(4.0), Inches(5.8), Inches(2.7), C_CARD, C_BORDER)
    add_rect(s, Inches(6.8), Inches(4.0), Inches(0.12), Inches(2.7), C_ACCENT)
    add_tb(s, Inches(7.2), Inches(4.1), Inches(5), Inches(0.35),
           "🧹 字段容错两层防御", fs=14, color=C_DARK, bold=True)
    cleans = [
        ("爬虫层_sanitize_field", "私有区字符检测(U+E000-F8FF)\n解密失败→返回空字符串"),
        ("入库层_sanitize_row", "job_title空→丢弃整条\ncompany空→未知公司\nsalary空→面议\nnormalize标准化"),
        ("附加能力", "技能补充提取(skills<2时)\nUpsert去重(平台+标题+公司)\n每100条批量commit"),
    ]
    for i,(layer,desc) in enumerate(cleans):
        y = Inches(4.6 + i*0.7)
        add_tb(s, Inches(7.2), y, Inches(1.8), Inches(0.3),
               layer, fs=9.5, color=C_ACCENT, bold=True)
        add_tb(s, Inches(7.2), y+Inches(0.3), Inches(5.2), Inches(0.4),
               desc, fs=8.5, color=C_BODY)

# ===== 05 RAG =====
def add_rag_flow(prs, pn):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s); add_header(s, "RAG 两阶段检索 + v2.0 增强工作流", pn)
    steps = [
        ("1","用户提问","自然语言输入", C_DECO4),
        ("2","查询增强","多轮上下文+HyDE\n重写查询", C_ACCENT),
        ("3","向量召回","ChromaDB Top-20\ncosine距离", C_DECO1),
        ("4","Rerank精排","bge-reranker\nTop-K筛选", C_DECO1),
        ("5","Prompt构建","字段加权embedding\n职位×3技能×2", C_DECO3),
        ("6","LLM推理","Provider抽象层\n流式SSE响应", C_DARK),
    ]
    bw, bh = Inches(1.85), Inches(1.5)
    sy = Inches(1.5)
    for i,(no,t,d,c) in enumerate(steps):
        x = Inches(0.5 + i*2.1)
        add_round_rect(s, x, sy, bw, bh, C_CARD, C_BORDER)
        add_rect(s, x, sy, bw, Inches(0.08), c)
        add_circle(s, x+bw/2, sy+Inches(0.4), Inches(0.25), c)
        add_tb(s, x+bw/2-Inches(0.1), sy+Inches(0.28), Inches(0.2), Inches(0.22),
               no, fs=10, color=C_WHITE, bold=True, align=PP_ALIGN.CENTER)
        add_tb(s, x+Inches(0.1), sy+Inches(0.75), bw-Inches(0.2), Inches(0.3),
               t, fs=11, color=C_DARK, bold=True, align=PP_ALIGN.CENTER)
        add_tb(s, x+Inches(0.1), sy+Inches(1.0), bw-Inches(0.2), Inches(0.4),
               d, fs=8.5, color=C_LIGHT, align=PP_ALIGN.CENTER)
        if i<5:
            a = s.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW,
                x+bw-Inches(0.05), sy+bh/2-Inches(0.08), Inches(0.25), Inches(0.16))
            a.fill.solid(); a.fill.fore_color.rgb = C_BORDER; a.line.fill.background()
    # 字段加权
    add_tb(s, Inches(0.6), Inches(3.25), Inches(6), Inches(0.3),
           "字段加权 embedding（语义重要性排序）", fs=12, color=C_DARK, bold=True)
    for i,(f,w,c) in enumerate([("职位名","×3",C_DECO1),("技能","×2",C_ACCENT),
                                 ("岗位描述","×1",C_DECO3),("公司+城市","×1",C_LIGHT)]):
        x = Inches(0.6 + i*1.5)
        add_round_rect(s, x, Inches(3.6), Inches(1.3), Inches(0.45), c)
        add_tb(s, x, Inches(3.65), Inches(1.3), Inches(0.35),
               f"{f} {w}", fs=10, color=C_WHITE, bold=True, align=PP_ALIGN.CENTER)
    # 三层防护
    add_tb(s, Inches(6.8), Inches(3.25), Inches(6), Inches(0.3),
           "抗幻觉三层防护", fs=12, color=C_DARK, bold=True)
    guards = [("第一层","拒识范围检查","无关问题直接拒绝"),
              ("第二层","Prompt约束","只基于数据+必须引用编号"),
              ("第三层","后检测","编造/未引用→追加⚠️")]
    for i,(ly,t,d) in enumerate(guards):
        y = Inches(3.6 + i*0.36)
        add_tb(s, Inches(6.8), y, Inches(0.8), Inches(0.3),
               ly, fs=8.5, color=C_PRIMARY_LT, bold=True)
        add_tb(s, Inches(7.6), y, Inches(2.0), Inches(0.3),
               t, fs=9, color=C_DARK, bold=True)
        add_tb(s, Inches(9.6), y, Inches(3.0), Inches(0.3),
               d, fs=9, color=C_LIGHT)
    # v2.0增强
    enhs = [
        ("🔄","多轮上下文",
         "multi_turn_query拼接最近N轮历史\n"
         "指代消解(它/那个)\n"
         "RAG_MULTI_TURN_HISTORY=3 · 失败降级"),
        ("🎭","HyDE查询重写",
         "LLM生成150-300字假设文档\n"
         "关键词丰富提升召回率5-15%\n"
         "RAG_HYDE_ENABLED开关(默认关)"),
        ("⚙️","Prompt配置化",
         "6套模板(vision/rag/no_rag/hyde/agent/recommend)\n"
         "get_prompt()变量填充\n"
         "改prompt无需改业务代码"),
    ]
    for i,(ic,t,d) in enumerate(enhs):
        x = Inches(0.6 + i*4.15); y = Inches(4.7)
        add_round_rect(s, x, y, Inches(3.8), Inches(1.5), C_CARD, C_BORDER)
        add_tb(s, x+Inches(0.2), y+Inches(0.1), Inches(0.4), Inches(0.4),
               ic, fs=20, fn="Segoe UI Emoji")
        add_tb(s, x+Inches(0.7), y+Inches(0.15), Inches(2.8), Inches(0.3),
               t, fs=12, color=C_DARK, bold=True)
        add_tb(s, x+Inches(0.2), y+Inches(0.55), Inches(3.4), Inches(0.9),
               d, fs=9, color=C_LIGHT)
    add_round_rect(s, Inches(0.6), Inches(6.35), Inches(12.1), Inches(0.45), C_TAG_BG)
    add_tb(s, Inches(0.9), Inches(6.4), Inches(11.5), Inches(0.35),
           "降级容错：HyDE失败→原query  ·  Reranker未安装→纯向量召回  ·  流式空chunk→跳过  ·  强约束：AI只基于检索数据回答",
           fs=9, color=C_BODY)

# ===== 06 Agent =====
def add_agent(prs, pn):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s); add_header(s, "Agent Function Calling 模式", pn)
    # 左侧流程
    add_tb(s, Inches(0.6), Inches(1.4), Inches(5.5), Inches(0.35),
           "ReAct 迭代流程", fs=15, color=C_DARK, bold=True)
    flow = [("用户提问","自然语言问题\n如'对比北京上海薪资'",C_DECO4),
            ("LLM思考","判断是否调用工具\n选择工具+生成参数",C_DECO1),
            ("调用工具","执行search/count/salary",C_ACCENT),
            ("观察结果","工具返回结构化数据",C_DECO3),
            ("继续推理","更多工具? 或最终答案?",C_PRIMARY_LT),
            ("最终回答","基于工具结果精准回答",C_DARK)]
    for i,(t,d,c) in enumerate(flow):
        y = Inches(1.85 + i*0.7)
        add_round_rect(s, Inches(0.8), y, Inches(1.8), Inches(0.5), c)
        add_tb(s, Inches(0.8), y+Inches(0.08), Inches(1.8), Inches(0.35),
               t, fs=9.5, color=C_WHITE, bold=True, align=PP_ALIGN.CENTER)
        add_tb(s, Inches(2.8), y+Inches(0.05), Inches(3.2), Inches(0.4),
               d, fs=9, color=C_BODY)
        if i<5:
            a = s.shapes.add_shape(MSO_SHAPE.DOWN_ARROW,
                Inches(1.55), y+Inches(0.52), Inches(0.2), Inches(0.16))
            a.fill.solid(); a.fill.fore_color.rgb = C_BORDER; a.line.fill.background()
    # 右侧工具
    add_tb(s, Inches(6.5), Inches(1.4), Inches(6), Inches(0.35),
           "内置工具注册表（TOOLS字典）", fs=15, color=C_DARK, bold=True)
    tools = [
        ("🔍 search_jobs","多条件检索岗位",
         "keyword/city/job_type/edu/skill/salary_min/max/limit", C_DECO1),
        ("📊 count_jobs","统计岗位数量",
         "group_by: city/platform/job_type/education", C_DECO3),
        ("💰 salary_stats","薪资分布统计",
         "group_by: city/job_type · 返回平均薪资上下限", C_ACCENT),
    ]
    for i,(n,f,p,c) in enumerate(tools):
        y = Inches(1.85 + i*0.75)
        add_round_rect(s, Inches(6.5), y, Inches(6.1), Inches(0.65), C_CARD, C_BORDER)
        add_rect(s, Inches(6.5), y, Inches(0.08), Inches(0.65), c)
        add_tb(s, Inches(6.7), y+Inches(0.05), Inches(2.3), Inches(0.28),
               n, fs=9.5, color=c, bold=True)
        add_tb(s, Inches(9.0), y+Inches(0.05), Inches(3.5), Inches(0.28),
               f, fs=9, color=C_DARK)
        add_tb(s, Inches(6.7), y+Inches(0.33), Inches(5.7), Inches(0.28),
               p, fs=8, color=C_LIGHT)
    # 机制
    mechs = [("迭代上限","AGENT_MAX_ITER=5\n强制给最终答案"),
             ("JSON解析","三层兜底\n代码块/正则/整段"),
             ("降级机制","非JSON输出\n直接当最终答案"),
             ("扩展方式","TOOLS加一行\n自动暴露API")]
    for i,(t,d) in enumerate(mechs):
        x = Inches(6.5 + i*1.55); y = Inches(4.3)
        add_round_rect(s, x, y, Inches(1.4), Inches(1.15), C_TAG_BG)
        add_tb(s, x, y+Inches(0.1), Inches(1.4), Inches(0.25),
               t, fs=9, color=C_PRIMARY_LT, bold=True, align=PP_ALIGN.CENTER)
        add_tb(s, x+Inches(0.08), y+Inches(0.4), Inches(1.25), Inches(0.7),
               d, fs=7.5, color=C_BODY, align=PP_ALIGN.CENTER)
    # RAG vs Agent
    add_round_rect(s, Inches(0.6), Inches(5.65), Inches(12.1), Inches(1.15), C_CARD, C_BORDER)
    add_tb(s, Inches(0.9), Inches(5.72), Inches(3.5), Inches(0.3),
           "RAG模式 vs Agent模式 适用场景对比", fs=11, color=C_DARK, bold=True)
    comps = [
        ("RAG模式","单次检索+LLM回答","岗位查询、技能询问等简单直接问题",C_DECO1),
        ("Agent模式","多轮工具调用+综合推理","统计对比、条件筛选等复杂分析问题",C_ACCENT),
    ]
    for i,(mode,f,sc,c) in enumerate(comps):
        y = Inches(6.1 + i*0.45)
        add_round_rect(s, Inches(0.9), y, Inches(1.0), Inches(0.35), c)
        add_tb(s, Inches(0.9), y+Inches(0.03), Inches(1.0), Inches(0.3),
               mode, fs=9, color=C_WHITE, bold=True, align=PP_ALIGN.CENTER)
        add_tb(s, Inches(2.0), y+Inches(0.03), Inches(2.8), Inches(0.3),
               f, fs=9, color=C_DARK, bold=True)
        add_tb(s, Inches(4.9), y+Inches(0.03), Inches(7.5), Inches(0.3),
               sc, fs=9, color=C_LIGHT)

# ===== 07 技术难点与工程规范 =====
def add_tech_challenges(prs, pn):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s); add_header(s, "六大技术难点攻坚", pn)
    chs = [
        ("🔤","字体反爬破解",
         "实习僧woff动态字体加密\nfontTools解析cmap映射\n98字符还原+详情页重建", C_RED_TX),
        ("⚡","Windows线程兼容",
         "API调用在子线程执行\nSelectorEventLoop不支持子进程\nProactorEventLoop双保险修复", C_DECO1),
        ("🛡️","反检测四层策略",
         "持久化+Stealth+行为+节奏\n4套设备画像+贝塞尔鼠标\nCookie池+断点续爬", C_DECO4),
        ("🔌","BOSS登录态稳定",
         "set_user_data_path不稳定\n无条件加载cookie文件\nexpiry兼容+域名过滤", C_ACCENT),
        ("🧠","RAG召回率优化",
         "字段加权embedding\nHyDE假设文档重写\n多轮上下文指代消解", C_DECO3),
        ("📊","异构字段标准化",
         "6平台薪资/学历/经验格式各异\nparse_salary统一换算月薪\nnormalize标准化归一化", C_DARK),
    ]
    for i,(ic,t,d,c) in enumerate(chs):
        col,row = i%3, i//3
        x = Inches(0.5 + col*4.2); y = Inches(1.4 + row*2.85)
        add_round_rect(s, x, y, Inches(3.9), Inches(2.6), C_CARD, C_BORDER)
        add_rect(s, x, y, Inches(3.9), Inches(0.08), c)
        add_tb(s, x, y+Inches(0.25), Inches(3.9), Inches(0.5),
               ic, fs=28, align=PP_ALIGN.CENTER, fn="Segoe UI Emoji")
        add_tb(s, x+Inches(0.2), y+Inches(0.85), Inches(3.5), Inches(0.35),
               t, fs=14, color=C_DARK, bold=True, align=PP_ALIGN.CENTER)
        add_rect(s, x+Inches(0.5), y+Inches(1.3), Inches(2.9), Pt(0.8), C_BORDER)
        add_tb(s, x+Inches(0.3), y+Inches(1.5), Inches(3.3), Inches(0.9),
               d, fs=10, color=C_LIGHT, align=PP_ALIGN.CENTER)

def add_engineer_rules(prs, pn):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s); add_header(s, "工程规范：异常体系 · 日志 · 安全约束", pn)
    # 异常
    add_round_rect(s, Inches(0.6), Inches(1.4), Inches(6.0), Inches(2.8), C_CARD, C_BORDER)
    add_rect(s, Inches(0.6), Inches(1.4), Inches(0.12), Inches(2.8), C_DECO1)
    add_tb(s, Inches(1.0), Inches(1.5), Inches(5.4), Inches(0.35),
           "⚠️ ExceptionFactory 异常体系", fs=14, color=C_DECO1, bold=True)
    exs = [
        "12个业务异常类: Auth/Permission/BadRequest/NotFound/Crawl/Model等",
        "统一错误格式: code+error_code+message+trace_id+details+timestamp",
        "25+语义化方法: unauthorized/not_found/crawl_failed/model_rate_limited",
        "第三方适配器: 自动识别httpx/playwright/sqlalchemy/chromadb",
    ]
    for i,e in enumerate(exs):
        add_tb(s, Inches(1.1), Inches(1.95+i*0.42), Inches(5.3), Inches(0.38),
               f"▸ {e}", fs=9.5, color=C_BODY)
    # 日志
    add_round_rect(s, Inches(6.9), Inches(1.4), Inches(5.8), Inches(2.8), C_CARD, C_BORDER)
    add_rect(s, Inches(6.9), Inches(1.4), Inches(0.12), Inches(2.8), C_DECO3)
    add_tb(s, Inches(7.3), Inches(1.5), Inches(5.2), Inches(0.35),
           "📊 日志双写系统", fs=14, color=C_DECO3, bold=True)
    logs = [
        "文件+MySQL双写：文本grep+结构化过滤分页",
        "TimedRotatingFileHandler按midnight轮转，不自动删除",
        "隔夜重启自动归档(_archive_overnight_log)",
        "8维度查询：op_type/user/level/date/分页",
        "第三方库噪音静默(apscheduler/passlib/httpx等)",
    ]
    for i,l in enumerate(logs):
        add_tb(s, Inches(7.4), Inches(1.95+i*0.4), Inches(5.1), Inches(0.35),
               f"▸ {l}", fs=9, color=C_BODY)
    # 安全
    add_round_rect(s, Inches(0.6), Inches(4.45), Inches(12.1), Inches(2.4), C_CARD, C_BORDER)
    add_rect(s, Inches(0.6), Inches(4.45), Inches(0.12), Inches(2.4), C_RED_TX)
    add_tb(s, Inches(1.0), Inches(4.55), Inches(11), Inches(0.35),
           "🔒 安全约束与防御", fs=14, color=C_RED_TX, bold=True)
    secs = [
        ("密码安全","bcrypt+截断72字节","JWT认证","7天有效期Token"),
        ("三层权限","菜单v-if+路由beforeEach+接口Depends","数据隔离","用户自己的会话/文件"),
        ("文件安全","UUID重命名+MIME双重校验+大小限制","SQL注入","ORM参数化查询"),
        ("路径穿越","不用original_name当路径，UUID存储","敏感信息",".env/chroma/uploads/.gitignore"),
        ("删除联动","删岗位→清向量库;删用户→级联会话/消息/文件","图片校验","扩展名+MIME+流式大小检测"),
    ]
    for i,row in enumerate(secs):
        y = Inches(4.98 + i*0.36)
        for j in range(0,4,2):
            x = Inches(1.0 + (j//2)*5.8)
            add_tb(s, x, y, Inches(1.2), Inches(0.3),
                   row[j], fs=9, color=C_RED_TX, bold=True)
            add_tb(s, x+Inches(1.2), y, Inches(4.2), Inches(0.3),
                   row[j+1], fs=9, color=C_BODY)

# ===== 08 验收演示与总结 =====
def add_demo_path(prs, pn):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s); add_header(s, "验收演示路径（8步走）", pn)
    steps = [
        ("1","登录系统","admin/普通用户双角色\n权限三层防御验证"),
        ("2","数据总览","Dashboard 6图表\n岗位/薪资/平台/城市"),
        ("3","采集管理","选平台→预热登录(BOSS)\n开始采集→实时进度"),
        ("4","岗位浏览","8维筛选/分页/排序\n技能标签/类型/CSV导出"),
        ("5","智能问答","自然语言提问\n查看RAG检索引用[岗位N]"),
        ("6","Agent模式","切换RAG/Agent开关\n测试工具调用统计对比"),
        ("7","多轮对话","指代消解(它/那个)\n推荐问题自动生成"),
        ("8","日志查询","按操作类型/用户/日期\n审计追踪"),
    ]
    for i,(no,t,d) in enumerate(steps):
        col,row = i%4, i//4
        x = Inches(0.5 + col*3.15); y = Inches(1.5 + row*2.7)
        add_round_rect(s, x, y, Inches(2.9), Inches(2.3), C_CARD, C_BORDER)
        add_circle(s, x+Inches(0.4), y+Inches(0.4), Inches(0.3), C_PRIMARY)
        add_tb(s, x+Inches(0.27), y+Inches(0.28), Inches(0.3), Inches(0.25),
               no, fs=12, color=C_WHITE, bold=True, align=PP_ALIGN.CENTER)
        add_tb(s, x+Inches(0.9), y+Inches(0.25), Inches(1.8), Inches(0.4),
               t, fs=14, color=C_DARK, bold=True)
        add_rect(s, x+Inches(0.3), y+Inches(0.9), Inches(2.3), Pt(1), C_BORDER)
        add_tb(s, x+Inches(0.3), y+Inches(1.1), Inches(2.3), Inches(1.0),
               d, fs=10, color=C_BODY, align=PP_ALIGN.CENTER)

def add_project_stats(prs, pn):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s); add_header(s, "项目规模与 v2.0 新增能力", pn)
    stats = [("87","总文件数","Python+Vue+文档",C_PRIMARY),
             ("15,748","总代码行","后端46%+前端17%+文档37%",C_ACCENT),
             ("6","采集平台","BOSS/智联/51job/牛客/实习僧/猎聘",C_DECO3),
             ("30+","RESTful API","认证/采集/岗位/统计/问答/导出",C_DECO4)]
    for i,(num,lb,ds,c) in enumerate(stats):
        x = Inches(0.6 + i*3.15); y = Inches(1.4)
        add_round_rect(s, x, y, Inches(2.9), Inches(1.8), C_CARD, C_BORDER)
        add_rect(s, x, y, Inches(2.9), Inches(0.08), c)
        add_tb(s, x, y+Inches(0.25), Inches(2.9), Inches(0.7),
               num, fs=36, color=c, bold=True, align=PP_ALIGN.CENTER, fn="Arial")
        add_tb(s, x, y+Inches(1.0), Inches(2.9), Inches(0.3),
               lb, fs=13, color=C_DARK, bold=True, align=PP_ALIGN.CENTER)
        add_tb(s, x, y+Inches(1.3), Inches(2.9), Inches(0.3),
               ds, fs=9, color=C_LIGHT, align=PP_ALIGN.CENTER)
    # v2.0新增
    add_tb(s, Inches(0.6), Inches(3.45), Inches(12), Inches(0.35),
           "v2.0 新增核心能力（6项）", fs=14, color=C_DARK, bold=True)
    v2 = [("Prompt配置化","6套模板\n改prompt不改代码",C_DECO1),
          ("多轮上下文","N轮历史拼接\n指代消解",C_ACCENT),
          ("HyDE重写","假设文档embedding\n召回率+5~15%",C_DECO3),
          ("Agent模式","ReAct+工具调用\n复杂问题精准回答",C_DECO4),
          ("字体反爬","98字符映射\n实习僧薪资还原",C_RED_TX),
          ("Windows兼容","ProactorEventLoop\n双保险修复",C_DARK)]
    for i,(t,d,c) in enumerate(v2):
        x = Inches(0.6 + i*2.08); y = Inches(3.9)
        add_round_rect(s, x, y, Inches(1.9), Inches(1.0), C_TAG_BG)
        add_rect(s, x, y, Inches(1.9), Inches(0.06), c)
        add_tb(s, x, y+Inches(0.15), Inches(1.9), Inches(0.3),
               t, fs=10, color=c, bold=True, align=PP_ALIGN.CENTER)
        add_tb(s, x+Inches(0.1), y+Inches(0.5), Inches(1.7), Inches(0.45),
               d, fs=8.5, color=C_BODY, align=PP_ALIGN.CENTER)
    # 代码分布
    add_tb(s, Inches(0.6), Inches(5.15), Inches(12), Inches(0.35),
           "代码分布（后端/前端/文档）", fs=14, color=C_DARK, bold=True)
    dist = [("后端Python",7261,C_DECO1),("前端Vue/JS",2640,C_ACCENT),("文档",5847,C_DECO3)]
    total = 15748
    bx, by, bw, bh = Inches(0.6), Inches(5.6), Inches(12.1), Inches(0.45)
    cx = bx
    for name,lines,c in dist:
        w = Inches(12.1 * lines/total)
        add_rect(s, cx, by, w, bh, c)
        add_tb(s, cx, by+Inches(0.08), w, Inches(0.3),
               f"{name} {lines/total*100:.0f}%", fs=10, color=C_WHITE, bold=True, align=PP_ALIGN.CENTER)
        cx += w
    add_tb(s, Inches(0.6), Inches(6.2), Inches(12), Inches(0.4),
           "爬虫模块占后端31%(最大) · services/占后端60% · RAG+Agent为v2.0新增核心 · 13份中文文档 · 163页AI学习记录",
           fs=10, color=C_LIGHT)

def add_highlights(prs, pn):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s); add_header(s, "八大技术亮点", pn)
    hs = [
        ("🔥","6平台爬虫统一架构","PlaywrightCrawler基类+子类扩展\n新增平台只需注册一行", C_ACCENT),
        ("🛡️","反检测四层策略","持久化+Stealth+行为+节奏控制\n绕过bot检测+4套设备画像", C_DECO1),
        ("🔍","RAG两阶段检索","向量召回Top-20+rerank精排\n字段加权+抗幻觉三层防护", C_DECO4),
        ("🤖","Agent Function Calling","ReAct迭代+工具注册表\nJSON三层兜底+死循环防护", C_DECO3),
        ("🔤","字体反爬破解","fontTools动态woff映射\n私有区检测+98字符还原", C_RED_TX),
        ("⚡","Windows线程兼容","ProactorEventLoop双保险\n子线程/路由层/全局策略统一修复", C_DARK),
        ("🔌","Provider抽象层","LLM切换零改动\n新增模型只需注册provider", C_DECO2),
        ("📝","工程规范完善","ExceptionFactory+日志双写\nPrompt配置化+前端三层权限", C_PRIMARY_LT),
    ]
    for i,(ic,t,d,c) in enumerate(hs):
        col,row = i%4, i//4
        x = Inches(0.5 + col*3.15); y = Inches(1.5 + row*2.8)
        add_round_rect(s, x, y, Inches(2.9), Inches(2.5), C_CARD, C_BORDER)
        add_rect(s, x, y, Inches(2.9), Inches(0.08), c)
        add_tb(s, x, y+Inches(0.3), Inches(2.9), Inches(0.5),
               ic, fs=28, align=PP_ALIGN.CENTER, fn="Segoe UI Emoji")
        add_tb(s, x+Inches(0.15), y+Inches(1.0), Inches(2.6), Inches(0.4),
               t, fs=13, color=C_DARK, bold=True, align=PP_ALIGN.CENTER)
        add_tb(s, x+Inches(0.2), y+Inches(1.5), Inches(2.5), Inches(0.8),
               d, fs=10, color=C_LIGHT, align=PP_ALIGN.CENTER)

# ===== 结束页 =====
def add_thanks(prs):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    add_page_bg(s, C_PRIMARY)
    add_circle(s, Inches(1.0), Inches(1.0), Inches(2.0), C_PRIMARY_LT)
    add_circle(s, Inches(12.0), Inches(6.5), Inches(2.5), RGBColor(0x22,0x4D,0x82))
    add_circle(s, Inches(11.0), Inches(1.5), Inches(1.0), C_ACCENT)
    add_circle(s, Inches(2.0), Inches(6.0), Inches(0.6), C_ACCENT2)
    add_rect(s, Inches(5.2), Inches(3.4), Inches(3.0), Pt(3), C_ACCENT)
    add_tb(s, Inches(1.0), Inches(2.5), Inches(11.3), Inches(1.2),
           "感谢聆听", fs=56, color=C_WHITE, bold=True, align=PP_ALIGN.CENTER)
    add_tb(s, Inches(1.0), Inches(3.8), Inches(11.3), Inches(0.6),
           "AI 岗位智能分析系统 v2.1.0", fs=20, color=RGBColor(0xB0,0xC4,0xDE), align=PP_ALIGN.CENTER)
    add_tb(s, Inches(1.0), Inches(4.8), Inches(11.3), Inches(0.5),
           "6平台爬虫 · RAG智能检索 · Agent对话 · 字体反爬 · 多轮上下文 · HyDE重写",
           fs=14, color=RGBColor(0x8A,0xA8,0xCC), align=PP_ALIGN.CENTER)
    add_tb(s, Inches(1.0), Inches(5.6), Inches(11.3), Inches(0.5),
           "欢迎提问与交流", fs=18, color=RGBColor(0x8A,0xA8,0xCC), align=PP_ALIGN.CENTER)

# ===== 主函数 =====
def main():
    prs = Presentation()
    prs.slide_width = SLIDE_W
    prs.slide_height = SLIDE_H

    # 封面+目录
    add_cover(prs)                           # 1
    add_toc(prs)                             # 2

    # 01 项目概述与需求分析 (4页)
    add_section(prs, "01", "项目概述与需求分析", "项目背景·痛点解决·v2.0演进·目标用户", 3)
    add_background(prs, 4)                   # 4
    add_v2_evolution(prs, 5)                 # 5
    add_target_users(prs, 6)                 # 6

    # 02 功能模块与技术栈 (3页)
    add_section(prs, "02", "功能模块与技术栈", "10大模块·20+功能点·技术选型理由", 7)
    add_feature_modules(prs, 8)              # 8
    add_tech_stack(prs, 9)                   # 9

    # 03 系统架构设计 (4页)
    add_section(prs, "03", "系统架构设计", "分层架构·请求管道·数据库·接口清单", 10)
    add_architecture(prs, 11)                # 11
    add_database(prs, 12)                    # 12
    add_api_list(prs, 13)                    # 13

    # 04 6平台智能爬虫 (5页)
    add_section(prs, "04", "6平台智能爬虫", "平台定制化·反检测四层·字体反爬·清洗", 14)
    add_crawler_platforms(prs, 15)           # 15 ★平台定制化★
    add_nowcoder_detail(prs, 16)             # 16 ★牛客网管道解析详情★
    add_anti_detect(prs, 17)                 # 17
    add_font_crawl(prs, 18)                  # 18

    # 05 RAG (2页)
    add_section(prs, "05", "RAG两阶段检索增强", "字段加权·向量召回·HyDE·多轮上下文", 19)
    add_rag_flow(prs, 20)                    # 20

    # 06 Agent (2页)
    add_section(prs, "06", "Agent Function Calling", "ReAct迭代·工具注册·模式对比", 21)
    add_agent(prs, 22)                       # 22

    # 07 技术难点与工程规范 (3页)
    add_section(prs, "07", "技术难点与工程规范", "难点攻坚·异常体系·日志·安全", 23)
    add_tech_challenges(prs, 24)             # 24
    add_engineer_rules(prs, 25)              # 25

    # 08 验收演示与总结 (5页)
    add_section(prs, "08", "验收演示与总结", "演示路径·项目规模·八大技术亮点", 26)
    add_demo_path(prs, 27)                   # 27
    add_project_stats(prs, 28)               # 28
    add_highlights(prs, 29)                  # 29
    add_thanks(prs)                          # 30

    output_path = r"E:\job-analysis-system\项目验收演示.pptx"
    prs.save(output_path)
    print(f"✅ PPT生成成功: {output_path}")
    print(f"   共 {len(prs.slides)} 页")

if __name__ == "__main__":
    main()
