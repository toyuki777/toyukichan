#!/usr/bin/env python3
"""material.json から1ページを生成。通信は --fetch / --fetch-all 指定時だけ行う。"""

import argparse
import copy
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import escape
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parent
MATERIAL = ROOT / "材料" / "material.json"
OUTPUT = ROOT / "site" / "index.html"
RSS = "https://note.com/toyuki777/rss"
MAGAZINES = "https://note.com/api/v2/creators/toyuki777/contents?kind=magazine&page={}"
NOTES = "https://note.com/api/v2/creators/toyuki777/contents?kind=note&page={}"
CREATOR = "https://note.com/api/v2/creators/toyuki777"
MEMBERSHIP = "https://note.com/toyuki777/membership"
JST = timezone(timedelta(hours=9))
MAX_PAGES = 400
CHAPTERS = (
    ("国試", "exam", "国家試験を学ぶ学生へ。", "解剖学・生理学などの基礎から、作業療法、症例問題の読み方、学習と復習まで。"),
    ("臨床", "practice", "在宅や訪問で働くリハビリ職・看護職・介護職へ。", "認知症や生活支援、災害リハ、多職種連携などを、評価・介入・見直しへつなぎます。"),
    ("経営", "management", "訪問看護・介護の事業所を運営する管理者へ。", "会計、業務の流れ、組織、戦略などを、仕事と医療・介護の場面から考えます。"),
)
TOPICS = tuple(chapter[0] for chapter in CHAPTERS) + ("その他",)


def text(value):
    return escape(str(value), quote=True)


def safe_url(value):
    value = str(value)
    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.netloc or parts.username or parts.password:
        raise ValueError("https のURLが必要です")
    return text(value)


def local_image(value):
    """画像は site/img 内の既存ファイルだけを使う。外部URLに戻さない。"""
    if not isinstance(value, str) or not value.startswith("img/"):
        return ""
    path = (OUTPUT.parent / value).resolve()
    if not path.is_relative_to((OUTPUT.parent / "img").resolve()) or not path.is_file():
        return ""
    return text(value)


def chapter_icon(topic):
    drawings = {
        "国試": '<path class="icon-fill" d="M10 16q12-5 22 2 10-7 22-2v32q-12-4-22 2-10-6-22-2Z"/><path d="M32 18v32M16 25l9 2m-9 6 9 2M41 34l12-20 5 3-12 20-7 5Z"/><path d="m50 19 5 3"/>',
        "臨床": '<path class="icon-fill" d="m7 30 19-17 19 17v24H12V30"/><path d="m5 31 21-19 20 18M19 54V39h13v15"/><circle cx="49" cy="36" r="5"/><path d="M41 55v-6a8 8 0 0 1 16 0v6M22 25h8m-4-4v8"/>',
        "経営": '<rect class="icon-fill" x="10" y="9" width="42" height="29" rx="4"/><path d="M18 29v-7m11 7V17m11 12V14M22 38l-5 7m24-7 5 7M25 52h14"/><circle cx="15" cy="49" r="5"/><circle cx="48" cy="49" r="5"/><path d="M6 60v-2a9 9 0 0 1 18 0v2m15 0v-2a9 9 0 0 1 18 0v2"/>',
    }
    return '<svg class="chapter-icon" viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">{}</svg>'.format(drawings[topic])


def article_date(value):
    try:
        result = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return result if result.tzinfo else result.replace(tzinfo=timezone.utc)


def article_chapter(title):
    return next((topic for topic in TOPICS[:3] if topic + "の旅" in title), "その他")


def article_key(article):
    return article.get("キー") or urlsplit(article["URL"]).path.rstrip("/").rsplit("/", 1)[-1]


def recent_articles(material):
    """新しいキーのない材料でも、従来のRSSの記事から表示できる。"""
    articles = material.get("新着30件") or [
        {"タイトル": a["title"], "URL": a["url"], "日付": a["date"],
         "画像": a.get("image", ""), "画像ローカル": a.get("image_local", ""),
         "スキ": 0, "章": article_chapter(a["title"])}
        for a in material["新着"]
    ]
    return sorted(articles, key=lambda a: article_date(a["日付"]), reverse=True)[:30]


def validate_count(value):
    if type(value) is not int or value < 0:
        raise ValueError("件数は0以上の整数で指定してください")


def validate_articles(articles):
    if not isinstance(articles, list):
        raise ValueError("記事は一覧で指定してください")
    for article in articles:
        if not isinstance(article["タイトル"], str) or not article["タイトル"]:
            raise ValueError("記事タイトルが空です")
        safe_url(article["URL"])
        article_date(article["日付"])
        if not isinstance(article["画像"], str):
            raise ValueError("画像のURLは文字列で指定してください")
        if article["画像"]:
            safe_url(article["画像"])
        validate_count(article["スキ"])
        if article["章"] not in TOPICS:
            raise ValueError("記事の章が不正です")


def find_magazine(material, prefix):
    matches = [m for m in material["マガジン"] if m["name"].startswith(prefix)]
    if len(matches) != 1:
        raise ValueError("マガジンを一意に選べません: " + prefix)
    return matches[0]


def magazine_link(magazine):
    return ('<a href="{}"><span>{}</span><span class="count">{}本</span></a>'
            .format(safe_url(magazine["url"]), text(magazine["name"]), text(magazine["count"])))


def validate(material):
    for key in ("名前", "紹介文", "url", "アイコン"):
        if not isinstance(material["note"][key], str) or not material["note"][key]:
            raise ValueError("note の情報が不足しています: " + key)
    for value in (material["note"]["url"], material["note"]["アイコン"], material["x"], material["instagram"]):
        safe_url(value)
    if not material["マガジン"] or not material["新着"]:
        raise ValueError("マガジンまたは新着が空です")
    for magazine in material["マガジン"]:
        if not magazine["name"] or not isinstance(magazine["description"], str):
            raise ValueError("マガジンの情報が不足しています")
        if type(magazine["count"]) is not int or magazine["count"] < 0:
            raise ValueError("マガジンの本数が不正です")
        safe_url(magazine["url"])
    for article in material["新着"]:
        if not article["title"]:
            raise ValueError("記事タイトルが空です")
        safe_url(article["url"])
        article_date(article["date"])
        if article.get("image"):
            safe_url(article["image"])
    for key in ("公開記事数", "フォロワー数"):
        if key in material:
            validate_count(material[key])
    for key in ("新着30件", "スキの多い記事"):
        if key in material:
            validate_articles(material[key])
    if "章ごとの記事数" in material:
        for topic, count in material["章ごとの記事数"].items():
            if topic not in TOPICS:
                raise ValueError("記事数の章が不正です")
            validate_count(count)
    for key in ("章ごとの新着", "章ごとのスキの多い記事"):
        for topic, articles in material.get(key, {}).items():
            if topic not in TOPICS:
                raise ValueError("記事一覧の章が不正です")
            validate_articles(articles)
    books = material.get("本", [])
    if not isinstance(books, list):
        raise ValueError("本は一覧で指定してください")
    for book in books:
        if not isinstance(book, dict):
            raise ValueError("本の情報が不正です")
        for key in ("title", "url", "image", "紹介"):
            if not isinstance(book.get(key), str):
                raise ValueError("本の情報は文字列で指定してください: " + key)
        safe_url(book["url"])
        safe_url(book["image"])


def download(url):
    request = Request(url, headers={"User-Agent": "ToyukichanLP/1.0", "Accept": "application/json, application/rss+xml, */*"})
    with urlopen(request, timeout=20) as response:
        return response.read()


def fetch_articles():
    root = ET.fromstring(download(RSS))
    articles = []
    for item in root.findall("./channel/item"):
        image = ""
        for child in item:
            tag = child.tag.rsplit("}", 1)[-1]
            if tag in ("thumbnail", "content"):
                candidate = child.get("url") or (child.text or "").strip()
                if candidate.startswith("https://"):
                    image = candidate
                    break
            if tag == "enclosure" and child.get("type", "").startswith("image/"):
                image = child.get("url", "")
        articles.append({
            "title": item.findtext("title", ""),
            "url": item.findtext("link", ""),
            "date": item.findtext("pubDate", ""),
            "image": image,
        })
    if not articles:
        raise ValueError("RSS に記事がありません")
    return sorted(articles, key=lambda a: article_date(a["date"]), reverse=True)[:25]


def fetch_magazines():
    magazines = []
    seen = set()
    page = 1
    while True:
        data = json.loads(download(MAGAZINES.format(page)))["data"]
        if type(data["isLastPage"]) is not bool or not isinstance(data["contents"], list):
            raise ValueError("マガジン一覧の形式が変わっています")
        added = 0
        for content in data["contents"]:
            magazine = content.get("magazine", content)
            key = magazine["key"]
            if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9]+", key):
                raise ValueError("マガジンのキーが不正です")
            if key in seen:
                continue
            seen.add(key)
            added += 1
            magazines.append({
                "name": magazine["name"],
                "url": "https://note.com/toyuki777/m/" + key,
                "count": magazine["noteCount"],
                "description": magazine.get("description") or "",
            })
        if data["isLastPage"]:
            break
        if not added:
            raise ValueError("マガジン一覧のページが進まないため更新を中止しました")
        page += 1
    return magazines


def fetch_counts():
    data = json.loads(download(CREATOR))["data"]
    counts = {"公開記事数": data["noteCount"], "フォロワー数": data["followerCount"]}
    for value in counts.values():
        validate_count(value)
    return counts


def fetch_notes(fetch_all=False):
    """ページ途中の失敗・上限到達では結果を返さず、元の集計を残す。"""
    articles = {}
    limit = MAX_PAGES if fetch_all else 10
    for page in range(1, limit + 1):
        if page > 1:
            time.sleep(0.2)
        data = json.loads(download(NOTES.format(page)))["data"]
        if type(data["isLastPage"]) is not bool or not isinstance(data["contents"], list):
            raise ValueError("記事一覧の形式が変わっています")
        added = 0
        for content in data["contents"]:
            key = content["key"]
            if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9]+", key):
                raise ValueError("記事のキーが不正です")
            article = {
                "キー": key, "タイトル": content["name"], "URL": content["noteUrl"],
                "日付": article_date(content["publishAt"]).isoformat(),
                "画像": content.get("eyecatch") or "", "スキ": content["likeCount"],
                "章": article_chapter(content["name"]),
            }
            validate_articles([article])
            if key not in articles:
                articles[key] = article
                added += 1
        if data["isLastPage"]:
            break
        if not added:
            raise ValueError("記事一覧のページが進まないため更新を中止しました")
    else:
        if fetch_all:
            raise ValueError("記事一覧が{}ページで終わらないため更新を中止しました".format(MAX_PAGES))
    if not articles:
        raise ValueError("API に記事がありません")
    return sorted(articles.values(), key=lambda a: (article_date(a["日付"]), article_key(a)), reverse=True)


def merge_recent(previous, incoming, limit):
    by_key = {article_key(a): copy.deepcopy(a) for a in previous}
    for article in incoming:
        merged = {**by_key.get(article_key(article), {}), **article}
        by_key[article_key(article)] = merged
    return sorted(by_key.values(), key=lambda a: (article_date(a["日付"]), article_key(a)), reverse=True)[:limit]


def popular_articles(articles, limit):
    return sorted(articles, key=lambda a: (a["スキ"], article_date(a["日付"]), article_key(a)), reverse=True)[:limit]


def article_updates(material, articles, fetch_all, fetched_at):
    # 全件取得では現在の一覧から作り直し、削除された記事も集計から外す。
    recent = merge_recent([], articles, 30)
    previous_images = {article_key(a): a for a in recent_articles(material)}
    for article in recent:
        previous = previous_images.get(article_key(article), {})
        if previous.get("画像ローカル"):
            article["画像ローカル"] = previous["画像ローカル"]
    updates = {"新着30件": recent}
    chapters = copy.deepcopy(material.get("章ごとの新着", {}))
    for topic in TOPICS:
        selected = [a for a in articles if a["章"] == topic]
        if fetch_all or selected:
            chapters[topic] = merge_recent([] if fetch_all else chapters.get(topic, []), selected, 8)
    updates["章ごとの新着"] = chapters
    if fetch_all:
        updates.update({
            "章ごとの記事数": {topic: sum(a["章"] == topic for a in articles) for topic in TOPICS},
            "章ごとのスキの多い記事": {
                topic: popular_articles([a for a in articles if a["章"] == topic], 8) for topic in TOPICS
            },
            "スキの多い記事": popular_articles(articles, 10),
            "全記事取得日時": fetched_at,
        })
    return updates


def fetch_article_images(articles):
    """APIの画像URLを再利用。6件のダウンロードがそろうまで保存しない。"""
    localized = copy.deepcopy(articles[:6])
    downloads = []
    for article in localized:
        article.pop("画像ローカル", None)
        if not article["画像"]:
            continue
        key = article_key(article)
        if not re.fullmatch(r"[A-Za-z0-9]+", key):
            raise ValueError("画像に使う記事のキーが不正です")
        image_url = article["画像"].split("?", 1)[0] + "?fit=bounds&format=jpeg&quality=85&width=960"
        safe_url(image_url)
        image_bytes = download(image_url)
        if not image_bytes.startswith(b"\xff\xd8\xff"):
            raise ValueError("JPEG画像ではありません: " + key)
        relative = "img/new_{}.jpg".format(key)
        downloads.append((OUTPUT.parent / relative, image_bytes))
        article["画像ローカル"] = relative
    for path, image_bytes in downloads:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        try:
            temporary.write_bytes(image_bytes)
            temporary.replace(path)
        finally:
            if temporary.exists():
                temporary.unlink()
    return localized


def refreshed(material, fetch_all=False):
    candidate = copy.deepcopy(material)
    # RSS・マガジン・総数・記事APIをそれぞれ最後まで取得してから採用する。
    def rss_update():
        previous = {article_key(a): a for a in recent_articles(material)}
        articles = fetch_articles()
        for article in articles:
            old = previous.get(article_key({"URL": article["url"]}), {})
            if old.get("画像"):
                article["image"] = old["画像"]
            if old.get("画像ローカル"):
                article["image_local"] = old["画像ローカル"]
        return {"新着": articles}

    def magazines_update():
        magazines = fetch_magazines()
        return {"マガジン": magazines, "note": {**candidate["note"], "マガジン数": len(magazines)}}

    sources = (
        ("RSS", rss_update),
        ("マガジン一覧", magazines_update),
        ("公開記事数・フォロワー数", fetch_counts),
        ("記事API", lambda: article_updates(candidate, fetch_notes(fetch_all), fetch_all, datetime.now(JST).isoformat(timespec="seconds"))),
    )
    updated = False
    for label, fetch in sources:
        try:
            changes = fetch()
            trial = {**candidate, **changes}
            render(trial)
        except Exception as error:
            print("{}を更新できなかったため、この項目は前の材料を残します: {}".format(label, error), file=sys.stderr)
        else:
            candidate = trial
            updated = True
    try:
        images = {article_key(a): a for a in fetch_article_images(recent_articles(candidate))}
    except Exception as error:
        print("新着画像を更新できなかったため、保存済みの画像を使います: {}".format(error), file=sys.stderr)
    else:
        if candidate.get("新着30件"):
            candidate["新着30件"] = [images.get(article_key(a), a) for a in candidate["新着30件"]]
        else:
            for article in candidate["新着"]:
                localized = images.get(article_key({"URL": article["url"]}))
                if localized is not None:
                    article.pop("image_local", None)
                    if localized.get("画像ローカル"):
                        article["image_local"] = localized["画像ローカル"]
    if updated:
        candidate["取得日時"] = datetime.now(JST).isoformat(timespec="seconds")
    validate(candidate)
    return candidate


CSS = """
:root{color-scheme:light;--paper:#fff9ef;--ink:#233344;--muted:#56616b;--line:#d7cfc3;--pink:#f8d6da;--teal:#d9ece4;--yellow:#f6e5ab;--white:#fffefd;--serif:"Hiragino Mincho ProN","Yu Mincho",serif;--sans:"Hiragino Sans","Yu Gothic",sans-serif}
*{box-sizing:border-box}
html{font-size:16px;scroll-padding-top:24px}
body{margin:0;background:var(--paper);color:var(--ink);font-family:var(--sans);line-height:1.85;overflow-wrap:anywhere}
a{color:inherit;text-decoration:underline;text-underline-offset:.25em;text-decoration-thickness:1px;touch-action:manipulation}
a:hover{text-decoration-thickness:2px}
a:active{background-color:var(--pink)}
a:focus-visible,summary:focus-visible{outline:3px solid var(--ink);outline-offset:5px}
img{display:block;max-width:100%;height:auto}
h1,h2,h3,p{margin:0}
h1,h2,h3{line-height:1.55}
h1,h2,h3{font-family:var(--serif);font-weight:600}
h1{font-size:clamp(1.8rem,4vw,2.6rem);letter-spacing:.06em}
h2{font-size:clamp(1.65rem,3vw,2.1rem);letter-spacing:.04em}
h3{font-size:1.15rem}
.wrap{width:min(100% - 40px,1160px);margin-inline:auto}
.skip{position:absolute;top:8px;left:12px;padding:8px 16px;background:var(--white);z-index:2;transform:translateY(-180%)}
.skip:focus{transform:none}
.masthead{display:flex;align-items:center;justify-content:space-between;gap:16px;min-height:80px}
.masthead p{font-family:var(--serif);letter-spacing:.05em}
.masthead a{padding:8px 0;white-space:nowrap}
.hero{padding-bottom:36px}
.hero-art{width:100%;aspect-ratio:1600/532;object-fit:contain;border:1px solid #eddfd2;border-radius:18px;background:#fff8ef}
.hero-body{padding-top:32px}
.identity{display:flex;align-items:center;gap:18px}
.avatar{width:64px;height:64px;border-radius:50%;background:var(--pink);object-fit:cover;border:3px solid var(--white)}
.lead{font-family:var(--serif);font-size:clamp(1.3rem,2.5vw,1.65rem);line-height:1.85;margin:20px 0 24px;max-width:32em}
.stats{grid-column:1/-1;display:flex;flex-wrap:wrap;gap:8px 24px;list-style:none;padding:16px 18px;margin:24px 0;background:var(--white);border:1px solid var(--line);border-radius:10px}
.stats li{white-space:nowrap}
.stats strong{font-family:var(--serif);font-size:1.2rem;font-weight:600}
.choose{color:var(--muted);margin-bottom:14px}
.routes{display:grid;grid-template-columns:1fr;gap:12px;list-style:none;margin:0;padding:0}
.routes li{min-width:0}
.exam{--chapter-color:#76424f;--chapter-tint:#fbe9e9;--illustration-fill:#f8d6da;--chapter-border:#d2a3ab}
.practice{--chapter-color:#285b59;--chapter-tint:#e7f2ec;--illustration-fill:#c4e2d7;--chapter-border:#9ebfb2}
.management{--chapter-color:#6e5420;--chapter-tint:#fcf1d2;--illustration-fill:#f6e5ab;--chapter-border:#cab879}
.route{display:grid;grid-template-columns:54px 1fr 16px;gap:16px;align-items:center;padding:17px 20px;background:var(--chapter-tint);border:1px solid var(--chapter-border);border-radius:14px;text-decoration:none;box-shadow:0 3px 0 var(--chapter-border)}
.chapter-icon{display:block;width:64px;height:64px;flex:none;color:var(--chapter-color)}
.icon-fill{fill:var(--illustration-fill)}
.route .chapter-icon{width:54px;height:54px}
.route-label{display:block}
.route-label span{display:block;font-size:1rem;color:var(--chapter-color)}
.route strong{display:block;font-family:var(--serif);font-size:1.4rem;font-weight:600;letter-spacing:.04em}
.route-label small{display:block;color:var(--chapter-color);font-size:.9rem}
.route:after{content:"";width:9px;height:9px;border-top:2px solid var(--chapter-color);border-right:2px solid var(--chapter-color);transform:rotate(45deg)}
.route:hover{border-color:var(--chapter-color);box-shadow:0 3px 0 var(--chapter-color)}
.route:active{background:var(--illustration-fill);box-shadow:none;transform:translateY(2px)}
.onpage{display:flex;flex-wrap:wrap;gap:8px 24px;padding:16px 0;border-top:1px solid var(--line);border-bottom:1px solid var(--line)}
.onpage a{display:inline-flex;align-items:center;min-height:44px;padding:4px 0}
.chapters{padding:40px 0 8px;display:grid;gap:24px}
.chapter{padding:28px 24px;background:var(--chapter-tint);border:1px solid var(--chapter-border);border-radius:16px}
.chapter-title{display:flex;align-items:center;gap:18px;margin-bottom:22px}
.chapter-heading{color:var(--ink)}
.chapter-heading span{display:block;font-family:var(--sans);font-size:1rem;font-weight:400;color:var(--chapter-color);margin-bottom:3px;letter-spacing:0}
.chapter-copy{max-width:40em;margin-bottom:18px}
.chapter-book{margin:0 0 18px}
.entry,.book-link,.membership>a{display:inline-flex;align-items:center;justify-content:center;min-height:48px;padding:10px 18px;border:1px solid var(--chapter-color,var(--ink));border-radius:8px;background:var(--white);text-decoration:none;font-weight:600;line-height:1.6}
.entry{color:var(--chapter-color);margin-bottom:24px}
.entry:hover,.book-link:hover,.membership>a:hover{box-shadow:0 2px 0 currentColor;text-decoration:underline}
.entry:active,.book-link:active,.membership>a:active{background:var(--pink);box-shadow:none}
details{border:1px solid var(--chapter-border,var(--line));border-radius:10px;background:var(--white)}
summary{padding:16px 18px;cursor:pointer;font-weight:600;min-height:56px;border-radius:9px}
summary::marker{color:var(--chapter-color,var(--ink))}
summary:hover{background:var(--chapter-tint,var(--paper))}
summary:active{background:var(--illustration-fill,var(--pink))}
details[open] summary{border-bottom:1px solid var(--chapter-border,var(--line));border-radius:9px 9px 0 0}
.shelves{list-style:none;padding:0 18px;margin:0}
.shelves li+li{border-top:1px solid var(--line)}
.shelves a{display:flex;align-items:baseline;justify-content:space-between;gap:16px;padding:14px 0;min-height:48px}
.shelves a>span:first-child{min-width:0}
.count{color:var(--muted);white-space:nowrap;font-size:1rem;font-weight:400;text-decoration:none}
.section{padding:48px 0;border-bottom:1px solid var(--line)}
.section-intro{margin-top:14px;color:var(--muted);max-width:40em}
.reading{padding:28px 24px;background:#f5efdf;border:1px solid #ddd1b6;border-radius:16px}
.depths{list-style:none;padding:0;margin:28px 0 0;display:grid;grid-template-columns:1fr;gap:40px}
.depths li{position:relative;min-width:0;padding-left:24px;border-left:2px solid #b8b1a0}
.depths li+li:before{content:"";position:absolute;left:calc(50% - 5px);top:-28px;width:10px;height:10px;border-right:2px solid #716b5d;border-bottom:2px solid #716b5d;transform:rotate(45deg)}
.depths li:first-child{border-color:#407150}
.depths li:nth-child(2){border-color:#37678d}
.depths li:last-child{border-color:#9b6029}
.depths a{display:inline-flex;align-items:center;min-height:44px;padding:4px 0;font-family:var(--serif);font-weight:600;font-size:1.3rem}
.depths p{margin:6px 0 10px}
.depths .index-name{font-size:1rem;color:var(--muted)}
.books{list-style:none;padding:0;margin:28px 0 0;display:grid;gap:24px}
.book{display:grid;grid-template-columns:minmax(0,1fr);align-content:start;gap:24px;padding:28px 24px;background:var(--white);border:1px solid var(--line);border-radius:14px}
.book-cover{width:140px;aspect-ratio:326/522;object-fit:contain;box-shadow:3px 5px 10px #23334420;align-self:start}
.book h3{font-size:1.25rem;line-height:1.7}
.book-subtitle{margin-top:12px;color:var(--muted)}
.book-intro{margin:18px 0 24px;white-space:pre-line}
.book-link{font-size:1rem}
.posts{list-style:none;padding:0;margin:28px 0 0;display:grid;grid-template-columns:minmax(0,1fr);gap:24px}
.posts li{min-width:0;background:var(--white);border:1px solid var(--line);border-radius:14px;overflow:hidden}
.post-link{display:flex;flex-direction:column;height:100%;text-decoration:none}
.post-link>div{padding:20px 22px 24px}
.posts time{color:var(--muted);font-size:1rem;display:block;margin-bottom:10px}
.posts h3{font-size:1.1rem;line-height:1.85;text-decoration:underline;text-underline-offset:.25em;text-decoration-thickness:1px}
.article-title,.posts h3{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;line-clamp:2;overflow:hidden;overflow-wrap:anywhere;min-width:0}
.chapter-articles{margin-bottom:24px}
.chapter-articles h3{margin-bottom:8px}
.article-list{list-style:none;padding:0;margin:0}
.article-list li+li{border-top:1px solid var(--line)}
.article-row{display:flex;gap:14px;padding:14px 0;min-width:0}
.article-main{flex:1;min-width:0}
.article-meta{display:flex;align-items:baseline;flex-wrap:wrap;gap:4px 12px;margin-bottom:4px;color:var(--muted);font-size:.9rem}
.article-title{line-height:1.85}
.chapter-mark{display:inline-block;padding:0 8px;color:var(--chapter-color,var(--muted));background:var(--chapter-tint,var(--paper));border:1px solid var(--chapter-border,var(--line));border-radius:8px;white-space:nowrap}
.rank{flex:none;min-width:2ch;color:var(--muted);font-family:var(--serif);font-size:1.2rem;text-align:right;line-height:1.55}
.more-posts{margin-top:24px}
.more-posts>.article-list{padding:0 18px}
.popular-list{margin-top:28px}
.post-image{width:100%;aspect-ratio:16/9;object-fit:contain;background:var(--white);border-bottom:1px solid var(--line)}
.post-link:hover{background:#fff4ed}
.post-link:hover h3{text-decoration-thickness:2px}
.post-link:active{background:var(--pink)}
.posts li:focus-within{outline:3px solid var(--ink);outline-offset:5px}
.post-link:focus-visible{outline:none}
.extras{display:grid;gap:32px}
.extras p{margin:16px 0 20px;max-width:38em}
.extras .shelves{padding:0}
.membership{align-self:start;padding:28px 24px;background:#fbe9e9;border:1px solid #d2a3ab;border-radius:14px}
.membership h2{font-size:1.5rem}
.all-shelves{margin-top:32px}
footer{background:var(--ink);color:var(--paper);margin-top:40px;padding:36px 0}
.footer-inner{display:flex;align-items:center;justify-content:space-between;gap:20px;flex-wrap:wrap}
.footer-inner>p{font-family:var(--serif);font-size:1.25rem}
.footer-links{display:flex;flex-wrap:wrap;gap:8px 24px}
.footer-links a{display:inline-flex;align-items:center;min-height:44px;padding:8px 0}
footer a:focus-visible{outline-color:var(--yellow)}
footer a:active{background:#435366}
.source-date{font-size:.9rem;margin-top:20px;color:#e2dfd6}
@media(min-width:700px){.routes{grid-template-columns:repeat(3,minmax(0,1fr));gap:20px}.route{grid-template-columns:54px 1fr 10px;padding:22px 18px;gap:12px}.chapter{padding:36px;display:grid;grid-template-columns:230px minmax(0,1fr);gap:32px}.chapter-title{display:block;margin:0}.chapter-title>.chapter-icon{width:72px;height:72px;margin-bottom:20px}.chapter-copy{margin-top:0}.depths{grid-template-columns:repeat(3,minmax(0,1fr));gap:36px;margin-top:36px}.depths li{padding:0;border-left:0}.depths li+li:before{left:-25px;top:17px;transform:rotate(-45deg)}.reading{padding:36px}.book{grid-template-columns:140px minmax(0,1fr);gap:28px;padding:28px}.posts{grid-template-columns:repeat(2,minmax(0,1fr))}.extras{grid-template-columns:1.4fr 1fr;gap:48px}.section{padding:56px 0}}
@media(min-width:1100px){.hero-body{display:grid;grid-template-columns:auto minmax(0,1fr);column-gap:48px;padding-top:36px}.hero-body .identity{grid-column:1;align-self:start}.hero-body .lead{grid-column:2;margin:0;align-self:center;max-width:24em}.hero-body .choose{grid-column:1/-1;margin-top:28px}.hero-body nav{grid-column:1/-1}.route{padding:24px}.books{grid-template-columns:repeat(2,minmax(0,1fr))}.posts{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media(max-width:699px){.masthead{min-height:68px;gap:12px}.hero-art{max-width:none;width:calc(100% + 40px);margin-inline:-20px;border-radius:12px}.hero-body{padding-top:24px}.avatar{width:56px;height:56px}.identity{gap:14px}.onpage{gap:8px 24px}.chapters{padding-top:32px;gap:20px}.chapter{padding:24px 20px}.shelves{padding:0 14px}.shelves a{gap:12px}.reading{padding:26px 20px}.book{padding:24px 20px}.book-cover{justify-self:center}.membership{padding:26px 20px}.source-date{line-height:1.8}}
@media(prefers-reduced-motion:reduce){*,*:before,*:after{animation:none!important;transition:none!important;scroll-behavior:auto!important}}
"""


def display_title(title):
    """一覧に出すタイトル。先頭の【…】（シリーズの名前）を外す。外すと空になるときは元のまま。"""
    stripped = re.sub(r"^\s*【[^】]*】\s*", "", title)
    return stripped or title


def article_badge(article):
    css_class = next((c[1] for c in CHAPTERS if c[0] == article["章"]), "")
    return '<span class="chapter-mark {}">{}</span>'.format(css_class, text(article["章"]))


def article_rows(articles, *, dates=False, badges=False, likes=False, ranked=False):
    rows = []
    for number, article in enumerate(articles, 1):
        meta = []
        if dates:
            date = article_date(article["日付"]).astimezone(JST)
            meta.append('<time datetime="{}">{}</time>'.format(date.isoformat(), date.strftime("%Y.%m.%d")))
        if badges:
            meta.append(article_badge(article))
        rank = '<span class="rank" aria-hidden="true">{}</span>'.format(number) if ranked else ""
        rows.append('<li class="article-row">{rank}<div class="article-main"><div class="article-meta">{meta}</div><a class="article-title" href="{url}">{title}</a></div></li>'.format(
            rank=rank, meta="".join(meta), url=safe_url(article["URL"]), title=text(display_title(article["タイトル"]))))
    return "\n".join(rows)


def updated_date_html(material):
    value = material.get("取得日時")
    if not value:
        return ""
    date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if date.tzinfo is None:
        date = date.replace(tzinfo=JST)
    date = date.astimezone(JST)
    return '<p class="source-date">最終更新：<time datetime="{}">{}</time>（日本時間）</p>'.format(date.isoformat(), date.strftime("%Y-%m-%d %H:%M"))


def render(material):
    validate(material)
    note = material["note"]
    title = note["名前"] + "｜国試・臨床・経営の旅"
    # プロフィールの最後の文を短い紹介に使い、肩書きは載せない。
    intro = note["紹介文"].rstrip("。").rsplit("。", 1)[-1] + "。"
    description = intro + "国試・臨床・経営の3つの入口から、noteの記事とマガジンを探せます。"
    routes = []
    chapters = []
    books = material.get("本", [])
    stats = []
    article_count = material.get("公開記事数", note.get("記事数"))
    if article_count is not None:
        stats.append('<li>公開記事 <strong>{:,}本</strong></li>'.format(article_count))
    stats.append('<li>マガジン <strong>{:,}冊</strong></li>'.format(len(material["マガジン"])))
    stats.append('<li>毎日更新</li>')
    stats_html = '<ul class="stats" aria-label="noteの公開情報">{}</ul>'.format("".join(stats))
    used = set()
    for number, (topic, css_class, audience, copy_text) in enumerate(CHAPTERS, 1):
        label = topic + "の旅"
        entry = find_magazine(material, "第{}章 {}｜入口・代表3本".format(number, label))
        used.add(entry["url"])
        shelves = sorted([m for m in material["マガジン"] if m["name"].startswith(label + " ")], key=lambda m: m["name"])
        if topic == "経営":
            shelves += [m for m in material["マガジン"] if m["name"].startswith("特別実践教材｜経営の旅")]
        used.update(m["url"] for m in shelves)
        icon = chapter_icon(topic)
        count_html = '<small>マガジン {:,}冊</small>'.format(len(shelves) + 1)
        routes.append('<li class="{}"><a class="route" href="{}">{}<span class="route-label"><span>第{}章</span><strong>{}</strong>{}</span></a></li>'.format(css_class, safe_url(entry["url"]), icon, number, label, count_html))
        shelf_html = "\n".join("<li>" + magazine_link(m) + "</li>" for m in [entry] + shelves)
        magazine_count = len(shelves) + 1
        magazine_articles = sum(m["count"] for m in [entry] + shelves)
        chapter_articles = []
        for key, heading, is_popular in (("章ごとの新着", "この章の新着", False), ("章ごとのスキの多い記事", "この章で最近スキの多い記事", True)):
            selected = material.get(key, {}).get(topic, [])[:5]
            if selected:
                chapter_articles.append('<div class="chapter-articles"><h3>{}</h3><ol class="article-list">{}</ol></div>'.format(
                    heading, article_rows(selected, dates=not is_popular, likes=is_popular)))
        chapter_books = ""
        if topic == "国試":
            chapter_books = "\n".join(
                '<p class="chapter-book"><a href="{}">{}</a></p>'.format(safe_url(book["url"]), text(book["title"]))
                for book in books if book.get("章") == "国試"
            )
        chapters.append('''<section class="chapter {css_class}" id="{css_class}" aria-labelledby="{css_class}-title">
<div class="chapter-title">{drawing}<h2 class="chapter-heading" id="{css_class}-title"><span>第{number}章</span>{label}</h2></div>
<div><p class="chapter-copy">{audience}<br>{copy_text}</p>
{chapter_books}
<a class="entry" href="{url}">入口・代表3本を読む</a>
{chapter_articles}
<details><summary>この章のマガジン（{magazine_count}冊・{magazine_articles:,}本）を見る</summary><ul class="shelves">{shelf_html}</ul></details></div>
</section>'''.format(css_class=css_class, drawing=icon, number=number, label=label, audience=audience, copy_text=copy_text, chapter_books=chapter_books, url=safe_url(entry["url"]), shelf_html=shelf_html, chapter_articles="\n".join(chapter_articles), magazine_count=magazine_count, magazine_articles=magazine_articles))

    books_html = ""
    books_nav = ""
    if books:
        book_items = []
        for book in books:
            cover = local_image(book.get("image_local"))
            cover_html = '<img class="book-cover" src="{}" alt="{}" loading="lazy" width="326" height="522">'.format(cover, text(book["title"])) if cover else ""
            book_items.append('''<li class="book">
{cover}
<div><h3>{title}</h3><p class="book-subtitle">{subtitle}</p>
<p class="book-intro">{intro}</p><a class="book-link" href="{url}">Amazon で見る</a></div>
</li>'''.format(cover=cover_html, title=text(book["title"]), subtitle=text(book.get("subtitle", "")), intro=text(book["紹介"]), url=safe_url(book["url"])))
        books_html = '<section id="books" class="section" aria-labelledby="books-title"><h2 id="books-title">Kindle の本</h2><ul class="books">{}</ul></section>'.format("\n".join(book_items))
        books_nav = '<a href="#books">本</a>'

    depths = []
    for mark, depth, explanation in (("🟢", "入門", "問題を知る"), ("🔵", "詳説", "仕組みと評価を理解する"), ("🟠", "実践", "判断・介入・見直しを考える")):
        magazine = find_magazine(material, "補助索引｜" + depth)
        used.add(magazine["url"])
        depths.append('<li><a href="{}">{} {}</a><p>{}</p><span class="index-name">{}</span></li>'.format(safe_url(magazine["url"]), mark, depth, explanation, text(magazine["name"])))

    posts = []
    recent = recent_articles(material)
    for article in recent[:6]:
        date = article_date(article["日付"]).astimezone(JST)
        heading = article["タイトル"]
        image = ''
        image_path = local_image(article.get("画像ローカル"))
        if image_path:
            image = '<img class="post-image" src="{}" alt="" loading="lazy" width="960" height="540">'.format(image_path)
        posts.append('''<li><a class="post-link {image_class}" href="{url}">{image}<div>
<time datetime="{iso}">{date}</time><h3>{heading}</h3></div></a></li>'''.format(image_class="post-with-image" if image else "", url=safe_url(article["URL"]), image=image, iso=date.isoformat(), date=date.strftime("%Y.%m.%d"), heading=text(display_title(heading))))

    more_posts = ""
    if recent[6:]:
        more_posts = '<details class="more-posts"><summary>もっと見る（{}本）</summary><ol class="article-list">{}</ol></details>'.format(
            len(recent[6:]), article_rows(recent[6:], dates=True, badges=True))
    popular_html = ""
    popular = material.get("スキの多い記事", [])[:10]
    if popular:
        popular_html = '<section id="popular" class="section" aria-labelledby="popular-title"><h2 id="popular-title">最近スキの多い記事</h2><ol class="article-list popular-list">{}</ol></section>'.format(
            article_rows(popular, badges=True, likes=True, ranked=True))

    column = find_magazine(material, "横断コラム｜")
    used.add(column["url"])
    other = [m for m in material["マガジン"] if m["url"] not in used]
    other_html = ""
    if other:
        other_html = '<details class="all-shelves"><summary>章をまたぐ教材・補助資料を見る</summary><ul class="shelves">{}</ul></details>'.format("\n".join("<li>" + magazine_link(m) + "</li>" for m in other if m["count"] > 0))

    images = material.get("画像", {})
    hero_path = local_image(images.get("hero"))
    hero_html = '<img class="hero-art" src="{}" alt="{}" width="1600" height="532" fetchpriority="high">'.format(hero_path, text(images.get("hero_alt", ""))) if hero_path else ""
    avatar_path = local_image(images.get("icon"))
    avatar_html = '<img class="avatar" src="{}" alt="" width="330" height="330" loading="lazy">'.format(avatar_path) if avatar_path else ""
    og_image = '<meta property="og:image" content="https://toyuki777.github.io/toyukichan/{}">'.format(avatar_path) if avatar_path else ""

    return '''<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{description}">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{description}">
{og_image}
<meta property="og:type" content="website">
<meta name="twitter:card" content="summary">
<style>{css}</style>
</head>
<body>
<a class="skip" href="#main">本文へ進む</a>
<header class="masthead wrap"><p>ケアの国を旅する</p><a href="{note_url}">noteを読む</a></header>
<main id="main" class="wrap">
<section class="hero" aria-labelledby="name">
{hero_html}
<div class="hero-body">
<div class="identity">{avatar_html}<h1 id="name">{name}</h1></div>
<p class="lead">{intro}</p>
{stats_html}
<p class="choose">いまの自分に合う入口から。</p>
<nav aria-label="noteの3つの入口"><ul class="routes">{routes}</ul></nav>
</div>
</section>
<nav class="onpage" aria-label="このページの案内"><a href="#chapters">テーマで探す</a><a href="#reading">読む順番</a>{books_nav}<a href="#recent">新着の記事</a></nav>
<div class="chapters" id="chapters">{chapters}</div>
<section id="reading" class="section" aria-labelledby="reading-title"><div class="reading">
<h2 id="reading-title">読む順番</h2>
<p class="section-intro">🟢入門 → 🔵詳説 → 🟠実践。<br>3つの章を横断して、読む深さからも選べます。</p>
<ol class="depths">{depths}</ol>
</div></section>
{books_html}
<section id="recent" class="section" aria-labelledby="recent-title"><h2 id="recent-title">新着の記事</h2><ol class="posts">{posts}</ol>{more_posts}</section>
{popular_html}
<section class="section" aria-label="コラムとメンバーシップ"><div class="extras">
<div><h2>章をつなぐ、横断コラム</h2><p>学び、臨床の迷い、人と環境、数字と価値。国試・臨床・経営をつなぐ問いから読む本棚です。</p>
<ul class="shelves"><li>{column}</li></ul></div>
<aside class="membership" aria-labelledby="membership-title"><h2 id="membership-title">メンバーシップ</h2><p>深掘り記事プラン<br>月額500円</p><a href="{membership}">noteでプランを見る</a></aside>
</div>{other_html}</section>
</main>
<footer><div class="wrap"><div class="footer-inner"><p>{name}</p><nav class="footer-links" aria-label="外部リンク"><a href="{note_url}">note</a><a href="{x}">X</a><a href="{instagram}">Instagram</a></nav></div>
{updated_date}</div></footer>
</body>
</html>
'''.format(title=text(title), description=text(description), og_image=og_image, hero_html=hero_html, avatar_html=avatar_html, css=CSS, note_url=safe_url(note["url"]), name=text(note["名前"]), intro=text(intro), stats_html=stats_html, routes="\n".join(routes), chapters="\n".join(chapters), depths="\n".join(depths), books_nav=books_nav, books_html=books_html, posts="\n".join(posts), more_posts=more_posts, popular_html=popular_html, column=magazine_link(column), membership=MEMBERSHIP, other_html=other_html, x=safe_url(material["x"]), instagram=safe_url(material["instagram"]), updated_date=updated_date_html(material))


def atomic_write(path, content):
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text(content, encoding="utf-8")
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--fetch", action="store_true", help="RSS・マガジン・記事APIの1〜10ページ・総数・新着6件の画像を取得")
    modes.add_argument("--fetch-all", action="store_true", help="軽い更新に加え、記事APIを最大400ページまで取得して章別・スキ順の集計を更新")
    args = parser.parse_args(argv)
    material = json.loads(MATERIAL.read_text(encoding="utf-8"))
    html = render(material)
    if args.fetch or args.fetch_all:
        try:
            candidate = refreshed(material, fetch_all=args.fetch_all)
            candidate_html = render(candidate)
        except Exception as error:
            print("更新できなかったため、既存の材料で生成します: {}".format(error), file=sys.stderr)
        else:
            if candidate != material:
                atomic_write(MATERIAL, json.dumps(candidate, ensure_ascii=False, indent=2) + "\n")
            html = candidate_html
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(OUTPUT, html)
    print("生成しました: " + str(OUTPUT.relative_to(ROOT)))


if __name__ == "__main__":
    main()
