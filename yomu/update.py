#!/usr/bin/env python3
"""note で公開中の無料記事から、閲覧サイト（site/yomu/data/）を作る。GitHub Actions が動かす（予定は1時間に1回。実際は数時間おきになることが多い）。

載せるのは、note の公開 API で「公開中・0円・会員限定でない」と確かめた記事だけ。本文も note の公開ページのものを使う。
  python3 yomu/update.py                新しい記事を足し、載せてある記事の一部を確かめ直す（公開をやめた、有料にした、直した）
  python3 yomu/update.py --cache DIR    手元に取ってある記事（1本1ファイル）だけで作る。試すとき用
テーマは yomu/labels.json。ここにない記事は、題名と見出しが似ている記事のテーマを借りる。"""
import argparse, collections, functools, json, os, pathlib, re, sys, time, urllib.error, urllib.request
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import kiji

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / 'site' / 'yomu' / 'data'
LABELS = ROOT / 'yomu' / 'labels.json'
USER = 'toyuki777'
CHUNK = 16
BUDGET = 720    # 記事を取りにいく時間の上限（秒）。残りは次の回に続ける
RECHECK = 500   # 1回に確かめ直す本数（約1,200本なら、3回で一回りする）
dump = lambda o: json.dumps(o, ensure_ascii=False, separators=(',', ':'))

class Gone(Exception): pass
def get(url):
    for k in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'ToyukichanYomu/1.0'}), timeout=25) as r: return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (404, 410): raise Gone(url)   # 403 は一時的に断られただけのことがあるので、消えたとは見なさない
            time.sleep(8 * (k + 1))
        except Exception: time.sleep(4 * (k + 1))
    raise RuntimeError('取れなかった: ' + url)

def land_of(title):
    """題名から島を決める。分からないときは空（あとで、似た記事と同じ島にする）。"""
    for l, w in (('c', 'コラム'), ('k', '国試'), ('r', '臨床'), ('m', '経営')):
        if w + 'の旅' in title or re.match(rf'^[【〖]?{w}', title): return l
    return ''
def guide_page(title):
    """目次や案内のページか。このサイトの地図が同じ役目をするので、載せない。"""
    return bool(re.search(r'目次', (re.match(r'^[【〖][^】〗]*', title) or [''])[0]) or re.search(r'テーマ別の目次|連番目次|読む入口$|^【[^】]*読む順番】|自己紹介$', title))
def wanted(n):
    """載せてよい記事か。公開中・0円・会員限定でない・この人の記事だけ（目次や案内のページと、短いお知らせは除く）。"""
    return bool(n and not n.get('err') and n.get('status') == 'published' and n.get('is_published') is not False and n.get('price') == 0
                and not n.get('is_limited') and n.get('can_read') is not False and n.get('user') in (None, USER)
                and n.get('name') and not guide_page(n['name'].strip()) and len(n.get('body') or '') > 3000)

KINDS = ('入門', '詳説', '実践', '深掘り', '全体像', '総論', '専門推論')
REFHEAD = re.compile(r'^(参考資料|参考文献|根拠・参考資料|根拠・理論と使い方|根拠と記事の位置づけ)([・、と].{0,24})?\d?$')
SECREF = re.compile(r'(?<![\d.．])第?\d{1,2}[節章](?!\s*(?:国試|臨床|経営|コラム)の旅)|(?<![\d.．第])\d{1,2}．(?=[でにのと]\w)')   # 本文が節や章を番号で指している所（「第9節」「7節で」「（6章）」「3．で」）
def names(title):
    """題名を、分野・題・添え書き・種類に分ける。題名の付け方は時期によって違う。"""
    tg = re.match(r'^[【〖]([^】〗]*)[】〗]\s*(?=.)', title); tag = tg[1] if tg else ''; bt = title[tg.end():] if tg else title; g = ''
    if tg:
        p = [x.strip() for x in re.split(r'[｜|]', tag)]; at = next((i for i, x in enumerate(p) if 'の旅' in x), len(p)); g = p[at + 1] if at + 1 < len(p) else ''
        g = re.sub(r'\s*(専門推論|追加|実践|詳説)?\s*[0-9０-９]*(/[0-9０-９]+)?[①-⑳]?$', '', g)
    else:
        m = re.match(r'^(?:国試|臨床|経営)\s*[0-9０-９]*(?:（([^）]*)）|[：:])\s*(?=.)', bt)
        if m: g = m[1] or ''; bt = bt[m.end():]
    sp = re.split(r'\s*(?:――|——|―|—)\s*', bt.strip(), maxsplit=1)
    if len(sp) < 2: sp = re.split(r'\s*[｜|]\s*', sp[0], maxsplit=1)
    return g, sp[0], sp[1] if len(sp) > 1 else '', next((k for k in KINDS if k in tag), '')

def parse(n):
    title = n['name'].strip(); g, s1, s2, kind = names(title)
    L = kiji.html_lines(n['body'])
    while L and (not L[0][1] or L[0][0] != 'I' and re.match(r'^画像[：:]', L[0][1])): L.pop(0)
    L = [x for x in L if x[1]]   # 段落の間の空行は、記事によってあったりなかったりするので、使わない
    # note の本棚や目次へ戻るだけの行は、このサイトでは使わない
    nav = lambda x: x[2] and all(re.search(r'note\.com/[^/]+/m/', u) or re.search(r'(目次へ戻る|全体案内|専門棚を開く)$', a.strip()) for a, u in x[2]) and not re.sub(r'[\s／/｜|・→]', '', functools.reduce(lambda t, a: t.replace(a[0].strip(), '', 1), x[2], x[1]))
    L = [x for x in L if x[0] == 'I' or not nav(x)]
    land = land_of(title)
    # 出典より前と後ろに分ける
    at = [i for i, x in enumerate(L) if x[0] != 'I' and REFHEAD.match(re.sub(r'^\d{1,2}[．.]\s*', '', x[1]))]
    ref = max([i for i in at if L[i][0] == 'H2'] or at or [len(L)])   # 大見出しを優先する。本文の中の「参考資料1」のような行を、出典の始まりと取り違えない
    end = next((i for i in range(ref + 1, len(L)) if L[i][0] == 'H2'), len(L))   # 出典のあとに、また見出しが来る記事がある
    main, tail = L[:ref] + L[end:], []
    for k, t, a in L[ref + 1:end]:
        if k != 'I' and not re.match(r'^参考資料\s*\d{1,2}$', t): tail.append(t + ''.join(' ' + u for u in dict.fromkeys(u for _, u in a) if u not in t))   # 出典の行き先が文字に出ていなければ、添える
    def body(part):
        out, run = [], []
        def close():
            if run: out.extend(kiji.blocks(run, True)); run.clear()
        for k, t, _ in part:
            if k == 'I': close(); out.append(['i'] + t)
            elif out and not run and out[-1][0] == 'i' and re.match(r'^(イラスト|画像)[：:]', t): out[-1][5] = out[-1][5] or t
            elif k == 'H3': close(); out.append(['h', t])
            elif k == 'Q': close(); out.append(['q', t])
            else: run.append(t)
        close(); out = kiji.quizzes(out); out, miss = kiji.linked(part, out); lost[0] += miss; return out
    H = [i for i, x in enumerate(main) if x[0] == 'H2']; lost = [0]
    if len(H) < 2: H = kiji.find_heads(['' if k == 'I' else t for k, t, _ in main]) or H
    cut = H + [len(main)]
    keep = any(k not in ('I', 'H2') and SECREF.search(t) for k, t, _ in main)   # 本文が「第9節」などと番号で指す記事は、見出しの番号を残す
    sec = [[main[a][1] if keep else re.sub(r'^\d{1,2}[．.]\s*', '', main[a][1]), body(main[a + 1:b])] for a, b in zip(cut, cut[1:])]
    items, rest = kiji.refs(tail)
    chars = sum(len(t) for k, t, _ in main if k != 'I')
    rec = dict(i=n['key'], l=land, d=(n.get('publish_at') or '')[:16], s=s1, r=s2, g=g, v=kind,
               t=[], m=max(1, round(chars / 550)), u=f'https://note.com/{USER}/n/{n["key"]}', _h=[h for h, _ in sec], _lost=lost[0])
    if land == 'k': rec['c'] = kiji.subject(g) if g else ''
    return rec, dict(l=body(main[:H[0]] if H else main), s=sec, f=items, e=rest)

def read_js(p):
    if not p.exists(): return None
    s = p.read_text(encoding='utf-8'); return json.loads(s[s.index(',') + 1:s.rindex(')')])
def load():
    rows = read_js(OUT / 'index.js') or []; heads = dict(read_js(OUT / 'search.js') or []); B = {}
    for c in sorted({r['b'] for r in rows}): B.update(read_js(OUT / 'b' / f'{c:03d}.js') or {})
    for r in rows: r['_h'] = [h for h, _ in B[r['i']]['s']]
    return rows, B

SUBJECT = {'nb2e3cee20aac': 'undo', 'n4c839afa2daa': 'hyoka', 'nacf2ff880b08': 'igaku', 'nb021e9770dc7': 'igaku', 'n4841ff97902c': 'igaku', 'n0002d6a2f7bc': 'igaku'}   # 題名に分野がなく、似た記事から選ぶと科目が外れる国試の記事（歩行分析、ADL評価、勉強法）
def guess(rows, labels):
    """テーマが決まっていない記事に、題名と見出しの近い記事のテーマを付ける。"""
    V = kiji.vectors(rows); inv = collections.defaultdict(list)
    for i, v in enumerate(V):
        if rows[i]['i'] in labels:
            for g, w in v.items(): inv[g].append((i, w))
    for i, r in enumerate(rows):
        if r['i'] in SUBJECT: r['c'] = SUBJECT[r['i']]
        fixed = r['i'] in labels
        if fixed: r['t'] = labels[r['i']]
        if fixed and r['l'] and r.get('c') != '': continue
        sc = collections.Counter()
        for g, w in V[i].items():
            for j, w2 in inv[g]:
                if j != i: sc[j] += w * w2
        def most(key, ok):   # 近い記事に多いもの
            v = collections.Counter()
            for j, c in [(j, c) for j, c in sc.most_common(60) if ok(rows[j])][:7]: v[key(rows[j])] += c * c
            return v.most_common(1)[0][0] if v else ''
        if not r['l']: r['l'] = most(lambda x: x['l'], lambda x: x['l']) or 'k'
        if r['l'] == 'k' and not r.get('c'): r['c'] = most(lambda x: x['c'], lambda x: x['l'] == 'k' and x['g'] and x.get('c')) or 'igaku'
        if fixed: continue
        vote = collections.Counter(); near = [(j, c) for j, c in sc.most_common(40) if rows[j]['l'] == r['l']][:7] or sc.most_common(5)
        for j, c in near:
            for k, t in enumerate(labels[rows[j]['i']]): vote[t] += c * c * (1 if k == 0 else .5)
        top = vote.most_common(2); r['t'] = [t for t, c in top if c >= top[0][1] * .6]

def write(rows, B):
    labels = json.loads(LABELS.read_text(encoding='utf-8')) if LABELS.exists() else {}
    guess(rows, labels); kiji.neighbours(rows)
    wrap = lambda name, s: f'careData("{name}",{s});\n'; files = {}
    by = collections.defaultdict(list)
    for r in rows: by[r['b']].append(r)
    for c, part in by.items(): files[f'b/{c:03d}.js'] = wrap(f'b/{c:03d}', '{' + ',\n'.join(dump(r['i']) + ':' + dump(B[r['i']]) for r in part) + '}')
    files['index.js'] = wrap('index', '[\n' + ',\n'.join(dump({k: v for k, v in r.items() if k[0] != '_' and not (k == 'v' and not v)}) for r in rows) + '\n]')
    files['search.js'] = wrap('search', '[\n' + ',\n'.join(dump([r['i'], ' '.join(r['_h'])]) for r in rows) + '\n]')
    (OUT / 'b').mkdir(parents=True, exist_ok=True); n = 0
    for old in (OUT / 'b').glob('*.js'):
        if 'b/' + old.name not in files: old.unlink(); n += 1
    for name, s in files.items():
        p = OUT / name
        if not p.exists() or p.read_text(encoding='utf-8') != s: p.write_text(s, encoding='utf-8'); n += 1
    return n

def put(rows, B, n):
    """1本を足す、または入れ替える。束の番号は変えない（変わるファイルを少なくする）。"""
    rec, body = parse(n); old = next((r for r in rows if r['i'] == rec['i']), None)
    if old:
        if dump(B[rec['i']]) == dump(body) and (old['s'], old['r']) == (rec['s'], rec['r']): return False
        rec['b'] = old['b']; rows[rows.index(old)] = rec
    else:
        c = collections.Counter(r['b'] for r in rows); last = max(c) if c else 0
        rec['b'] = last if c[last] < CHUNK else last + 1; rows.append(rec)
    B[rec['i']] = body; return True

def fetch(key):
    x = get(f'https://note.com/api/v3/notes/{key}').get('data') or {}
    if not x.get('name') or x.get('price') is None: raise RuntimeError('中身のない応答: ' + key)
    n = {a: x.get(a) for a in ('key', 'name', 'price', 'status', 'is_published', 'is_limited', 'can_read', 'publish_at', 'body')}
    n['user'] = (x.get('user') or {}).get('urlname'); return n

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--cache'); a = ap.parse_args()
    if a.cache:
        N = [json.loads(f.read_text(encoding='utf-8')) for f in pathlib.Path(a.cache).glob('*.json')]
        N = sorted((n for n in N if wanted(n)), key=lambda n: n['publish_at']); rows, B = [], {}
        for n in N: put(rows, B, n)
        print('載せた', len(rows), '書いたファイル', write(rows, B)); return
    rows, B = load(); have = {r['i'] for r in rows}; before = len(rows)
    labels = json.loads(LABELS.read_text(encoding='utf-8')) if LABELS.exists() else {}
    new, suspect, bad = {}, [], 0
    for p in range(1, 101):   # 新しい順の一覧。知っている記事だけのページが続いたらやめる
        d = get(f'https://note.com/api/v2/creators/{USER}/contents?kind=note&page={p}').get('data') or {}; C = [c for c in d.get('contents', []) if not c.get('isPinned')]
        fresh = [c['key'] for c in C if c['key'] not in have and c.get('price') == 0 and c.get('name') and not guide_page(c['name'].strip())]
        for k in fresh: new[k] = 1
        suspect += [c['key'] for c in C if c['key'] in have and c.get('price')]   # 有料に変えた記事は、すぐ確かめ直す
        time.sleep(.4)
        if d.get('isLastPage') or (p > 3 and not fresh): break
    for k in labels:
        if k not in have: new[k] = 1
    got = []; skipped = 0; end = time.time() + BUDGET
    for k in new:
        if time.time() > end: break
        try: n = fetch(k)
        except Gone: continue
        except RuntimeError as e:
            print(e); bad += 1
            if bad > 3: break
            continue
        if wanted(n): got.append(n)
        else: skipped += 1
        time.sleep(.5)
    def safe_put(n):
        try: return put(rows, B, n)
        except Exception as e: print('組み立てられない記事:', n['key'], repr(e)); return False   # 1本の不具合で、全体を止めない
    changed = sum(safe_put(n) for n in sorted(got, key=lambda n: n['publish_at'] or ''))
    fixed = dropped = 0
    if before:
        turn = int(os.environ.get('GITHUB_RUN_NUMBER') or time.time() // 3600)   # 動く間隔がばらつくので、時刻ではなく回数で順番に回す
        k = -(-before // RECHECK)   # 何回で一回りするか。並びの番号を k で割った余りで組に分けるので、本数が増えても順番が飛ばない
        look = dict.fromkeys(suspect + [r['i'] for r in rows[:before][turn % k::k]])
        for key in look:
            if time.time() > end + 60: break
            try: n = fetch(key)
            except Gone: n = None
            except RuntimeError as e:
                print(e); bad += 1
                if bad > 3: break
                continue
            if n is None or not wanted(n):
                if dropped < 10: rows[:] = [x for x in rows if x['i'] != key]; B.pop(key, None); dropped += 1
            else: fixed += safe_put(n)
            time.sleep(.5)
    n = write(rows, B) if changed or fixed or dropped else 0
    print(f'載せている {len(rows)}本 足した {changed} 直した {fixed} 外した {dropped} 対象外 {skipped} 書いたファイル {n} まだ取っていない {sum(k not in {r["i"] for r in rows} for k in new) - skipped}')
    if bad > 3: sys.exit('note からの取得が続けて失敗した')

if __name__ == '__main__': main()
