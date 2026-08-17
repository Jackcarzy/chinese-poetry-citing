from __future__ import annotations

import csv
import base64
import gzip
import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path


ROOT = Path(r"C:\Users\zjuja\OneDrive\桌面\中国古诗词引用环_项目")
LIB = ROOT / "数据库"
DATA_DIR = ROOT / "数据与审核" / "data"
META_DIR = ROOT / "来源与缓存" / "元数据"
CORPORA_DIR = ROOT / "来源与缓存" / "corpora"
REVIEW_DIR = ROOT / "数据与审核"
DEBUG_OUT_DIR = Path(r"C:\Users\zjuja\AppData\Local\Temp\claude\C--Users-zjuja-OneDrive---------------\df46a578-6730-4e30-812d-7a980b8777fa\scratchpad")
OUT = ROOT / "网站" / "index.html"

sys.path.insert(0, str(ROOT / "来源与缓存" / "vendor"))
from opencc import OpenCC  # type: ignore  # noqa: E402

converter = OpenCC("t2s")
DATE_OVERRIDES = {
    "source-work:2acf2490acad1e31ba": {
        "year_start": 355, "year_end": 428, "plot_year": 400,
        "date_label": "约东晋末至南朝宋（按范泰生年范围估计）", "dynasty": "南北朝",
    },
}


def simplify(value: str | None) -> str:
    return converter.convert(value or "").strip()


def shorten_source(value: str | None, limit: int = 120) -> str:
    text = re.sub(r"\s+", "", simplify(value))
    text = re.sub(
        r"^(?:(?:先秦|战国(?:楚)?|秦|汉|西汉|东汉|三国(?:魏|蜀|吴)?|晋|西晋|东晋|南朝(?:宋|齐|梁|陈)?|北周|隋|唐|五代|宋|元|明|清))?"
        r"[\u4e00-\u9fff]{2,6}《[^》]+》(?:诗|词|赋|序|文)?(?:之一|之[一二三四五六七八九十]+)?(?:载|曰)?[：:]?[“\"]?",
        "",
        text,
    )
    text = re.sub(r"^《[^》]+》(?:卷[一二三四五六七八九十百千0-9]+)?(?:载|曰)?[：:]?[“\"]?", "", text)
    # 一条典源常串联多个出处；右栏只展示第一段被引原文，避免把后续校证一并铺开。
    first_quote_end = text.find("”")
    if first_quote_end >= 0:
        text = text[:first_quote_end]
    text = text.replace("“", "").replace("”", "").strip("\"")
    if len(text) <= limit:
        return text
    sentences = re.split(r"(?<=[。！？])", text)
    kept = ""
    for sentence in sentences:
        if not sentence:
            continue
        if kept and len(kept) + len(sentence) > limit:
            break
        kept += sentence
        if len(kept) >= limit * 0.55:
            break
    if kept and len(kept) <= limit:
        return kept
    return text[:limit].rstrip("，；：") + "……"

with (DATA_DIR / "date_estimates.csv").open(encoding="utf-8-sig", newline="") as handle:
    dating = {row["work_id"]: row for row in csv.DictReader(handle)}

intro_path = META_DIR / "encyclopedia_book_intros.json"
book_intro_data = json.loads(intro_path.read_text(encoding="utf-8")) if intro_path.exists() else {}
baidu_intro_path = META_DIR / "baidu_source_intros.json"
baidu_intro_data = json.loads(baidu_intro_path.read_text(encoding="utf-8")) if baidu_intro_path.exists() else {}
author_bio_path = META_DIR / "author_bios.json"
author_bio_data = json.loads(author_bio_path.read_text(encoding="utf-8")) if author_bio_path.exists() else {}
wiki_bio_path = META_DIR / "author_bios_wikipedia.json"
wiki_bio_data = json.loads(wiki_bio_path.read_text(encoding="utf-8")) if wiki_bio_path.exists() else {}


def extract_lifespan(value: str | None) -> tuple[int, int] | None:
    text = simplify(value).replace("－", "—").replace("–", "—").replace("―", "—")
    match = re.search(
        r"(?<!\d)(前)?(\d{2,4})\s*年?\s*[—~～-]\s*(?:约)?(前)?(\d{2,4})\s*年?",
        text,
    )
    if not match:
        return None
    start = -int(match.group(2)) if match.group(1) else int(match.group(2))
    end = -int(match.group(4)) if match.group(3) else int(match.group(4))
    if start > end or end - start > 130:
        return None
    return start, end


# 先采用本地百科简介、宋词作者资料和导入时已有的“作者生卒年代理”；
# 少数高频唐代诗人的百科简介没有数字年份，单列通行生卒年补足。
AUTHOR_LIFESPANS: dict[str, tuple[int, int]] = {}
for name, metadata in wiki_bio_data.items():
    lifespan = extract_lifespan(metadata.get("intro", ""))
    if lifespan:
        AUTHOR_LIFESPANS[simplify(name)] = lifespan

song_author_path = CORPORA_DIR / "chinese-poetry" / "宋词" / "author.song.json"
if song_author_path.exists():
    for metadata in json.loads(song_author_path.read_text(encoding="utf-8")):
        lifespan = extract_lifespan(metadata.get("description", ""))
        if lifespan:
            AUTHOR_LIFESPANS[simplify(metadata.get("name", ""))] = lifespan

context_groups_path = DATA_DIR / "context_author_groups.csv"
if context_groups_path.exists():
    with context_groups_path.open(encoding="utf-8-sig", newline="") as handle:
        for metadata in csv.DictReader(handle):
            if simplify(metadata.get("dating_method")) != "作者生卒年代理":
                continue
            AUTHOR_LIFESPANS[simplify(metadata.get("author"))] = (
                int(metadata["year_start"]), int(metadata["year_end"]),
            )

AUTHOR_LIFESPANS.update({
    "李白": (701, 762), "白居易": (772, 846), "李商隐": (813, 858),
    "钱起": (722, 780), "刘长卿": (726, 789), "许浑": (791, 858),
    "骆宾王": (619, 687), "权德舆": (759, 818), "温庭筠": (812, 866),
    "高适": (704, 765), "韩愈": (768, 824), "陈子昂": (661, 702),
    "李端": (743, 782), "韩偓": (842, 923), "韦应物": (737, 792),
    "韦庄": (836, 910), "柳宗元": (773, 819), "宋之问": (656, 712),
    "皇甫冉": (717, 771), "张祜": (785, 852), "皎然": (720, 803),
    "顾况": (727, 816), "王昌龄": (698, 757), "贾岛": (779, 843),
    "韩翃": (719, 788), "司空曙": (720, 790), "李颀": (690, 751),
    "王建": (768, 835), "崔颢": (704, 754), "张籍": (766, 830),
    "杜审言": (645, 708), "薛逢": (806, 876), "王湾": (693, 751),
    "王翰": (687, 726), "贺知章": (659, 744), "韩驹": (1080, 1135),
    "孔平仲": (1044, 1111), "郭应祥": (1158, 1226),
})


def narrow_to_author_lifespan(
    work_id: str, author: str | None, year_start: int, year_end: int,
    plot_year: int, date_label: str,
) -> tuple[int, int, int, str]:
    display_author = simplify(author)
    lifespan = AUTHOR_LIFESPANS.get(display_author)
    if not lifespan:
        return year_start, year_end, plot_year, date_label
    life_start, life_end = lifespan
    narrowed_start, narrowed_end = max(year_start, life_start), min(year_end, life_end)
    if narrowed_start > narrowed_end or (narrowed_start, narrowed_end) == (year_start, year_end):
        return year_start, year_end, plot_year, date_label
    # 仅当作者生卒年确实让区间变窄时才改写；原本更精确的逐首系年保持不动。
    span = max(1, narrowed_end - narrowed_start + 1)
    plot_year = narrowed_start + int(hashlib.sha1(work_id.encode()).hexdigest()[:8], 16) % span
    date_label = f"约{narrowed_start}—{narrowed_end}年（按{display_author}生卒年缩小）"
    return narrowed_start, narrowed_end, plot_year, date_label

WORK_INTRO_OVERRIDES = {
    "侠客行": {
        "intro": "《侠客行》是唐代诗人李白创作的一首五言古诗，约作于唐玄宗天宝三载（744年）游齐州时。全诗借战国侠士的事迹歌颂重诺轻生、功成身退的侠义精神。",
        "source": "百度百科TA说与古文岛",
        "source_url": "https://m.gushiwen.cn/shiwenv_ba8834731905.aspx",
    },
    "答侯少府": {
        "intro": "《答侯少府》是唐代诗人高适于天宝十载（751年）春，在北使清夷军归来途中创作的一首五言古诗。",
        "source": "百度百科",
        "source_url": "https://baike.baidu.com/item/%E7%AD%94%E4%BE%AF%E5%B0%91%E5%BA%9C/10071690",
    },
    "道一大尹存之学士庭美学士简于圣明自致霄汉皆与舍弟昔年还往牧支离穷悴窃于一麾书美歌诗兼自言志因成长句四韵呈上三君子": {
        "intro": "《道一大尹存之学士庭美学士简于圣明自致霄汉皆与舍弟昔年还往牧支离穷悴窃于一麾书美歌诗兼自言志因成长句四韵呈上三君子》是唐代诗人杜牧所作的一首七言律诗。",
        "source": "百度百科",
        "source_url": "",
    },
    "道一大尹存之庭美二学士简于圣明自致霄汉皆与舍弟昔年还往牧支离穷悴窃于一麾书美歌诗兼自言志因成长句四韵呈上三君子": {
        "display_title": "道一大尹存之学士庭美学士简于圣明自致霄汉皆与舍弟昔年还往牧支离穷悴窃于一麾书美歌诗兼自言志因成长句四韵呈上三君子",
        "intro": "《道一大尹存之学士庭美学士简于圣明自致霄汉皆与舍弟昔年还往牧支离穷悴窃于一麾书美歌诗兼自言志因成长句四韵呈上三君子》是唐代诗人杜牧所作的一首七言律诗。",
        "source": "百度百科",
        "source_url": "",
    },
}

db = sqlite3.connect(LIB / "tang300_citation_library.sqlite")
db.row_factory = sqlite3.Row

poem_rows = db.execute("""
SELECT DISTINCT w.work_id,w.title,p.canonical_name author,w.anthology_section,w.dynasty FROM work w
LEFT JOIN person p ON p.person_id=w.author_person_id
JOIN intertext_edge e ON e.citing_work_id=w.work_id
WHERE e.confidence>0.9 ORDER BY w.anthology_sequence
""").fetchall()
book_rows = db.execute("""
SELECT DISTINCT w.work_id,w.title,COALESCE(p.canonical_name,'') author,w.dynasty,w.work_type
FROM work w
LEFT JOIN person p ON p.person_id=w.author_person_id
JOIN intertext_edge e ON e.cited_work_id=w.work_id
WHERE e.confidence>0.9 ORDER BY w.title
""").fetchall()

database_dates = {
    row["work_id"]: row
    for row in db.execute("""
        SELECT work_id,year_start,year_end,date_label,dating_method
        FROM date_assertion
        WHERE year_start IS NOT NULL AND year_end IS NOT NULL
        ORDER BY CASE
          WHEN dating_method IN ('作品年谱与百科资料系年','CNKGraph诗文库题名作者精确匹配') THEN 0
          WHEN dating_method IN ('朝代范围代理','作者生卒年代理') THEN 2
          ELSE 1 END DESC,
          (year_end-year_start) DESC,rowid
    """)
}


DYNASTY_YEAR_RANGE = {
    "周": (-1046, -256), "秦": (-221, -207), "汉": (-202, 220), "三国": (220, 280),
    "晋": (265, 420), "南北朝": (420, 589), "隋": (581, 618), "唐": (618, 907),
    "五代十国": (907, 979), "宋": (960, 1279), "元": (1271, 1368),
}


def exact_node(row: sqlite3.Row, kind: str) -> dict:
    if row["work_id"] in dating:
        date = dating[row["work_id"]]
        year_start = int(date["year_start"])
        year_end = int(date["year_end"])
        plot_year = int(date["plot_year"])
        date_label = date["date_label"]
    elif row["work_id"] in database_dates:
        date = database_dates[row["work_id"]]
        year_start = int(date["year_start"])
        year_end = int(date["year_end"])
        span = max(1, year_end - year_start + 1)
        plot_year = year_start + int(hashlib.sha1(row["work_id"].encode()).hexdigest()[:8], 16) % span
        date_label = date["date_label"] or f"约{year_start}—{year_end}年"
    else:
        # 既没有逐首系年，也没有 date_assertion 记录（多为新连线但尚未纳入系年研究的作品）；
        # 退化为朝代范围代理，保持可视化不中断，同时保留"待考订"标签供后续审核。
        fallback_range = DYNASTY_YEAR_RANGE.get(simplify(row["dynasty"] or ""), (618, 907))
        year_start, year_end = fallback_range
        span = max(1, year_end - year_start + 1)
        plot_year = year_start + int(hashlib.sha1(row["work_id"].encode()).hexdigest()[:8], 16) % span
        date_label = f"约{simplify(row['dynasty'] or '')}（朝代范围代理，尚无逐首系年）"
    if row["work_id"] in DATE_OVERRIDES:
        override = DATE_OVERRIDES[row["work_id"]]
        year_start = override["year_start"]
        year_end = override["year_end"]
        plot_year = override["plot_year"]
        date_label = override["date_label"]
    if kind in {"poem", "source_poem"}:
        year_start, year_end, plot_year, date_label = narrow_to_author_lifespan(
            row["work_id"], row["author"], year_start, year_end, plot_year, date_label,
        )
    dynasty = simplify(row["dynasty"] or "")
    valid_dynasties = {
        "先秦", "周", "春秋", "春秋战国", "战国", "秦", "秦汉", "汉", "西汉", "东汉",
        "三国", "魏晋", "晋", "西晋", "东晋", "南北朝", "隋", "隋唐", "唐", "五代十国",
        "宋", "元", "明", "清", "年代待考",
    }
    if dynasty not in valid_dynasties:
        label = simplify(date_label)
        label_map = [
            ("战国至魏晋", "战国至魏晋"), ("汉至六朝", "汉至六朝"),
            ("先秦", "先秦"), ("春秋", "春秋战国"), ("战国", "战国"),
            ("西汉", "汉"), ("东汉", "汉"), ("秦汉", "秦汉"), ("汉至", "汉至六朝"),
            ("三国", "三国"), ("西晋", "晋"), ("东晋", "晋"), ("魏晋", "魏晋"),
            ("南朝", "南北朝"), ("六朝", "南北朝"), ("隋唐", "隋唐"),
            ("唐代", "唐"), ("约唐", "唐"), ("宋代", "宋"), ("约宋", "宋"),
            ("元代", "元"), ("约元", "元"), ("明代", "明"), ("约明", "明"),
            ("清代", "清"), ("约清", "清"),
        ]
        dynasty = next((value for key, value in label_map if key in label), "")
        if not dynasty:
            year = plot_year
            if year < -221:
                dynasty = "周" if year < -475 else "战国"
            elif year <= -207:
                dynasty = "秦"
            elif year <= 220:
                dynasty = "汉"
            elif year <= 280:
                dynasty = "三国"
            elif year <= 420:
                dynasty = "晋"
            elif year <= 589:
                dynasty = "南北朝"
            elif year <= 618:
                dynasty = "隋"
            elif year <= 907:
                dynasty = "唐"
            elif year <= 959:
                dynasty = "五代十国"
            elif year <= 1270:
                dynasty = "宋"
            elif year <= 1368:
                dynasty = "元"
            elif year <= 1644:
                dynasty = "明"
            else:
                dynasty = "清"
    if row["work_id"] in DATE_OVERRIDES and DATE_OVERRIDES[row["work_id"]].get("dynasty"):
        dynasty = DATE_OVERRIDES[row["work_id"]]["dynasty"]
    if dynasty in {"三国", "魏晋", "晋", "南北朝"}:
        dynasty = "魏晋南北朝"
    return {
        "id": row["work_id"], "type": kind,
        "title": simplify(date["display_title"] if row["work_id"] in dating else row["title"]),
        "author": simplify(row["author"]) if kind != "book" else "",
        "dynasty": dynasty,
        "yearStart": year_start, "yearEnd": year_end,
        "plotYear": plot_year, "estimatedPlotYear": plot_year, "dateLabel": date_label,
    }


def poem_kind(row: sqlite3.Row) -> str:
    return "poem"


poems = [exact_node(row, poem_kind(row)) for row in poem_rows]
# 本图的统计终点为元朝结束；外圈只保留截至1368年的诗词。
poems = [node for node in poems if node["plotYear"] <= 1368 and node["dynasty"] not in {"明", "清"}]
for node in poems:
    metadata = WORK_INTRO_OVERRIDES.get(node["title"], {})
    if metadata:
        node["title"] = metadata.get("display_title", node["title"])
        node["intro"] = metadata["intro"]
        node["introSource"] = metadata["source"]
        node["introUrl"] = metadata["source_url"]
SOURCE_POEM_AUTHORS = {
    "不能忘情吟": "白居易", "为顾彦先赠妇": "陆机", "九辩": "宋玉", "代白头吟": "鲍照", "夜愁示诸宾": "王僧孺", "悼亡诗": "潘岳",
    "归去来兮辞": "陶渊明", "枯树赋": "庾信", "步出夏门行": "曹操", "河中之水歌": "萧衍",
    "游仙诗": "郭璞", "短歌行": "", "赠五官中郎将": "刘桢", "送元二使安西": "王维", "饮酒": "陶渊明",
    "高唐赋": "宋玉", "登徒子好色赋": "宋玉", "风赋": "宋玉", "秋兴赋": "潘岳",
    "金谷集作诗": "潘岳", "鸾鸟": "范泰",
    # 楚辞：与前面的 BOOK_AUTHORS["楚辞"]（泛指整部总集）不同，这里是拆分到具体篇目后的真实作者。
    "离骚": "屈原", "天问": "屈原", "远游": "屈原", "卜居": "屈原", "渔父": "屈原",
    "东皇太一": "屈原", "云中君": "屈原", "湘君": "屈原", "湘夫人": "屈原", "大司命": "屈原",
    "少司命": "屈原", "东君": "屈原", "河伯": "屈原", "山鬼": "屈原", "国殇": "屈原", "礼魂": "屈原",
    "惜诵": "屈原", "涉江": "屈原", "哀郢": "屈原", "抽思": "屈原", "怀沙": "屈原",
    "思美人": "屈原", "惜往日": "屈原", "橘颂": "屈原", "悲回风": "屈原",
    "招魂": "宋玉", "大招": "景差", "惜誓": "贾谊", "招隐士": "淮南小山", "哀时命": "庄忌",
    # 楚辞后半部分的组诗（七谏/九怀/九叹/九思），逐篇算作独立诗作而非典籍，与前面的
    # 屈原诸篇保持同一处理原则：算作诗，就该在外圈；这里各篇统一挂到组诗的实际作者名下。
    "初放": "东方朔", "沉江": "东方朔", "怨世": "东方朔", "怨思（七谏）": "东方朔",
    "自悲": "东方朔", "哀命": "东方朔", "谬谏": "东方朔",
    "匡机": "王褒", "通路": "王褒", "危俊": "王褒", "昭世": "王褒", "尊嘉": "王褒",
    "蓄英": "王褒", "思忠": "王褒", "陶壅": "王褒", "株昭": "王褒",
    "逢纷": "刘向", "离世": "刘向", "怨思（九叹）": "刘向", "远逝": "刘向", "惜贤": "刘向",
    "忧苦": "刘向", "愍命": "刘向", "思古": "刘向", "远游（九叹）": "刘向",
    "逢尤": "王逸", "怨上": "王逸", "疾世": "王逸", "悯上": "王逸", "遭厄": "王逸",
    "悼乱": "王逸", "伤时": "王逸", "哀岁": "王逸", "守志": "王逸",
}
SOURCE_POEM_TITLES = {
    "不能忘情吟", "为顾彦先赠妇", "九辩", "代白头吟", "夜愁示诸宾", "悼亡诗",
    "步出夏门行", "河中之水歌", "游仙诗", "短歌行", "赠五官中郎将",
    "送元二使安西", "饮酒", "金谷集作诗", "鸾鸟", "八月十五看潮五绝",
    "和子由渑池怀旧", "晚登三山还望京邑", "贫交行",
    "离骚", "天问", "远游", "卜居", "渔父",
    "东皇太一", "云中君", "湘君", "湘夫人", "大司命", "少司命", "东君", "河伯", "山鬼", "国殇", "礼魂",
    "惜诵", "涉江", "哀郢", "抽思", "怀沙", "思美人", "惜往日", "橘颂", "悲回风",
    "招魂", "大招", "惜誓", "招隐士", "哀时命",
    "初放", "沉江", "怨世", "怨思（七谏）", "自悲", "哀命", "谬谏",
    "匡机", "通路", "危俊", "昭世", "尊嘉", "蓄英", "思忠", "陶壅", "株昭",
    "逢纷", "离世", "怨思（九叹）", "远逝", "惜贤", "忧苦", "愍命", "思古", "远游（九叹）",
    "逢尤", "怨上", "疾世", "悯上", "遭厄", "悼乱", "伤时", "哀岁", "守志",
}
ARTICLE_TITLES = {
    "〈天问〉序", "〈思旧赋〉序", "〈白氏长庆集〉序", "〈谷梁传〉序",
    "与子俨等疏", "与山巨源绝交书", "与梅圣俞书", "与韩荆州书", "为郑冲劝晋王笺",
    "五柳先生传", "九老图诗序", "兰亭集序", "北山移文", "吊屈原文", "对楚王问",
    "唐故工部员外郎杜君墓系铭", "归去来兮辞", "枯树赋", "桃花源记", "毛颖传",
    "治安策", "祀故太尉桥玄文", "秋兴赋", "答韦中立论师道书", "西都赋",
    "长门赋序", "陶渊明传", "风赋", "高唐赋", "登徒子好色赋", "鲁灵光殿赋",
}
BOOK_TITLES = {
    "东坡乌台诗案", "东坡志林", "东轩笔录", "书言故事", "传奇", "唐国史补", "因话录",
    "太真外传", "小学绀珠", "尚书故实", "开元天宝遗事", "开天传信记", "新论",
    "汉武帝内传", "洛阳牡丹记", "海内十洲记", "玄怪录", "甘泽谣", "秦中岁时记",
    "续齐谐记", "翰林志", "苕溪渔隐丛话前集", "赵飞燕外传", "邺中记", "酉阳杂俎续集",
    "鉴诫录", "龙城录", "参同契", "博异志", "景德传灯录",
}
BOOK_AUTHORS = {
    "三国志": "陈寿", "三辅决录": "赵岐", "世说新语": "刘义庆", "东观汉纪": "东汉官修史家",
    "东观汉记": "东汉官修史家", "五柳先生传": "陶渊明", "列仙传": "旧题刘向", "列女传": "刘向",
    "列子": "旧题列御寇", "初学记": "徐坚等", "北堂书钞": "虞世南", "北山移文": "孔稚珪",
    "华阳国志": "常璩", "南史": "李延寿", "南齐书": "萧子显", "博物志": "张华",
    "历代名画记": "张彦远", "古今注": "崔豹", "史记": "司马迁", "后汉书": "范晔",
    "后汉纪": "袁宏", "吕氏春秋": "吕不韦门客编纂", "吴越春秋": "赵晔", "周礼": "佚名",
    "国语": "佚名", "墨子": "墨翟及墨家后学", "大唐新语": "刘肃", "太平寰宇记": "乐史",
    "太平广记": "李昉等", "太平御览": "李昉等", "孔子家语": "旧题孔门弟子，王肃编订", "孙子": "孙武",
    "孟子": "孟轲及弟子", "学林": "王观国", "宋书": "沈约", "尉缭子": "旧题尉缭",
    "尚书": "佚名，多代编纂", "尚书大传": "伏生学派", "山海经": "佚名，多代编纂", "左传": "旧题左丘明",
    "幽明录": "刘义庆", "庄子": "庄周及后学", "异苑": "刘敬叔", "战国策": "刘向编订",
    "抱朴子": "葛洪", "拾遗记": "王嘉", "搜神后记": "旧题陶潜", "搜神记": "干宝",
    "文子": "旧题文子", "文选": "萧统编", "新唐书": "欧阳修、宋祁等", "易": "佚名，多代编纂",
    "春秋": "佚名", "晋书": "房玄龄等", "晏子春秋": "佚名", "晏氏春秋": "佚名",
    "月令广义": "冯应京", "本事诗": "孟棨", "李娃传": "白行简", "梁书": "姚思廉",
    "楚辞": "刘向辑，王逸章句", "水经注": "郦道元", "汉书": "班固", "汉唐地理书钞": "王谟辑",
    "治安策": "贾谊", "法华经": "鸠摩罗什等译", "法言": "扬雄", "洞冥记": "旧题郭宪",
    "淮南子": "刘安及门客", "独异记": "李亢", "玉台新咏": "徐陵编", "琅嬛记": "伊世珍",
    "琴操": "旧题蔡邕", "登徒子好色赋": "宋玉", "白孔六帖": "白居易、孔传", "真诰": "陶弘景",
    "礼记": "戴圣编", "神仙传": "葛洪", "禽经": "旧题师旷", "管子": "管仲学派",
    "道德经": "老子", "老子": "老子", "太玄": "扬雄", "艺文类聚": "欧阳询等", "荀子": "荀况", "荆楚岁时记": "宗懔",
    "莲社高贤传": "佚名", "西京杂记": "旧题刘歆", "论衡": "王充", "论语": "孔子弟子及再传弟子",
    "诗": "佚名，多代编纂", "诗品": "钟嵘", "语林": "裴启", "说苑": "刘向",
    "述异记": "任昉", "释氏要览": "道诚", "陈书": "姚思廉", "陶渊明传": "萧统",
    "韩诗外传": "韩婴", "韩非子": "韩非", "风俗通": "应劭", "风俗通义": "应劭",
    "风土记": "周处", "高僧传": "慧皎", "六韬": "旧题姜尚", "公孙龙子": "公孙龙",
    "三辅黄图": "佚名", "书": "作者待考", "书序": "作者待考", "汉武故事": "作者待考",
    "瑞应图": "作者待考", "枕中书": "作者待考", "大业拾遗记": "作者待考", "僧史": "作者待考",
    "归去来兮辞": "陶渊明", "枯树赋": "庾信", "高唐赋": "宋玉", "风赋": "宋玉",
    "秋兴赋": "潘岳", "登徒子好色赋": "宋玉",
}
source_samples = {
    row["source_work_id"]: simplify(row["samples"])
    for row in db.execute("""
        SELECT source_work_id,group_concat(source_content,'\n') samples
        FROM allusion WHERE source_work_id IS NOT NULL GROUP BY source_work_id
    """)
}


def inferred_source_author(work_id: str) -> str:
    sample = source_samples.get(work_id, "")
    match = re.search(
        r"^(旧题)?(?:(?:先秦|战国|秦|汉|西汉|东汉|三国(?:魏|蜀|吴)?|晋|西晋|东晋|南朝(?:宋|齐|梁|陈)?|北朝|北齐|北周|隋|唐|五代|后蜀|宋|元|明|清))?"
        r"([\u4e00-\u9fff]{2,8})《",
        sample,
    )
    if not match:
        return "作者待考"
    author = match.group(2)
    return ("旧题" if match.group(1) else "") + author


def is_source_poetry(row: sqlite3.Row) -> bool:
    if row["title"] in SOURCE_POEM_TITLES:
        return True
    # work_type='poem' 是可靠信号（诗经/楚辞补充语料导入时已经正确标注），
    # 不必再靠白名单或摘录正文猜测；有作者的单篇诗歌应算作外圈诗词而非典籍。
    if row["work_type"] == "poem":
        return True
    sample = source_samples.get(row["work_id"], "")[:180]
    return bool(re.search(r"》(?:诗|词|曲)(?:序)?(?:之[一二三四五六七八九十]+)?[：:]", sample))


def source_kind(row: sqlite3.Row) -> str:
    if row["title"] in ARTICLE_TITLES:
        return "article"
    if is_source_poetry(row):
        return "source_poem"
    if row["title"] in BOOK_TITLES or row["title"] in BOOK_AUTHORS or row["title"] in book_intro_data:
        return "book"
    # 对尚未可靠确认书籍属性的单篇来源采取保守标注，避免套用“成书/编者”模板。
    return "article"


raw_books = []
for row in book_rows:
    kind = source_kind(row)
    node = exact_node(row, kind)
    if kind == "source_poem":
        node["author"] = SOURCE_POEM_AUTHORS.get(row["title"]) or row["author"] or inferred_source_author(row["work_id"])
        if row["title"] == "鸾鸟":
            node["title"] = "鸾鸟诗"
        if row["title"] == "贫交行":
            node.update({
                "dynasty": "唐", "yearStart": 755, "yearEnd": 770, "plotYear": 762,
                "estimatedPlotYear": 762, "dateLabel": "约盛唐至中唐之际",
            })
        else:
            node["yearStart"], node["yearEnd"], node["plotYear"], node["dateLabel"] = narrow_to_author_lifespan(
                node["id"], node["author"], node["yearStart"], node["yearEnd"], node["plotYear"], node["dateLabel"],
            )
            node["estimatedPlotYear"] = node["plotYear"]
    elif kind == "article":
        node["author"] = BOOK_AUTHORS.get(row["title"]) or row["author"] or inferred_source_author(row["work_id"])
        if row["author"]:
            node["yearStart"], node["yearEnd"], node["plotYear"], node["dateLabel"] = narrow_to_author_lifespan(
                node["id"], node["author"], node["yearStart"], node["yearEnd"], node["plotYear"], node["dateLabel"],
            )
            node["estimatedPlotYear"] = node["plotYear"]
    else:
        node["author"] = BOOK_AUTHORS.get(row["title"], inferred_source_author(row["work_id"]))
    raw_books.append(node)
alias = {
    "source-work:277ce1d9c3ca45bf4b": "book:dongguan-hanji",
    "source-work:4339e822320c38bbf4": "book:dongguan-hanji",
}
books_by_id = {}
for book in raw_books:
    canonical = alias.get(book["id"], book["id"])
    if canonical not in books_by_id:
        book = dict(book)
        book["id"] = canonical
        if canonical == "book:dongguan-hanji":
            book["title"] = "东观汉记（含“纪”异名）"
        books_by_id[canonical] = book
books = list(books_by_id.values())
for index, node in list(enumerate(books)):
    if node["title"] != "短歌行":
        continue
    books.pop(index)
    for suffix, author, start, end, label in [
        ("cao-cao", "曹操", 196, 220, "约建安年间"),
        ("fu-xuan", "傅玄", 250, 278, "约魏晋之际"),
    ]:
        split = dict(node)
        split.update({"id": f"{node['id']}:{suffix}", "author": author, "yearStart": start, "yearEnd": end, "plotYear": (start + end) // 2, "estimatedPlotYear": (start + end) // 2, "dateLabel": label})
        books.append(split)
    break
for node in books:
    lookup_title = node["title"]
    metadata = baidu_intro_data.get(lookup_title, {}) or book_intro_data.get(lookup_title, {})
    node["intro"] = simplify(metadata.get("intro", ""))
    node["introSource"] = simplify(metadata.get("source", ""))
    node["introUrl"] = metadata.get("source_url", "")
    if lookup_title == "诗":
        node["title"] = "诗经"
    elif lookup_title == "道德经":
        node.update({
            "author": "老子",
            "dynasty": "春秋战国",
            "yearStart": -509,
            "yearEnd": -502,
            "plotYear": -505,
            "estimatedPlotYear": -505,
            "dateLabel": "约公元前509—前505年或前502年",
            "intro": "《道德经》，又名《老子》，是先秦时期的古籍，相传为春秋末期思想家老子所著。完成于鲁定公元年至鲁定公五年或八年之间，也即前509年至前505年或前502年。老子姓李名耳，字聃，一字伯阳。生于公元前571年，卒于公元前471年。",
            "introSource": "维基百科与中国哲学书电子化计划",
            "introUrl": "https://zh.wikipedia.org/wiki/%E8%80%81%E5%AD%90_(%E6%9B%B8)",
        })
    elif lookup_title == "太玄":
        node.update({
            "author": "扬雄",
            "dynasty": "汉",
            "yearStart": -9,
            "yearEnd": 9,
            "plotYear": 0,
            "estimatedPlotYear": 0,
            "dateLabel": "约公元前9年至公元9年",
            "aliases": "太玄经 扬子太玄经 玄经",
            "intro": "《太玄》，又称《太玄经》《扬子太玄经》或《玄经》，是西汉学者扬雄阐述其哲学体系与宇宙论的著作。约于公元前9年起草，公元9年前后成书。扬雄（公元前53年—公元18年），字子云，蜀郡成都人，是西汉末年的哲学家、文学家和语言学家。",
            "introSource": "中国哲学书电子化计划、维基百科及《华南师范大学学报》",
            "introUrl": "https://ctext.org/taixuanjing/zhs",
        })
poem_by_id = {node["id"]: node for node in poems}
book_by_id = {node["id"]: node for node in books}

edge_rows = db.execute("""
SELECT e.edge_id,e.citing_work_id,e.cited_work_id,e.matched_form,e.confidence,
       cp.text citing_text,a.source_content cited_text,e.source_location,
       pw.title citing_title,pp.canonical_name citing_author,sw.title cited_title
FROM intertext_edge e JOIN work pw ON pw.work_id=e.citing_work_id
LEFT JOIN person pp ON pp.person_id=pw.author_person_id
LEFT JOIN passage cp ON cp.passage_id=e.citing_passage_id
LEFT JOIN allusion a ON a.allusion_id=e.allusion_id
LEFT JOIN work sw ON sw.work_id=e.cited_work_id
WHERE e.confidence>0.9 ORDER BY e.confidence DESC, e.edge_id
""").fetchall()

edges = []
adjusted_target_years: dict[str, int] = {}
seen_pairs: set[tuple[str, str]] = set()
for row in edge_rows:
    target = alias.get(row["cited_work_id"], row["cited_work_id"])
    if simplify(row["cited_title"]) == "短歌行":
        target += ":fu-xuan" if "傅玄" in simplify(row["cited_text"]) else ":cao-cao"
    if row["citing_work_id"] not in poem_by_id or target not in book_by_id:
        continue
    # 同一对作品/典籍之间只保留一条边（按置信度取最高的一条），
    # 避免一首诗因命中多个不同典故而在图上和作品页反复出现"引N：同一本书"。
    pair = (row["citing_work_id"], target)
    if pair in seen_pairs:
        continue
    seen_pairs.add(pair)
    poem, book = poem_by_id[row["citing_work_id"]], book_by_id[target]
    estimated_gap = book["estimatedPlotYear"] - poem["estimatedPlotYear"]
    chronology_anomaly = estimated_gap >= 25
    position_adjusted = not chronology_anomaly and estimated_gap >= 0
    if position_adjusted:
        adjusted_target_years[target] = min(adjusted_target_years.get(target, book["plotYear"]), poem["estimatedPlotYear"] - 1)
    edges.append({
        "id": row["edge_id"], "source": row["citing_work_id"], "target": target,
        "form": simplify(row["matched_form"]), "confidence": round(row["confidence"], 3),
        "anomaly": chronology_anomaly,
        "positionAdjusted": position_adjusted,
        "citingText": simplify(row["citing_text"] or row["matched_form"]),
        "citedText": shorten_source(row["cited_text"] or row["source_location"]),
        "sourceLocation": simplify(row["source_location"]),
    })

for target, adjusted_year in adjusted_target_years.items():
    book_by_id[target]["plotYear"] = adjusted_year

anomaly_edges = [edge for edge in edges if edge["anomaly"]]
anomaly_path = REVIEW_DIR / "时间异常引用线_待审核.csv"
try:
    anomaly_handle = anomaly_path.open("w", encoding="utf-8-sig", newline="")
except PermissionError:
    # 审核表可能正被 Excel 占用；保留旧表，另写本次更新，避免中断网页构建。
    anomaly_path = REVIEW_DIR / "时间异常引用线_待审核_更新.csv"
    anomaly_handle = anomaly_path.open("w", encoding="utf-8-sig", newline="")
with anomaly_handle as handle:
    writer = csv.DictWriter(handle, fieldnames=[
        "edge_id", "引用作品", "作者", "引用句", "被引作品", "被引作者或编者",
        "被引位置", "被引原文", "引用作品年代", "被引作品年代", "confidence", "审核说明",
        "引用作品估计年份", "被引作品估计年份",
    ])
    writer.writeheader()
    for edge in anomaly_edges:
        citing = poem_by_id[edge["source"]]
        cited = book_by_id[edge["target"]]
        writer.writerow({
            "edge_id": edge["id"], "引用作品": citing["title"], "作者": citing["author"],
            "引用句": edge["citingText"], "被引作品": cited["title"], "被引作者或编者": cited["author"],
            "被引位置": edge["sourceLocation"], "被引原文": edge["citedText"],
            "引用作品年代": citing["dateLabel"], "被引作品年代": cited["dateLabel"],
            "引用作品估计年份": citing["estimatedPlotYear"], "被引作品估计年份": cited["estimatedPlotYear"],
            "confidence": edge["confidence"], "审核说明": "被引作品估计年份比引用作品晚25年或以上；暂不显示",
        })
edges = [edge for edge in edges if not edge["anomaly"]]

db.close()

nodes = books + poems
connected_node_ids = {node_id for edge in edges for node_id in (edge["source"], edge["target"])}
nodes = [node for node in nodes if node["id"] in connected_node_ids]
books = [node for node in books if node["id"] in connected_node_ids]
poems = [node for node in poems if node["id"] in connected_node_ids]
AUTHOR_DISPLAY_ALIASES = {"孔子弟子及再传弟子": "孔子"}
for node in nodes:
    node["author"] = AUTHOR_DISPLAY_ALIASES.get(node.get("author", ""), node.get("author", ""))
string_table: list[str] = []
string_index: dict[str, int] = {}


def intern(value: str | None) -> int:
    text = value or ""
    if text not in string_index:
        string_index[text] = len(string_table)
        string_table.append(text)
    return string_index[text]


compact_nodes = [
    [
        intern(n["id"]), intern(n["type"]), intern(n["title"]), intern(n["author"]),
        n["yearStart"], n["yearEnd"], n["plotYear"], intern(n["dateLabel"]), intern(n["dynasty"]),
        intern(n.get("intro", "")), intern(n.get("introSource", "")), intern(n.get("introUrl", "")),
        intern(n.get("aliases", "")),
    ]
    for n in nodes
]
compact_edges = [
    [
        intern(e["id"]), intern(e["source"]), intern(e["target"]), intern(e["form"]),
        e["confidence"], intern(e["citingText"]), intern(e["citedText"]), intern(e["sourceLocation"]),
        1 if e["positionAdjusted"] else 0,
    ]
    for e in edges
]
visible_authors = sorted({n["author"] for n in nodes if n.get("author") and n["author"] not in {"佚名", "作者待考"}})
compact_authors = [
    [intern(name), intern(author_bio_data.get(name, {}).get("intro", "")),
     intern(author_bio_data.get(name, {}).get("source", "")), intern(author_bio_data.get(name, {}).get("url", ""))]
    for name in visible_authors
]
payload = json.dumps({"s": string_table, "n": compact_nodes, "e": compact_edges, "a": compact_authors}, ensure_ascii=False, separators=(",", ":"))
payload_gzip = base64.b64encode(gzip.compress(payload.encode("utf-8"), compresslevel=9, mtime=0)).decode("ascii")
counts = {
    "books": sum(n["type"] in {"book", "article"} for n in books),
    "poems": sum(n["type"] in {"poem", "source_poem"} for n in nodes),
    "edges": len(edges), "anomalies": len(anomaly_edges),
}

fragment = r'''<section id="tang-citation-rings" aria-labelledby="tcr-title">
<style>
#tang-citation-rings{--tcr-paper:light-dark(var(--background),var(--foreground));--tcr-ink:light-dark(var(--foreground),var(--background));width:100%;box-sizing:border-box;padding:12px;background:var(--tcr-paper);color:var(--tcr-ink);container-type:inline-size}
#tang-citation-rings .tcr-head{display:flex;align-items:baseline;justify-content:space-between;gap:10px;flex-wrap:wrap}
#tang-citation-rings h2{margin:0;font-weight:500}
#tang-citation-rings .tcr-search{display:flex;gap:6px;align-items:center;margin-left:auto}
#tang-citation-rings .tcr-search input{width:min(240px,52vw);padding:6px 8px;border:1px solid var(--border);border-radius:5px;background:var(--tcr-paper);color:var(--tcr-ink);font:inherit}
#tang-citation-rings .tcr-search button,#tang-citation-rings .search-result{padding:6px 9px;border:1px solid var(--border);border-radius:5px;background:var(--tcr-paper);color:var(--tcr-ink);font:inherit;cursor:pointer}
#tang-citation-rings .search-result{display:block;width:100%;margin:5px 0;text-align:left}
#tang-citation-rings .author-work{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:12px;align-items:start}
#tang-citation-rings .author-work-count{white-space:nowrap;text-align:right}
#tang-citation-rings .author-work-head{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:12px;margin:12px 0 4px;padding:0 9px;color:var(--tcr-ink);opacity:.62}
#tang-citation-rings .tcr-legend{display:flex;flex-wrap:wrap;gap:5px 12px;align-items:center}
#tang-citation-rings .tcr-legend button{appearance:none;border:0;background:transparent;color:var(--tcr-ink);padding:3px 0;font:inherit;cursor:pointer}
#tang-citation-rings .tcr-legend button[aria-pressed="false"]{color:var(--tcr-ink);opacity:.45;text-decoration:line-through}
#tang-citation-rings .swatch{width:10px;height:10px;display:inline-block;margin-inline-end:5px;vertical-align:-1px}
#tang-citation-rings .swatch.book{background:var(--viz-series-1)}
#tang-citation-rings .dynasty-filters{display:contents}
#tang-citation-rings .swatch.dynasty{background:var(--dynasty-color);clip-path:var(--dynasty-shape)}
#tang-citation-rings .swatch.edge{width:14px;height:2px;vertical-align:3px}
#tang-citation-rings .swatch.edge{background:linear-gradient(90deg,var(--viz-series-2),var(--viz-series-5),var(--viz-series-3),var(--viz-series-4),var(--viz-series-6))}
#tang-citation-rings .tcr-layout{display:grid;grid-template-columns:minmax(0,650px) minmax(330px,1fr);gap:18px;align-items:start;margin-top:5px}
#tang-citation-rings .tcr-plot{position:relative;min-width:0}
#tang-citation-rings svg{display:block;width:100%;overflow:visible}
#tang-citation-rings .ring{fill:none;stroke:var(--border);stroke-width:1.25}
#tang-citation-rings .time-arc{fill:none;stroke:var(--muted-foreground);stroke-width:2}
#tang-citation-rings .era-segment{fill:none;stroke:currentColor;stroke-width:5;opacity:.48}
#tang-citation-rings .era-segment.alt{opacity:.58}
#tang-citation-rings .era-tick{stroke:currentColor;stroke-width:1;opacity:.56}
#tang-citation-rings .era-label{fill:currentColor;font-size:11px}
#tang-citation-rings .guide{stroke:var(--border);stroke-width:1}
#tang-citation-rings .axis-label,#tang-citation-rings .ring-label{fill:var(--tcr-ink);font-size:12px}
#tang-citation-rings .edge-line{fill:none;stroke:var(--border);stroke-width:1;opacity:.07;pointer-events:none}
#tang-citation-rings .edge-line.active{stroke:currentColor;stroke-width:2;opacity:.98}
#tang-citation-rings .edge-line.dimmed{opacity:.025}
#tang-citation-rings .node-batch{stroke:none;pointer-events:none}
#tang-citation-rings .node-batch.inner{fill:var(--viz-series-1)}
#tang-citation-rings .node-batch.dimmed{opacity:.12}
#tang-citation-rings .node-active{stroke:var(--tcr-ink);stroke-width:2.5;pointer-events:none}
#tang-citation-rings .nearest-overlay{fill:transparent;pointer-events:all;cursor:crosshair}
#tang-citation-rings .tooltip{position:absolute;z-index:5;pointer-events:none;max-width:270px;padding:8px 10px;border:1px solid var(--border);border-radius:6px;background:var(--tcr-paper);color:var(--tcr-ink);opacity:0;transform:translate(8px,8px)}
#tang-citation-rings .tooltip strong,#tang-citation-rings .tcr-detail strong{font-weight:500}
#tang-citation-rings .tcr-detail{min-height:280px;border-left:1px solid var(--border);padding-left:22px;overflow-wrap:anywhere}
#tang-citation-rings .tcr-detail h3{margin:0 0 8px;font-weight:500}
#tang-citation-rings .detail-nav{display:flex;gap:14px;margin:0 0 10px}
#tang-citation-rings .detail-back,#tang-citation-rings .detail-forward{appearance:none;border:0;background:transparent;color:var(--tcr-ink);padding:0;font:inherit;cursor:pointer}
#tang-citation-rings .detail-nav button:disabled{opacity:.32;cursor:default}
#tang-citation-rings .tcr-meta{margin:0 0 9px;color:var(--tcr-ink);opacity:.62}
#tang-citation-rings .intro-source{margin:-5px 0 12px;color:var(--tcr-ink);opacity:.62}
#tang-citation-rings .intro-source a{color:inherit}
#tang-citation-rings .relation{margin:0 0 12px}
#tang-citation-rings .relation p{margin:2px 0}
#tang-citation-rings .poem-line{margin:0 0 14px}
#tang-citation-rings .tcr-foot{margin:6px 0 0;color:var(--tcr-ink);opacity:.62}
#tang-citation-rings .tcr-references{margin-top:22px;padding-top:14px;border-top:1px solid var(--border);font-size:13px;line-height:1.55}
#tang-citation-rings .tcr-references h3{margin:0 0 7px;font-size:15px;font-weight:500}
#tang-citation-rings .tcr-references ol{margin:0;padding-left:22px;columns:2;column-gap:34px}
#tang-citation-rings .tcr-references li{margin:0 0 6px;break-inside:avoid}
#tang-citation-rings .tcr-references a{color:inherit;text-underline-offset:2px}
#tang-citation-rings .tcr-reference-note{margin:8px 0 0;color:var(--tcr-ink);opacity:.62}
@media(max-width:900px){#tang-citation-rings .tcr-layout{grid-template-columns:1fr}#tang-citation-rings .tcr-detail{min-height:0;border-left:0;border-top:1px solid var(--border);padding:12px 0 0}}
@media(max-width:640px){#tang-citation-rings .tcr-references ol{columns:1}}
@media(max-width:480px){#tang-citation-rings{padding:8px}#tang-citation-rings .axis-label,#tang-citation-rings .ring-label{font-size:11px}}
@container(max-width:900px){#tang-citation-rings .tcr-layout{grid-template-columns:1fr}#tang-citation-rings .tcr-detail{min-height:0;border-left:0;border-top:1px solid var(--border);padding:12px 0 0}}
@container(max-width:480px){#tang-citation-rings .axis-label,#tang-citation-rings .ring-label{font-size:11px}}
</style>
<div class="tcr-head"><h2 id="tcr-title">中国古诗词·引用环</h2><div class="tcr-search" role="search"><input type="search" aria-label="搜索典籍、诗词或作者" placeholder="搜索典籍、诗词或作者"><button type="button">搜索</button></div></div>
<div class="tcr-legend" aria-label="图例与显示控制">
<button type="button" data-series="book" aria-pressed="true"><span class="swatch book" aria-hidden="true"></span>典籍/文章</button>
<button type="button" data-series="edge" aria-pressed="true"><span class="swatch edge" aria-hidden="true"></span>引用线</button>
<span class="dynasty-filters" aria-label="按朝代筛选外环诗词"></span>
</div>
<div class="tcr-layout"><div class="tcr-plot"><svg role="img" aria-labelledby="tcr-svg-title tcr-svg-desc">
<title id="tcr-svg-title">中国古诗词引用环</title>
<desc id="tcr-svg-desc">内圈为典籍与文章，中圈标记周、秦、汉至元朝的历史时期，外圈仅统计截至元朝结束的诗词。时间异常关系不在图中显示。</desc></svg>
<div class="tooltip" role="tooltip"></div></div>
<aside class="tcr-detail" aria-live="polite"><h3>引用详情</h3><p class="tcr-meta">点击外圈诗歌或内圈典籍，也可搜索作品或作者。</p><p>这里显示诗句及其所引典源的简短原文。</p></aside></div>
<footer class="tcr-references" aria-labelledby="tcr-references-title">
<h3 id="tcr-references-title">参考文献与数据来源</h3>
<ol>
<li><a href="https://github.com/chinese-poetry/chinese-poetry" target="_blank" rel="noreferrer">chinese-poetry/chinese-poetry</a>：《唐诗三百首》《全唐诗》及宋词作者资料（MIT License）。</li>
<li>莫凯洁、丘子靓、王予沛、胡韧奋：《古汉语典故资源库的构建及应用研究》（2024）；配套<a href="https://github.com/KaijieMo-kj/Ancient-Chinese-Allusion-Resource-Database" target="_blank" rel="noreferrer">古汉语典故资源库</a>（MIT License）。</li>
<li><a href="https://github.com/rime-aca/corpus/blob/master/%E5%AE%8B%E8%A9%9E%E4%B8%89%E7%99%BE%E9%A6%96.txt" target="_blank" rel="noreferrer">rime-aca/corpus：《宋词三百首》</a>；原整理说明指向扬州大学相关页面，仓库未声明许可证。</li>
<li><a href="https://github.com/snowtraces/poetry-source" target="_blank" rel="noreferrer">snowtraces/poetry-source</a>：汉至隋及宋、元等历代诗词曲扩展语料。</li>
<li><a href="https://www.haoshici.com/search.html?by=dynasty" target="_blank" rel="noreferrer">中华诗词网</a>：按朝代、作者与作品检索，用于作者及作品年代线索。</li>
<li>Han et al.：<a href="https://github.com/Sphinx1126/SCAD" target="_blank" rel="noreferrer">SCAD: self-supervised contrastive learning for allusion detection in Chinese poems</a>；用于诗句—典故对应关系的独立交叉验证与补充。</li>
</ol>
<p class="tcr-reference-note">数据快照访问日期：2026年8月15日。</p>
</footer>
<script>(async()=>{
const compressed=Uint8Array.from(atob('__DATA_GZIP__'),c=>c.charCodeAt(0)),stream=new Blob([compressed]).stream().pipeThrough(new DecompressionStream('gzip')),data=JSON.parse(await new Response(stream).text());
const root=document.getElementById('tang-citation-rings'),svg=root.querySelector('svg'),plot=root.querySelector('.tcr-plot'),tooltip=root.querySelector('.tooltip'),detail=root.querySelector('.tcr-detail'),searchForm=root.querySelector('.tcr-search'),searchInput=searchForm.querySelector('input'),S=data.s;
const nodes=data.n.map(r=>({id:S[r[0]],type:S[r[1]],title:S[r[2]],author:S[r[3]],yearStart:r[4],yearEnd:r[5],plotYear:r[6],dateLabel:S[r[7]],dynasty:S[r[8]],intro:S[r[9]],introSource:S[r[10]],introUrl:S[r[11]],aliases:S[r[12]]})),edges=data.e.map(r=>({id:S[r[0]],source:S[r[1]],target:S[r[2]],form:S[r[3]],confidence:r[4],citingText:S[r[5]],citedText:S[r[6]],sourceLocation:S[r[7]],positionAdjusted:Boolean(r[8])})),byId=new Map(nodes.map(d=>[d.id,d])),edgesByNode=new Map(),authorBios=new Map((data.a||[]).map(r=>[S[r[0]],{intro:S[r[1]],source:S[r[2]],url:S[r[3]]}])),authorIndex=new Map();edges.forEach(edge=>{[edge.source,edge.target].forEach(id=>{if(!edgesByNode.has(id))edgesByNode.set(id,[]);edgesByNode.get(id).push(edge)})});nodes.forEach(node=>{if(!node.author||['佚名','作者待考'].includes(node.author))return;if(!authorIndex.has(node.author))authorIndex.set(node.author,{name:node.author,works:[],dynasties:new Map(),received:0,citing:0});const person=authorIndex.get(node.author);person.works.push(node);person.dynasties.set(node.dynasty,(person.dynasties.get(node.dynasty)||0)+1)});edges.forEach(edge=>{const source=byId.get(edge.source),target=byId.get(edge.target),sourcePerson=source?.author?authorIndex.get(source.author):null,targetPerson=target?.author?authorIndex.get(target.author):null;if(targetPerson)targetPerson.received+=1;if(sourcePerson&&source.author!==target?.author)sourcePerson.citing+=1});
const authorDynastyOverrides={'孔子':'春秋'},personDynasty=person=>authorDynastyOverrides[person.name]||[...person.dynasties.entries()].sort((a,b)=>b[1]-a[1])[0]?.[0]||'年代待考';
const isInner=node=>node.type==='book'||node.type==='article',dynastyOrder=['先秦','周','春秋战国','战国','秦','秦汉','汉','汉至六朝','战国至魏晋','魏晋南北朝','隋唐','隋','唐','五代十国','宋','元','明','清','年代待考'],dynastyNames=[...new Set(nodes.filter(n=>!isInner(n)).map(n=>n.dynasty))].sort((a,b)=>(dynastyOrder.indexOf(a)<0?99:dynastyOrder.indexOf(a))-(dynastyOrder.indexOf(b)<0?99:dynastyOrder.indexOf(b))||a.localeCompare(b,'zh'));
const dynastyColorTable={
'战国':'var(--viz-series-2)','汉':'color-mix(in srgb,var(--viz-series-2) 58%,var(--viz-series-5))','魏晋南北朝':'var(--viz-series-5)','隋':'color-mix(in srgb,var(--viz-series-5) 58%,var(--viz-series-3))','唐':'color-mix(in srgb,var(--viz-series-3) 72%,var(--viz-series-5))',
'五代十国':'var(--viz-series-3)','宋':'var(--viz-series-4)','元':'var(--viz-series-6)',
'先秦':'color-mix(in srgb,var(--viz-series-2) 78%,var(--foreground))','周':'color-mix(in srgb,var(--viz-series-2) 78%,var(--foreground))','春秋战国':'var(--viz-series-2)','秦':'color-mix(in srgb,var(--viz-series-2) 72%,var(--viz-series-5))','明':'color-mix(in srgb,var(--viz-series-6) 70%,var(--viz-series-2))','清':'color-mix(in srgb,var(--viz-series-6) 76%,var(--foreground))'};
const fallbackColors=['var(--viz-series-2)','color-mix(in srgb,var(--viz-series-2) 58%,var(--viz-series-5))','var(--viz-series-5)','var(--viz-series-3)','var(--viz-series-4)','var(--viz-series-6)'],dynastyMeta=new Map(dynastyNames.map((name,index)=>[name,{color:dynastyColorTable[name]||fallbackColors[index%fallbackColors.length],clip:'circle(50%)'}]));
const state={book:true,edge:true,dynasties:Object.fromEntries(dynastyNames.map(name=>[name,true])),selected:null};let dimensions=null,edgeGroup=null,nodeGroup=null,hitGrid=new Map(),lastDrawWidth=0,drawFrame=0,hoverFrame=0,lastPointer=null,currentView=null;const viewHistory=[],forwardHistory=[];
const kindLabel={book:'典籍',article:'文章',poem:'诗词',source_poem:'诗词'};
const eraPeriods=[
{name:'周',start:-1046,end:-256,label:'周朝：公元前1046年—公元前256年',lane:0},
{name:'秦',start:-221,end:-207,label:'秦朝：公元前221年—公元前207年',lane:1},
{name:'汉',start:-202,end:220,label:'汉朝：公元前202年—公元220年',lane:0},
{name:'魏晋南北朝',start:220,end:589,label:'魏晋南北朝：公元220年—公元589年（含三国、两晋、南北朝）',lane:0},
{name:'隋',start:581,end:618,label:'隋朝：公元581年—公元618年',lane:1},
{name:'唐',start:618,end:907,label:'唐朝：公元618年—公元907年',lane:0},
{name:'五代十国',start:907,end:979,label:'五代十国：公元907年—公元979年',lane:0},
{name:'宋',start:960,end:1279,label:'宋朝：公元960年—公元1279年',lane:1},
{name:'元',start:1271,end:1368,label:'元朝：公元1271年—公元1368年',lane:0}
];
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const polar=(cx,cy,r,a)=>[cx+r*Math.cos(a),cy+r*Math.sin(a)];
const angleFor=year=>-Math.PI/2+((Math.max(-500,Math.min(1500,year))+500)/2000)*Math.PI*2;
const arcPath=(cx,cy,r,a0,a1)=>{const p0=polar(cx,cy,r,a0),p1=polar(cx,cy,r,a1);return`M${p0[0]},${p0[1]} A${r},${r} 0 ${Math.abs(a1-a0)>Math.PI?1:0} 1 ${p1[0]},${p1[1]}`};
const make=(name,attrs={})=>{const el=document.createElementNS('http://www.w3.org/2000/svg',name);Object.entries(attrs).forEach(([k,v])=>el.setAttribute(k,v));return el};
const linkedEdges=id=>edgesByNode.get(id)||[],connectedIds=id=>new Set(linkedEdges(id).flatMap(e=>[e.source,e.target]));
const visibleNode=node=>isInner(node)?state.book:state.dynasties[node.dynasty]!==false;
const outerTimeWindows=new Map([
['战国',[-475,-221,-475,-221]],['汉',[-202,220,-202,220]],['魏晋南北朝',[220,589,220,589]],['隋',[581,618,589,618]],
['唐',[618,907,618,907]],['五代十国',[907,979,907,979]],['宋',[960,1279,979,1279]],['元',[1271,1368,1279,1368]],
]);
function outerLayoutYear(node){const window=outerTimeWindows.get(node.dynasty);if(!window)return node.plotYear;const[sourceStart,sourceEnd,displayStart,displayEnd]=window,sourceYear=Math.max(sourceStart,Math.min(sourceEnd,node.plotYear)),ratio=sourceEnd===sourceStart?.5:(sourceYear-sourceStart)/(sourceEnd-sourceStart),pad=Math.min(4,(displayEnd-displayStart)*.035);return displayStart+pad+ratio*Math.max(1,displayEnd-displayStart-pad*2)}
function placeNodes(peers,cx,cy,base,spread,limit,yearFor=d=>d.plotYear){const groups=new Map();peers.sort((a,b)=>yearFor(a)-yearFor(b)||a.title.localeCompare(b.title,'zh')).forEach(d=>{const layoutYear=yearFor(d),key=Math.round(layoutYear/10)*10;if(!groups.has(key))groups.set(key,[]);groups.get(key).push({node:d,layoutYear})});groups.forEach(group=>group.forEach(({node:d,layoutYear},i)=>{const centered=i-(group.length-1)/2;d.radius=base+Math.max(-limit,Math.min(limit,centered*spread));d.angle=angleFor(layoutYear);[d.x,d.y]=polar(cx,cy,d.radius,d.angle)}))}
function rebuildHitGrid(){hitGrid=new Map();nodes.forEach(node=>{const key=`${Math.floor(node.x/24)},${Math.floor(node.y/24)}`;if(!hitGrid.has(key))hitGrid.set(key,[]);hitGrid.get(key).push(node)})}
function assignPositions(cx,cy,rInner,rOuter){placeNodes(nodes.filter(isInner),cx,cy,rInner,5,28);placeNodes(nodes.filter(d=>!isInner(d)),cx,cy,rOuter,.4,14,outerLayoutYear);rebuildHitGrid()}
const nodeTitle=node=>`《${esc(node.title)}》 · ${esc(node.dynasty||'年代待考')} · ${esc(node.author||'作者待考')}`;
function relationHtml(e,index){const cited=byId.get(e.target);return`<div class="relation"><p><strong>引${index+1}：${nodeTitle(cited)}</strong></p><p class="tcr-meta">被引原文：${esc(e.citedText)}</p></div>`}
function showTooltip(event,node){tooltip.innerHTML=`<strong>${nodeTitle(node)}</strong>`;const rect=plot.getBoundingClientRect(),maxX=Math.max(8,rect.width-278);tooltip.style.left=`${Math.min(maxX,Math.max(8,event.clientX-rect.left))}px`;tooltip.style.top=`${Math.max(8,event.clientY-rect.top)}px`;tooltip.style.opacity='1'}
const hideTooltip=()=>tooltip.style.opacity='0';
function nearestNode(event){const rect=svg.getBoundingClientRect(),x=(event.clientX-rect.left)*dimensions.width/rect.width,y=(event.clientY-rect.top)*dimensions.height/rect.height,gx=Math.floor(x/24),gy=Math.floor(y/24);let nearest=null,best=26*26;for(let dx=-2;dx<=2;dx++)for(let dy=-2;dy<=2;dy++)(hitGrid.get(`${gx+dx},${gy+dy}`)||[]).forEach(node=>{if(!visibleNode(node))return;const distance=(node.x-x)**2+(node.y-y)**2;if(distance<best){best=distance;nearest=node}});return nearest}
function introSourceHtml(node){if(!node.introSource)return'';const label=`资料参考：${esc(node.introSource)}`;return node.introUrl?`<p class="intro-source"><a href="${esc(node.introUrl)}" target="_blank" rel="noreferrer">${label}</a></p>`:`<p class="intro-source">${label}</p>`}
function receivedHtml(e,index,showCitedText){const poem=byId.get(e.source);return`<div class="relation"><p><strong>被引${index+1}：${nodeTitle(poem)}</strong></p><p>${esc(e.citingText)}</p>${showCitedText?`<p class="tcr-meta">被引原文：${esc(e.citedText)}</p>`:''}</div>`}
function sharedCitedTextHtml(incoming){const first=incoming.map(e=>e.citedText).find(Boolean);return first?`<p class="tcr-meta">被引原文：${esc(first)}</p>`:''}
function edgeNodeOrder(edge,endpoint){const item=byId.get(edge[endpoint]);return[item?.estimatedPlotYear??item?.plotYear??9999,item?.title||'']}
function chronologicalEdges(items,endpoint){return items.sort((a,b)=>{const aa=edgeNodeOrder(a,endpoint),bb=edgeNodeOrder(b,endpoint);return aa[0]-bb[0]||aa[1].localeCompare(bb[1],'zh')})}
function enterView(view,push=true){const same=currentView&&currentView.type===view.type&&currentView.id===view.id;if(push&&currentView&&!same){viewHistory.push(currentView);forwardHistory.length=0}currentView=view}
const navigationHtml=()=>currentView?`<div class="detail-nav"><button type="button" class="detail-back" data-detail-back${viewHistory.length?'':' disabled'}>← 返回</button><button type="button" class="detail-forward" data-detail-forward${forwardHistory.length?'':' disabled'}>前进 →</button></div>`:'';
function openHistoryView(view){if(view.type==='author')showAuthor(view.id,false);else if(view.type==='node'){const node=byId.get(view.id);if(node)selectNode(node,false)}else if(view.type==='search')renderSearchResults(view.query,false)}
function goBack(){const previous=viewHistory.pop();if(!previous)return;if(currentView)forwardHistory.push(currentView);openHistoryView(previous)}
function goForward(){const next=forwardHistory.pop();if(!next)return;if(currentView)viewHistory.push(currentView);openHistoryView(next)}
function selectNode(node,push=true){enterView({type:'node',id:node.id},push);state.selected=node.id;const relations=linkedEdges(node.id),outgoing=chronologicalEdges(relations.filter(e=>e.source===node.id),'target'),incoming=chronologicalEdges(relations.filter(e=>e.target===node.id),'source'),intro=node.intro?`<p>${esc(node.intro)}</p>${introSourceHtml(node)}`:'';const isBookLike=isInner(node),sharedCited=isBookLike?'':sharedCitedTextHtml(incoming);if(outgoing.length){const lines=[...new Set(outgoing.map(e=>e.citingText))];detail.innerHTML=`${navigationHtml()}<h3>${nodeTitle(node)}</h3>${intro}<p class="poem-line">${lines.map(esc).join('<br>')}</p>${outgoing.map((e,i)=>relationHtml(e,i)).join('')}${incoming.length?sharedCited+incoming.map((e,i)=>receivedHtml(e,i,isBookLike)).join(''):''}`}else if(isBookLike){detail.innerHTML=`${navigationHtml()}<h3>${nodeTitle(node)}</h3>${intro}<p class="tcr-meta">引用次数：${incoming.length}</p>${incoming.map((e,i)=>receivedHtml(e,i,true)).join('')}`}else{detail.innerHTML=`${navigationHtml()}<h3>${nodeTitle(node)}</h3>${intro}${sharedCited}${incoming.map((e,i)=>receivedHtml(e,i,false)).join('')}`}renderGraph()}
function showAuthor(name,push=true){
const person=authorIndex.get(name);if(!person)return;enterView({type:'author',id:name},push);state.selected=null;
const dynasty=personDynasty(person),bio=authorBios.get(name)||{},intro=bio.intro||`${name}是${dynasty}作者，生平资料较少，其现存作品散见于历代诗文总集。`,source=bio.source?(bio.url?`<p class="intro-source"><a href="${esc(bio.url)}" target="_blank" rel="noreferrer">资料参考：${esc(bio.source)}</a></p>`:`<p class="intro-source">资料参考：${esc(bio.source)}</p>`):'';
const receivedWorks=person.works.map(work=>({work,count:linkedEdges(work.id).filter(edge=>edge.target===work.id).length})).filter(item=>item.count>0).sort((a,b)=>b.count-a.count||a.work.plotYear-b.work.plotYear||a.work.title.localeCompare(b.work.title,'zh'));
const citedTargets=new Map();person.works.forEach(work=>linkedEdges(work.id).filter(edge=>edge.source===work.id&&byId.get(edge.target)?.author!==name).forEach(edge=>{const target=byId.get(edge.target);if(!target)return;const item=citedTargets.get(target.id)||{work:target,count:0};item.count+=1;citedTargets.set(target.id,item)}));
const citingWorks=[...citedTargets.values()].sort((a,b)=>b.count-a.count||a.work.plotYear-b.work.plotYear||a.work.title.localeCompare(b.work.title,'zh'));
const workButtons=items=>items.map(item=>`<button type="button" class="search-result author-work" data-search-id="${esc(item.work.id)}"><span>《${esc(item.work.title)}》</span><span class="author-work-count">${item.count}</span></button>`).join('');
const receivedHtml=receivedWorks.length?`<div class="author-work-head"><span>被引用的作品</span><span>引用次数</span></div>${workButtons(receivedWorks)}`:'<p class="tcr-meta">本图暂未收录其作品被引用的记录。</p>';
const citingHtml=citingWorks.length?`<div class="author-work-head"><span>引用他人的作品</span><span>引用次数</span></div>${workButtons(citingWorks)}`:'<p class="tcr-meta">本图暂未收录其作品引用他人作品的记录。</p>';
const receivedTotalHtml=`<p><strong>被引次数：</strong>${person.received} 次</p>`,citingTotalHtml=`<p><strong>引用他人作品次数：</strong>${person.citing} 次</p>`;
detail.innerHTML=`${navigationHtml()}<h3>${esc(name)} · ${esc(dynasty)}</h3><p>${esc(intro)}</p>${source}${receivedTotalHtml}${receivedHtml}${citingTotalHtml}${citingHtml}`;renderGraph()}
function edgeCurve(edge){const s=byId.get(edge.source),t=byId.get(edge.target),gap=s.angle-t.angle;let c1,c2;if(gap>0){c1=polar(dimensions.cx,dimensions.cy,Math.max(20,s.radius*.66),s.angle-gap*.25);c2=polar(dimensions.cx,dimensions.cy,Math.max(20,t.radius*.66),t.angle+gap*.25)}else{const pastAngle=s.angle-Math.min(.18,Math.max(.06,Math.abs(gap)*.45));c1=polar(dimensions.cx,dimensions.cy,Math.max(20,s.radius*.70),pastAngle);c2=polar(dimensions.cx,dimensions.cy,Math.max(20,t.radius*.70),pastAngle)}return`M${s.x},${s.y}C${c1[0]},${c1[1]} ${c2[0]},${c2[1]} ${t.x},${t.y}`}
function citedEra(node){if(['战国','汉','魏晋南北朝','隋','唐','五代十国','宋','元'].includes(node.dynasty))return node.dynasty;const y=node.plotYear;if(y<=-222)return'战国';if(y<=220)return'汉';if(y<=589)return'魏晋南北朝';if(y<=618)return'隋';if(y<=907)return'唐';if(y<=979)return'五代十国';if(y<=1279)return'宋';return'元'}
function appendEdgeBatches(items,className='',colorMode='cited'){const groups=new Map();items.forEach(edge=>{const era=citedEra(byId.get(colorMode==='citing'?edge.source:edge.target));if(!groups.has(era))groups.set(era,[]);groups.get(era).push(edge)});groups.forEach((group,era)=>{const color=(dynastyMeta.get(era)||{}).color||dynastyColorTable[era]||'var(--foreground)';edgeGroup.append(make('path',{d:group.map(edgeCurve).join(''),class:`edge-line${className?' '+className:''}`,style:`color:${color}`,'data-color-era':era,'data-color-basis':colorMode,'data-direction':'history'}))})}
function nodeSegment(node){return isInner(node)?`M${node.x-4.5},${node.y-4.5}h9v9h-9Z`:`M${node.x-4.3},${node.y}a4.3,4.3 0 1,0 8.6,0a4.3,4.3 0 1,0 -8.6,0`}
function appendNodeBatches(items,className=''){const groups=new Map();items.forEach(node=>{const key=isInner(node)?'__inner':node.dynasty;if(!groups.has(key))groups.set(key,[]);groups.get(key).push(node)});groups.forEach((group,key)=>{for(let i=0;i<group.length;i+=240){const attrs={d:group.slice(i,i+240).map(nodeSegment).join(''),class:`node-batch${key==='__inner'?' inner':''}${className?' '+className:''}`};if(key!=='__inner')attrs.fill=(dynastyMeta.get(key)||{color:'var(--viz-series-2)'}).color;nodeGroup.append(make('path',attrs))}})}
function renderGraph(){if(!edgeGroup||!nodeGroup||!dimensions)return;const visibleNodes=nodes.filter(visibleNode),visibleEdges=state.edge?edges.filter(edge=>visibleNode(byId.get(edge.source))&&visibleNode(byId.get(edge.target))):[],connected=state.selected?connectedIds(state.selected):null;edgeGroup.replaceChildren();if(visibleEdges.length){appendEdgeBatches(visibleEdges,state.selected?'dimmed':'');if(state.selected){const activeEdges=visibleEdges.filter(edge=>edge.source===state.selected||edge.target===state.selected),selectedNode=byId.get(state.selected),colorMode=isInner(selectedNode)?'citing':'cited';if(activeEdges.length)appendEdgeBatches(activeEdges,'active',colorMode)}}nodeGroup.replaceChildren();appendNodeBatches(visibleNodes,state.selected?'dimmed':'');if(state.selected){const linked=visibleNodes.filter(node=>connected.has(node.id));appendNodeBatches(linked);const selected=byId.get(state.selected);if(selected&&visibleNode(selected)){const attrs=isInner(selected)?{x:selected.x-4.5,y:selected.y-4.5,width:9,height:9,rx:1}:{cx:selected.x,cy:selected.y,r:4.3};attrs.class='node-active';attrs.fill=isInner(selected)?'var(--viz-series-1)':(dynastyMeta.get(selected.dynasty)||{color:'var(--viz-series-2)'}).color;nodeGroup.append(make(isInner(selected)?'rect':'circle',attrs))}}}
function applyVisibility(){renderGraph()}
const nodeSortYear=n=>{const y=n.yearStart??n.plotYear??n.estimatedPlotYear;return typeof y==='number'?y:Infinity};
const personSortYear=person=>Math.min(...person.works.map(nodeSortYear),Infinity);
function renderSearchResults(raw,push){const q=raw.toLocaleLowerCase('zh-CN'),authorMatches=[...authorIndex.values()].filter(person=>person.name.toLocaleLowerCase('zh-CN').includes(q)).sort((a,b)=>personSortYear(a)-personSortYear(b)),workMatches=nodes.filter(n=>n.title.toLocaleLowerCase('zh-CN').includes(q)||n.author.toLocaleLowerCase('zh-CN').includes(q)||(n.aliases||'').toLocaleLowerCase('zh-CN').includes(q)).sort((a,b)=>nodeSortYear(a)-nodeSortYear(b));enterView({type:'search',id:raw,query:raw},push);searchInput.value=raw;if(!authorMatches.length&&!workMatches.length){detail.innerHTML=`${navigationHtml()}<h3>搜索结果</h3><p>没有找到“${esc(raw)}”。</p>`;return}const authorHtml=authorMatches.length?`<p class="tcr-meta">作者</p>${authorMatches.slice(0,20).map(person=>`<button type="button" class="search-result" data-search-author="${esc(person.name)}">${esc(person.name)} · ${esc(personDynasty(person))}</button>`).join('')}`:'',workHtml=workMatches.length?`<p class="tcr-meta">作品</p>${workMatches.slice(0,40).map(n=>`<button type="button" class="search-result" data-search-id="${esc(n.id)}">${nodeTitle(n)} · ${esc(kindLabel[n.type])}</button>`).join('')}`:'';detail.innerHTML=`${navigationHtml()}<h3>搜索结果 · ${authorMatches.length+workMatches.length}</h3>${authorHtml}${workHtml}${authorMatches.length>20||workMatches.length>40?'<p class="tcr-meta">结果较多，请输入更完整的题名或作者。</p>':''}`}
function runSearch(event){event?.preventDefault();const raw=searchInput.value.trim(),q=raw.toLocaleLowerCase('zh-CN');if(!q)return;const authorMatches=[...authorIndex.values()].filter(person=>person.name.toLocaleLowerCase('zh-CN').includes(q)),exactAuthor=authorMatches.find(person=>person.name.toLocaleLowerCase('zh-CN')===q),workMatches=nodes.filter(n=>n.title.toLocaleLowerCase('zh-CN').includes(q)||n.author.toLocaleLowerCase('zh-CN').includes(q)||(n.aliases||'').toLocaleLowerCase('zh-CN').includes(q));if(exactAuthor){showAuthor(exactAuthor.name);return}if(authorMatches.length===1&&!workMatches.some(n=>n.title.toLocaleLowerCase('zh-CN')===q)){showAuthor(authorMatches[0].name);return}if(!authorMatches.length&&workMatches.length===1){selectNode(workMatches[0]);return}renderSearchResults(raw,true)}
function draw(){const width=Math.max(320,Math.round(plot.getBoundingClientRect().width));if(width===lastDrawWidth&&dimensions)return;lastDrawWidth=width;const rOuter=Math.min(320,(width-144)/2),rInner=rOuter*.45,rEra=rOuter*.70,height=Math.round(rOuter*2+92),cx=width/2,cy=rOuter+43;dimensions={width,height,cx,cy};svg.setAttribute('viewBox',`0 0 ${width} ${height}`);svg.setAttribute('height',height);svg.replaceChildren(svg.querySelector('title'),svg.querySelector('desc'));assignPositions(cx,cy,rInner,rOuter);edgeGroup=make('g',{'aria-label':'引用曲线'});svg.append(edgeGroup);
const guides=make('g',{'aria-hidden':'true'}),ringStart=angleFor(-500),ringEnd=angleFor(1368);[rInner,rEra,rOuter].forEach(r=>{guides.append(make('path',{d:arcPath(cx,cy,r,ringStart,ringEnd),class:'ring'}))});[rInner,rOuter].forEach(r=>guides.append(make('path',{d:arcPath(cx,cy,r,ringStart,ringEnd),class:'time-arc'})));[-Math.PI/2,0,Math.PI/2,Math.PI].forEach(a=>{const p1=polar(cx,cy,rInner-8,a),p2=polar(cx,cy,rOuter+8,a);guides.append(make('line',{x1:p1[0],y1:p1[1],x2:p2[0],y2:p2[1],class:'guide'}))});
[{x:cx,y:cy-rOuter-20,a:'middle',t:'公元前500年'},{x:cx+rOuter+11,y:cy+4,a:'start',t:'公元元年'},{x:cx,y:cy+rOuter+27,a:'middle',t:'公元500年'},{x:cx-rOuter-11,y:cy+4,a:'end',t:'公元1000年'}].forEach(l=>{const t=make('text',{x:l.x,y:l.y,'text-anchor':l.a,class:'axis-label'});t.textContent=l.t;guides.append(t)});svg.append(guides);
const eraGroup=make('g',{'aria-label':'历史时期年代圈'}),narrowEraLabels=new Set(['周','汉','唐','宋','元']);eraPeriods.forEach((period,index)=>{const start=Math.max(-500,period.start),end=Math.min(1368,period.end);if(end<=start)return;const radius=rEra+(period.lane?6:-4),eraColor=(dynastyMeta.get(period.name)||{}).color||dynastyColorTable[period.name]||'var(--foreground)',colorStyle=`color:${eraColor}`,path=make('path',{d:arcPath(cx,cy,radius,angleFor(start),angleFor(end)),class:`era-segment${period.lane?' alt':''}`,style:colorStyle,'aria-label':period.label});const title=make('title');title.textContent=period.label;path.append(title);eraGroup.append(path);[start,end].forEach(year=>{const a=angleFor(year),p1=polar(cx,cy,radius-5,a),p2=polar(cx,cy,radius+5,a);eraGroup.append(make('line',{x1:p1[0],y1:p1[1],x2:p2[0],y2:p2[1],class:'era-tick',style:colorStyle}))});if(width>=520||narrowEraLabels.has(period.name)){const mid=angleFor((start+end)/2),labelRadius=radius+(period.lane?18:-17),p=polar(cx,cy,labelRadius,mid),textNode=make('text',{x:p[0],y:p[1]+4,'text-anchor':'middle',class:'era-label',style:colorStyle});textNode.textContent=period.name;eraGroup.append(textNode)}});svg.append(eraGroup);
nodeGroup=make('g',{'aria-label':'作品与典籍标记'});svg.append(nodeGroup);
const overlay=make('rect',{x:0,y:0,width,height,class:'nearest-overlay','data-chart-hit':'nearest-node','data-chart-hover-overlay':'cross-series','aria-hidden':'true'});overlay.addEventListener('pointermove',event=>{lastPointer={clientX:event.clientX,clientY:event.clientY};if(hoverFrame)return;hoverFrame=requestAnimationFrame(()=>{hoverFrame=0;const node=nearestNode(lastPointer);node?showTooltip(lastPointer,node):hideTooltip()})});overlay.addEventListener('pointerleave',()=>{if(hoverFrame)cancelAnimationFrame(hoverFrame);hoverFrame=0;hideTooltip()});overlay.addEventListener('click',event=>{const node=nearestNode(event);if(node)selectNode(node)});svg.append(overlay);renderGraph()}
function scheduleDraw(){if(drawFrame)return;drawFrame=requestAnimationFrame(()=>{drawFrame=0;draw()})}
const filterHost=root.querySelector('.dynasty-filters');filterHost.innerHTML=dynastyNames.map(name=>{const meta=dynastyMeta.get(name);return`<button type="button" data-dynasty="${esc(name)}" aria-pressed="true"><span class="swatch dynasty" style="--dynasty-color:${meta.color};--dynasty-shape:${meta.clip}" aria-hidden="true"></span>${esc(name)}</button>`}).join('');
root.querySelectorAll('[data-series]').forEach(button=>button.addEventListener('click',()=>{const series=button.getAttribute('data-series');state[series]=!state[series];button.setAttribute('aria-pressed',String(state[series]));applyVisibility()}));root.querySelectorAll('[data-dynasty]').forEach(button=>button.addEventListener('click',()=>{const dynasty=button.getAttribute('data-dynasty');state.dynasties[dynasty]=!state.dynasties[dynasty];button.setAttribute('aria-pressed',String(state.dynasties[dynasty]));applyVisibility()}));searchForm.querySelector('button').addEventListener('click',runSearch);searchInput.addEventListener('keydown',event=>{if(event.key==='Enter')runSearch(event)});detail.addEventListener('click',event=>{if(event.target.closest('[data-detail-back]')){goBack();return}if(event.target.closest('[data-detail-forward]')){goForward();return}const authorButton=event.target.closest('[data-search-author]');if(authorButton){showAuthor(authorButton.getAttribute('data-search-author'));return}const button=event.target.closest('[data-search-id]');if(button){const node=byId.get(button.getAttribute('data-search-id'));if(node)selectNode(node)}});new ResizeObserver(scheduleDraw).observe(plot);draw();
})()</script></section>'''

for key, value in {
    "__DATA_GZIP__": payload_gzip, "__BOOKS__": counts["books"], "__POEMS__": counts["poems"],
    "__EDGES__": counts["edges"], "__ANOMALIES__": counts["anomalies"],
}.items():
    fragment = fragment.replace(key, str(value))

# fragment 本身只用 var(--viz-series-*) 等自定义属性作画，不带任何取值来源；
# 直接把 fragment 当独立网页写出会因为没人定义这些变量而整页退化成黑白。
# 这里补上明暗两套取值（并声明 color-scheme 让 CSS light-dark() 生效），
# 让 网站/index.html 本身就是一份可离线打开、颜色齐全的页面。
PAGE_STYLE = '''<style>
:root{color-scheme:light dark;--background:#fff;--foreground:#171717;--card:#fff;--card-foreground:#171717;--popover:#fff;--popover-foreground:#171717;--muted-foreground:#6b7280;--border:#d9dde4;--destructive:#c2410c;--viz-series-1:#2583d8;--viz-series-2:#e76f51;--viz-series-3:#2a9d8f;--viz-series-4:#9b5de5;--viz-series-5:#d4a017;--viz-series-6:#c44569}
@media (prefers-color-scheme: dark){:root{--background:#181818;--foreground:#ffffff;--card:#242424;--card-foreground:#ffffff;--popover:#2d2d2d;--popover-foreground:#ffffff;--muted-foreground:#b8b8b8;--border:#5a5a5a;--destructive:#ff8549;--viz-series-1:#74b9ff;--viz-series-2:#ff9f43;--viz-series-3:#55efc4;--viz-series-4:#e77fba;--viz-series-5:#a29bfe;--viz-series-6:#ff8fa3}}
html,body{margin:0;background:var(--background);color:var(--foreground);font-family:"Noto Serif SC","Source Han Serif SC","Microsoft YaHei",sans-serif}
body{padding:8px}
</style>'''
standalone = f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>中国古诗词·引用环</title>
{PAGE_STYLE}
</head><body>{fragment}</body></html>'''

OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(standalone, encoding="utf-8")
for standalone_name in ("中国古诗词·引用环.html", "中国古代诗词典籍时间环.html"):
    (DEBUG_OUT_DIR / standalone_name).write_text(standalone, encoding="utf-8")
dark_qa = '<meta charset="utf-8"><style>:root{color-scheme:dark;--background:#181818;--foreground:#ffffff;--card:#242424;--card-foreground:#ffffff;--popover:#2d2d2d;--popover-foreground:#ffffff;--muted-foreground:#b8b8b8;--border:#5a5a5a;--destructive:#ff8549;--viz-series-1:#74b9ff;--viz-series-2:#ff9f43;--viz-series-3:#55efc4;--viz-series-4:#e77fba;--viz-series-5:#a29bfe}body{margin:16px;background:var(--background);font:14px Arial,sans-serif}.card{background:var(--card);color:var(--card-foreground);padding:16px;border-radius:8px}</style>\n' + fragment
(DEBUG_OUT_DIR / "tang-citation-rings-dark-fragment.html").write_text(dark_qa, encoding="utf-8")
(DEBUG_OUT_DIR / "tang-citation-rings-dark-360.html").write_text(
    dark_qa.replace("body{margin:16px;", "body{margin:16px;width:360px;", 1),
    encoding="utf-8",
)
(DEBUG_OUT_DIR / "tang-citation-rings-dark-736.html").write_text(
    dark_qa.replace("body{margin:16px;", "body{margin:16px;width:736px;", 1),
    encoding="utf-8",
)
print(json.dumps({"path": str(OUT), "anomaly_file": str(anomaly_path), "bytes": OUT.stat().st_size, "nodes": len(nodes), **counts}, ensure_ascii=False))
