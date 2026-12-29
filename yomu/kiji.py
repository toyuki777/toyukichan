"""記事の文を、節・段落・箇条書き・問題・出典に分ける部品。手元の原稿（作る.py）と、note の公開記事（update.py）の両方で使う。"""
import collections, html, math, re, unicodedata
from html.parser import HTMLParser

NUM = re.compile(r'^(\d{1,2})(?:．|\.(?!\d))\s*(.*)$')
URL = re.compile(r'https?://(?:\([^\s()（）]*\)|[^\s（）()」』、。<>])+')
REFHEAD = re.compile(r'^(参考資料|参考文献)(と確認範囲)?\d?$')

SUBJ = [  # 国試の科目：（番号, 名前, 手がかり）。上から順に、最初に合ったもの
 ('kaibo','解剖学',r'^解剖'),('seiri','生理学',r'^(生理|薬理)'),('undo','運動学',r'^運動学'),('hattatsugaku','人間発達学',r'^人間発達'),
 ('koji','高次脳機能',r'^高次脳'),('chusu','中枢神経',r'^(中枢神経(?!以外)|神経内科)'),('massho','末梢神経・筋',r'^(末梢神経|神経・筋|神経筋|中枢神経以外)'),
 ('kossetsu','骨関節',r'^(骨関節|整形|慢性疼痛)'),('naibu','内部障害',r'^(内部障害|呼吸|循環器|内科学|がん関連)'),('seishin','精神障害',r'^精神'),
 ('shoni','発達・小児',r'^(発達|小児)'),('ronen','老年期',r'^老年'),('shinri','臨床心理学',r'^(臨床心理|心理)'),
 ('igaku','医学の基本',r'^(臨床医学|医学概論|病理|リハビリテーション医学|その他の障害)'),('hoken','公衆衛生・保健医療福祉',r'^(公衆衛生|保健医療|社会福祉)'),
 ('gishi','義肢装具',r'^義肢'),('hyoka','作業療法評価学',r'^作業療法評価'),('chiryo','作業療法治療学',r'^(作業療法治療|作業治療|日常生活活動)'),
 ('chiiki','地域作業療法学',r'^地域'),('kanri','管理学・臨床実習',r'^(作業療法管理|管理|臨床実習)'),('kiso','基礎作業療法学・研究法',r'^(基礎作業|研究法|作業療法研究|作業療法概論|リハビリテーション概論)')]

def find_refs(L):
    idx=[i for i,s in enumerate(L) if REFHEAD.match(s)]
    if idx: return idx[-1]
    idx=[i for i,s in enumerate(L) if re.match(r'^参考資料\d?\s',s) and i>len(L)*.5]
    return idx[0] if idx else len(L)

def find_heads(L):
    """本文の見出し「1．…」を、番号の並びから見つける。箇条書きの番号と、問題の選択肢は除く。"""
    heads=[]; want=1; quiz=False
    for i,s in enumerate(L):
        if re.match(r'^問\s?\d+',s): quiz=True
        m=NUM.match(s)
        if m and int(m[1])==want and m[2]:
            prev=L[i-1] if i else ''
            nxt=next((x for x in L[i+1:] if x),'')
            nm=NUM.match(nxt)
            listy=bool(nm and int(nm[1])==want+1)
            if not listy and (not prev or '――' in s or (len(s)<=60 and not s.endswith('。'))) and len(s)<=110 and not (quiz and want<=5 and re.search(r'^問',next((x for x in reversed(L[:i]) if x and not NUM.match(x)),''))):
                heads.append(i); want+=1; quiz=False
        if not s: quiz=quiz and True
    return heads

def looks_plain(s, nx, out):
    """空行が使えないときに、短い行が小見出しではなく、表の1行のような普通の文かを見分ける。"""
    label=r'^(文例|記入例|記録例|例|件名|質問|問い|手順|場面|段階|第.{1,2}[段歩]|.つ目|つまずき|練習|理由|型|工夫|ポイント|ステップ)'
    tiny=lambda x: len(x)<=36 and not re.search(r'[。、」』？?！!…]$',x) and not x.startswith('・') and not NUM.match(x)
    if re.search(r'[：:　]',s):
        prev=out[-1] if out else None
        row=prev and prev[0]=='p' and len(prev[1])<=40 and re.search(r'[：:　]',prev[1])
        return not re.match(label,s) and (row or tiny(nx) or not re.search(r'[。」]$',nx) and not nx.startswith('・'))
    return tiny(nx) and not re.match(label,nx) and not re.search(r'[：:]',nx)

def blocks(L, loose=False):
    """loose は、段落の間に空行がない記事（note の古い形）のとき。小見出しと解説の切れ目を、行の形だけで決める。"""
    out=[]; i=0; n=len(L)
    def push(k,v):
        if k in 'uo' and out and out[-1][0]==k and not gap: out[-1][1].append(v)
        else: out.append([k,[v]] if k in 'uo' else [k,v])
    gap=True
    while i<n:
        s=L[i]
        if not s: gap=True; i+=1; continue
        if re.match(r'^(国試|臨床|経営)の旅.{0,8}目次へ戻る$',s) or s=='無料目次へ戻る': i+=1; continue
        if re.match(r'^問(\s?\d+|題\s*[:：])',s):
            j=i; q=[]; 
            while j<n and L[j] and not re.match(r'^1[．.]',L[j]): q.append(L[j]); j+=1
            k=j
            while k<n and not L[k]: k+=1
            op=[]
            while k<n and NUM.match(L[k]) and int(NUM.match(L[k])[1])==len(op)+1: op.append(NUM.match(L[k])[2]); k+=1
            while k<n and not L[k]: k+=1
            a=re.match(r'^(正答|正解|答え)\s*[:：は]?\s*([1-5１-５])(.*)$',L[k]) if k<n else None
            if len(op)>=3 and a:
                ans=int(unicodedata.normalize('NFKC',a[2])); tail=re.sub(r'^です','',a[3]).strip(' 。．'); ex=[tail] if tail else []; k+=1
                while k<n and L[k] and not re.match(r'^問\s?\d+',L[k]) and not (loose and ex and not re.match(r'^(・|解説|[1-5１-５](は|．|：|と|、))',L[k])): ex.append(re.sub(r'^解説\s*[:：]\s*','',L[k])); k+=1
                out.append(['z',re.sub(r'^問(?:題|\s?\d+)[　\s．.：:]*','',' '.join(q)),op,ans,ex]); i=k; gap=True; continue
        if s.startswith('・'): push('u',s[1:].strip()); gap=False; i+=1; continue
        m=NUM.match(s)
        if m and m[2]:
            c=int(m[1])
            if out and out[-1][0]=='o' and not gap and len(out[-1][1])==c-1: out[-1][1].append(m[2])
            elif c==1: out.append(['o',[m[2]]])
            elif out and out[-1][0]=='o' and len(out[-1][1])==c-1: out[-1][1].append(m[2])
            else: out.append(['p',s])
            gap=False; i+=1; continue
        nx=L[i+1] if i+1<n else ''
        short=lambda x: len(x)<=36 and not re.search(r'[。、」』？?！!…：:]$',x)
        # 前の段落が「、」で終わっていたら、文の途中なので、小見出しにしない
        if (len(s)<=36 or (gap and len(s)<=52)) and nx and not (out and out[-1][0]=='p' and out[-1][1].endswith('、')) and not (loose and looks_plain(s,nx,out)) and not re.search(r'[。、」』？?！!…]$',s) and not URL.search(s) and not s.startswith('※') and not re.search(r'\d.*[=＝≒]|[=＝≒].*\d',s):
            out.append(['h',s.rstrip('：:')]); gap=False; i+=1; continue
        if re.match(r'^「.*」$',s) or re.match(r'^『.*』$',s): out.append(['q',s]); gap=False; i+=1; continue
        out.append(['p',s]); gap=False; i+=1
    return out

OPT = re.compile(r'^[（(]?([1-5１-５])[）)．.　\s]\s*(.+)$')   # 選択肢「1）…」「(1) …」「1　…」
ANS = re.compile(r'^(?:正答|正解|答え)\s*(?:[:：]|は)?\s*[（(]?([1-5１-５])[）)]?(?:です|(?=[。．\s　])|$)[。．\s　]*(.*)$', re.S)   # 「正答：3」「正解は(2)です。…」。答えが2つ以上の行と、番号のすぐ後に字が続く行（「答えは3つあります」）は当てない
def quizzes(B):
    """「1）…」の箇条書きのすぐあとに正答がある問題を、押して答えを見る形（z）にする。note の公開記事（update.py）だけが使う。"""
    out=[]; i=0
    while i<len(B):
        b=B[i]; m=[OPT.match(x) for x in b[1]] if b[0] in 'uo' and 3<=len(b[1])<=5 else []
        a=ANS.match(B[i+1][1]) if m and all(m) and i+1<len(B) and B[i+1][0] in 'ph' else None
        if a and out and out[-1][0] in 'ph' and [int(unicodedata.normalize('NFKC',x[1])) for x in m]==list(range(1,len(m)+1)) and int(unicodedata.normalize('NFKC',a[1]))<=len(m):   # 答えの番号が選択肢の数を超える問題は、変えない
            q=re.sub(r'^問(?:題|\s?\d+)[　\s．.：:]*','',out.pop()[1]); ex=[a[2]] if a[2] else []; i+=2
            if not ex and i<len(B) and B[i]==['h','解説']: i+=1
            if not ex and i<len(B) and B[i][0]=='p': ex.append(re.sub(r'^解説\s*[:：　]?\s*','',B[i][1])); i+=1
            # 選択肢ごとの説明（「1は誤りです…」「選択肢2の…」）が続くときは、押す前に見えないように、解説に入れる
            while ex and i<len(B) and B[i][0]=='p' and re.search(r'^(?:選択肢)?[1-5１-５](?:は|の|も|と|や|で|、)|[1-5１-５](?:は|も)(?:誤り|不適切)',B[i][1]): ex.append(B[i][1]); i+=1
            out.append(['z',q,[x[2] for x in m],int(unicodedata.normalize('NFKC',a[1])),ex]); continue
        out.append(b); i+=1
    return out

def refs(L):
    items=[]; tail=[]
    for s in L:
        if not s: continue
        m=re.match(r'^(?:・\s*)?([\[［]\d+[\]］]|\d{1,2}[．.](?!\d)|・)\s*(.*)$',s)
        if m or (not URL.match(s) and not s.startswith(('確認範囲','確認日','資料の確認','※')) and len(s)<140 and not s.endswith('。')):
            t=(m[2] if m[1]=='・' else m[1]+' '+m[2]) if m else s; u=list(dict.fromkeys(URL.findall(t))); items.append([re.sub(r'\s+',' ',URL.sub('',t)).strip(' 　'),u,''])
        elif URL.match(s) and items: items[-1][1]+=[u for u in URL.findall(s) if u not in items[-1][1]]; rest=URL.sub('',s).strip(); items[-1][2]+=rest
        elif s.startswith('確認範囲') and items and not items[-1][2] and any(x.startswith('確認範囲') for x in L if x) and sum(x.startswith('確認範囲') for x in L)>1:
            items[-1][2]=re.sub(r'^確認範囲\s*[:：]\s*','',s)
        else: tail.append(s)
    return items, tail

def flat(b):
    if b[0] in 'uo': return ''.join(b[1])
    if b[0]=='z': return b[1]+''.join(b[2])+str(b[3])+''.join(b[4])
    return b[1]

def subject(tag):
    for part in [tag]+re.split(r'[・（(]',tag)[1:]:
        for sid,_,rx in SUBJ:
            if re.search(rx,part): return sid
    return 'igaku'

def vectors(rows):
    def grams(s):
        s=re.sub(r'[\s、。・｜|【】「」『』（）()―—0-9０-９．.？?]','',s); return [s[i:i+3] for i in range(len(s)-2)]
    docs=[collections.Counter(grams(r['s']+r['r']+r['g']+' '.join(r['_h']))) for r in rows]
    df=collections.Counter(g for d in docs for g in d); N=len(docs); vec=[]
    for d in docs:
        v={g:(1+math.log(c))*math.log(N/df[g]) for g,c in d.items() if 1<df[g]<max(3,N*.12)}
        z=math.sqrt(sum(w*w for w in v.values())) or 1; vec.append({g:w/z for g,w in v.items()})
    return vec

def neighbours(rows):
    """題名と見出しの似かたから、近い記事を選ぶ。同じ島から3本、ほかの島から1本ずつ。"""
    vec=vectors(rows); inv=collections.defaultdict(list)
    for i,v in enumerate(vec):
        for g,w in v.items(): inv[g].append((i,w))
    land=lambda r: r.get('l') or ('m' if r['i'][0]=='d' else r['i'][0])
    for i,v in enumerate(vec):
        sc=collections.defaultdict(float)
        for g,w in v.items():
            for j,w2 in inv[g]: sc[j]+=w*w2
        sc.pop(i,None); T=set(rows[i]['t'])
        rank=sorted(((round(c+(.05 if T&set(rows[j]['t']) else 0),6),rows[j]['i'],j) for j,c in sc.items()),reverse=True)
        me=land(rows[i]); same=[k for c,k,j in rank if land(rows[j])==me][:3]; other=[]
        for l in 'krmc':
            if l!=me:
                x=next(((c,k) for c,k,j in rank if land(rows[j])==l and T&set(rows[j]['t'])),None)
                if x and x[0]>.09: other.append(x[1])
        rows[i]['n']=same+other


class _Lines(HTMLParser):
    """note の本文の HTML を、（種類, 文, リンク）の行の並びにする。見出しは H2/H3、引用は Q、図は I、箇条書きは「・」「1．」にそろえる。"""
    def __init__(self):
        super().__init__(convert_charrefs=True); self.out=[]; self.buf=''; self.kind=''; self.lists=[]; self.skip=0; self.quote=0; self.href=''; self.cap=False
    def add(self,k,x):
        links=[(a,u) for a,u in LINK.findall(x) if a.strip()]; x=re.sub(r'\x02[^\x03]*\x03|[\x01\x02\x03]','',x).strip().strip('　')
        self.out.append((k,x,links))
    def flush(self):
        t=[x.strip().strip('　') for x in self.buf.split('\n')]; self.buf=''
        if self.kind in ('H2','H3'):
            j=' '.join(x for x in t if x)
            if j: self.add(self.kind,j)
            self.kind=''; return
        for x in t:
            if self.quote and x: self.add('P' if x.startswith('※') else 'Q',x)
            elif self.lists and x:
                l=self.lists[-1]
                if l[0]=='ol': l[1]+=1; self.add('L',f'{l[1]}．{x}')
                else: self.add('L','・'+x.lstrip('・'))
            elif not self.lists: self.add('P',x)
    def handle_starttag(self,tag,attrs):
        A=dict(attrs)
        if tag in ('script','style'): self.skip+=1
        elif self.skip: return
        elif tag=='img':
            if self.buf.strip(): self.flush()
            if re.match(r'https://assets\.st-note\.com/',A.get('src') or ''): self.out.append(('I',[A['src'].split('?')[0],A.get('alt') or '',int(re.sub(r'\D','',A.get('width') or '') or 0),int(re.sub(r'\D','',A.get('height') or '') or 0),''],[]))
        elif tag=='figcaption': self.cap=True; self.buf=''
        elif tag=='a':
            self.href=A.get('href') or ''; self.href=self.href if re.match(r'https?://[^\s\x01-\x03"<>]+$',self.href) else ''
            if self.href: self.buf+='\x01'
        elif tag=='br': self.buf+='\n'
        elif tag in ('h1','h2','h3','h4'): self.flush() if self.buf.strip() else None; self.kind='H2' if tag in('h1','h2') else 'H3'; self.buf=''
        elif tag in ('ul','ol'):
            if self.buf.strip(): self.flush()
            self.lists.append([tag,0])
        elif tag=='blockquote': self.quote+=1
    def handle_endtag(self,tag):
        if tag in ('script','style'): self.skip=max(0,self.skip-1)
        elif self.skip: return
        elif tag=='figcaption':
            c=self.buf.strip(); self.cap=False; self.buf=''
            if c and self.out and self.out[-1][0]=='I': self.out[-1][1][4]=re.sub(r'\x02[^\x03]*\x03|[\x01-\x03]','',c)
        elif tag=='a':
            if self.href: self.buf+=f'\x02{self.href}\x03'; self.href=''
        elif tag in ('p','h1','h2','h3','h4','pre'): self.flush()
        elif tag=='li':
            if self.buf.strip(): self.flush()
        elif tag in ('ul','ol') and self.lists: self.lists.pop()
        elif tag=='blockquote': self.quote=max(0,self.quote-1)
    def handle_data(self,d):
        if not self.skip: self.buf+=re.sub(r'[\x01-\x03]','',d)

LINK=re.compile(r'\x01([^\x01-\x03]*)\x02([^\x03]*)\x03')
def html_lines(body):
    p=_Lines(); p.feed(body); p.close()
    if p.buf.strip(): p.flush()
    return p.out

def linked(L, B):
    """行に付いていたリンクを、できあがった段落の中に戻す。形は \\x01文字\\x02行き先\\x03。戻せなかった数を返す。"""
    M={}; miss=0
    for k,t,links in L:
        links=[(a,u) for a,u in links if not a.strip().startswith('http')]
        if not links: continue
        m=NUM.match(t)
        for v in {t,t.lstrip('・').strip(),t.rstrip('：:'),m[2] if m else t}:
            s=''; rest=v
            for a,u in links:
                i=rest.find(a.strip())
                if i>=0: s+=rest[:i]+f'\x01{a.strip()}\x02{u}\x03'; rest=rest[i+len(a.strip()):]
            M[v]=s+rest
    used=set()
    def go(x):
        if isinstance(x,str):
            if x in M: used.add(M[x]); return M[x]
            return x
        return [go(y) for y in x] if isinstance(x,list) else x
    out=[b if b[0]=='i' else [b[0]]+[go(y) for y in b[1:]] for b in B]
    return out, sum(not ({M.get(t),M.get(t.lstrip('・').strip()),M.get(t.rstrip('：:')),M.get((NUM.match(t) or [0,0,t])[2])}&used) for k,t,links in L if k!='I' and any(not a.strip().startswith('http') for a,u in links))
