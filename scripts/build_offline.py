#!/usr/bin/env python3
"""사이트(index.html + tpl/*.html + search-index.json)를 단일 오프라인 HTML로 조립한다.

출력: study-notes-offline.html (레포 루트, GitHub Pages에서 바로 내려받는 파일)

원칙
- 원본 파일은 읽기만 한다.
- 하나라도 원본과 어긋나면(=누락) 즉시 exit 1. 반쪽짜리 결과물을 남기지 않는다.
- JSON 인라인은 '<' 를 \\u003c 로 바꿔 넣고, 만든 직후 json.loads 로 되돌려 원본과 대조한다.

사용
    python3 scripts/build_offline.py            # 저장소 어디서 실행해도 됨
    python3 scripts/build_offline.py --out /tmp/x.html
"""
import argparse
import collections
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(ROOT, 'index.html')
TPL_DIR = os.path.join(ROOT, 'tpl')
SEARCH = os.path.join(ROOT, 'search-index.json')
OUT = os.path.join(ROOT, 'study-notes-offline.html')

FAILS = []


def fail(msg):
    FAILS.append(msg)
    print('[실패] ' + msg)


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


# ---------------------------------------------------------------- 원본 수집
def load_subj(index_html):
    """index.html 의 `var SUBJ = [...]` (JSON) 를 읽는다."""
    m = re.search(r'\n  var SUBJ = (\[.*?\]);\n  var GROUPS', index_html, re.S)
    if not m:
        sys.exit('[실패] index.html 에서 var SUBJ 를 찾지 못함')
    try:
        subj = json.loads(m.group(1))
    except json.JSONDecodeError as e:
        sys.exit('[실패] SUBJ JSON 이 깨짐: %s' % e)
    return subj


def load_tpl(subjects):
    """tpl/*.html 전체를 스캔해 SUBJ 키와 정확히 일치하는지 확인."""
    files = sorted(f[:-5] for f in os.listdir(TPL_DIR) if f.endswith('.html'))
    keys = [s['key'] for s in subjects]
    if len(set(keys)) != len(keys):
        fail('SUBJ 키 중복: %s' % [k for k, n in collections.Counter(keys).items() if n > 1])
    missing = [k for k in keys if k not in files]
    extra = [k for k in files if k not in keys]
    if missing:
        fail('tpl 누락: %s (SUBJ 에는 있는데 파일 없음)' % missing)
    if extra:
        fail('tpl 여분: %s (파일은 있는데 SUBJ 에 없음)' % extra)
    tpl = {}
    for k in keys:
        p = os.path.join(TPL_DIR, k + '.html')
        if not os.path.exists(p):
            continue
        html = read(p)
        if not html.strip():
            fail('tpl 비어 있음: ' + k)
        tpl[k] = html
    return tpl, files


def load_search():
    try:
        rows = json.loads(read(SEARCH))
    except json.JSONDecodeError as e:
        sys.exit('[실패] search-index.json 이 깨짐: %s' % e)
    if not isinstance(rows, list):
        fail('search-index.json 최상위가 배열이 아님')
        rows = []
    return rows


# ---------------------------------------------------------------- 원본 위생 검사
REAL_TAGS = {t.lower() for t in '''a abbr address area article aside audio b base bdi bdo blockquote
body br button canvas caption cite code col colgroup data datalist dd del details dfn dialog div dl
dt em embed fieldset figcaption figure footer form h1 h2 h3 h4 h5 h6 head header hgroup hr html i
iframe img input ins kbd label legend li link main map mark menu meta meter nav noscript object ol
optgroup option output p param picture pre progress q rp rt ruby s samp script section select slot
small source span strong style sub summary sup svg path rect circle ellipse line polyline polygon g
text tspan defs marker use symbol clipPath linearGradient radialGradient stop pattern mask filter
foreignObject table tbody td template textarea tfoot th thead time title tr track u ul var video
wbr'''.split()}


def check_tpl(key, html):
    """원본 tpl 하나의 위생 검사: 가짜 태그 플레이스홀더 · 중복 SVG id."""
    body = re.sub(r'<script\b.*?</script>|<style\b.*?</style>', '', html, flags=re.S | re.I)
    for m in re.finditer(r'<([A-Za-z가-힣][^<>]*)>', body):
        name = re.split(r'[\s/]', m.group(1))[0]
        if name.lower() not in REAL_TAGS:
            fail('%s: HTML 태그로 오해되는 플레이스홀더 %r → &lt;...&gt; 로 이스케이프 필요'
                 % (key, m.group(0)))
    ids = [i for b in re.findall(r'<svg\b.*?</svg>', html, re.S)
           for i in re.findall(r'\bid="([^"]+)"', b)]
    dup = {k: v for k, v in collections.Counter(ids).items() if v > 1}
    if dup:
        fail('%s: SVG id 중복 %s → 다이어그램별 고유 id 필요' % (key, dup))
    return dup


# ---------------------------------------------------------------- 인라인 데이터
def inline_json(obj):
    """JSON 을 script[type=application/json] 안에 넣을 수 있는 텍스트로.

    '<' 만 \\u003c 로 바꾼다. JSON 문자열 안에서만 나타나는 문자라 값은 그대로 복원된다.
    (그대로 두면 <!-- / <script / </script 가 raw text 파서를 깨뜨린다)
    """
    s = json.dumps(obj, ensure_ascii=False, separators=(',', ':'))
    return s.replace('<', '\\u003c')


# ---------------------------------------------------------------- 조립
def build(index_html, tpl, rows):
    idx = index_html

    # 1) 오프라인 저장 버튼 — 단일 파일에서는 자기 자신이라 지운다.
    pat = re.compile(r'[ \t]*<!-- offline-link:start.*?<!-- offline-link:end -->\n', re.S)
    hits = len(pat.findall(idx))
    if hits != 1:
        fail('index.html 의 offline-link 블록이 %d개 (1개여야 함)' % hits)
    else:
        idx = pat.sub('', idx)

    # 2) 웹폰트: 연결이 있을 때만 시도 — 오프라인에서 실패 요청/경고를 남기지 않는다.
    old_font = ('<link rel="preconnect" href="https://fonts.googleapis.com">\n'
                '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
                '<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700'
                '&family=JetBrains+Mono:wght@400;500;600&family=Noto+Sans+KR:wght@400;500;600;700&display=swap"'
                ' rel="stylesheet">')
    new_font = (
        '<script>\n'
        '/* 웹폰트는 연결이 있을 때만 시도 — 오프라인 단일 파일에서 실패 요청/경고가 남지 않게.\n'
        '   못 받으면 아래 font-family의 시스템 폰트로 그대로 떨어진다. */\n'
        "(function () { if (!navigator.onLine) return; var h = document.head;\n"
        "  var a = document.createElement('link'); a.rel = 'preconnect'; a.href = 'https://fonts.googleapis.com'; h.appendChild(a);\n"
        "  var b = document.createElement('link'); b.rel = 'preconnect'; b.href = 'https://fonts.gstatic.com'; b.crossOrigin = ''; h.appendChild(b);\n"
        "  var c = document.createElement('link'); c.rel = 'stylesheet';\n"
        "  c.href = 'https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700"
        "&family=JetBrains+Mono:wght@400;500;600&family=Noto+Sans+KR:wght@400;500;600;700&display=swap';\n"
        "  h.appendChild(c); })();\n"
        '</script>')
    if idx.count(old_font) != 1:
        fail('index.html 웹폰트 링크 앵커를 찾지 못함 (1개여야 함)')
    else:
        idx = idx.replace(old_font, new_font)

    # 3) 인라인 데이터 블록 — 본문 스크립트보다 먼저.
    anchor = '<div class="sn-scrim" id="scrim"></div>\n\n<script>\n(function () {'
    if idx.count(anchor) != 1:
        fail('본문 스크립트 앵커를 찾지 못함 (1개여야 함)')
    else:
        blocks = ('<div class="sn-scrim" id="scrim"></div>\n\n'
                  '<!-- 단일 파일용 인라인 데이터 — tpl/*.html 과 search-index.json -->\n'
                  '<script type="application/json" id="__sn-tpl">' + inline_json(tpl) + '</script>\n'
                  '<script type="application/json" id="__sn-search">' + inline_json(rows) + '</script>\n\n'
                  '<script>\n(function () {')
        idx = idx.replace(anchor, blocks)

    # 4) 인라인 데이터 접근 헬퍼 — 과목별로 처음 열 때만 JSON.parse (지연 파싱).
    esc_def = ('  function esc(t) { return String(t).replace(/[&<>"]/g, function (c) { '
               "return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '\"': '&quot;' }[c]; }); }\n")
    helper = esc_def + """
  /* ---------- 단일 파일: 인라인 JSON 데이터 (지연 파싱 + 1회 캐시) ---------- */
  var INLINE = {};
  function inlineObj(id) {
    if (Object.prototype.hasOwnProperty.call(INLINE, id)) return INLINE[id];
    var el = document.getElementById(id), o = null;
    if (el && el.textContent) { try { o = JSON.parse(el.textContent); } catch (e) { o = null; } }
    if (o) { try { el.textContent = ''; el.remove(); } catch (e) {} }
    INLINE[id] = o;
    return o;
  }
  function inlineTpl(key) {
    var o = inlineObj('__sn-tpl');
    return (o && Object.prototype.hasOwnProperty.call(o, key)) ? o[key] : null;
  }
"""
    if idx.count(esc_def) != 1:
        fail('esc() 정의 앵커를 찾지 못함 (1개여야 함)')
    else:
        idx = idx.replace(esc_def, helper)

    # 5) loadTpl — fetch 대신 인라인 문자열 (과목별 지연 파싱)
    old_load = """    var p = fetch('tpl/' + key + '.html', { cache: 'no-cache' }).then(function (r) {
      if (!r.ok) throw new Error(key + ' HTTP ' + r.status);
      return r.text();
    }).then(function (html) {"""
    new_load = """    var p = Promise.resolve().then(function () {
      var html = inlineTpl(key);
      if (typeof html !== 'string') throw new Error(key + ' 본문 없음');
      return html;
    }).then(function (html) {"""
    if idx.count(old_load) != 1:
        fail('loadTpl fetch 앵커를 찾지 못함')
    else:
        idx = idx.replace(old_load, new_load)

    # 6) loadIndex — fetch 대신 인라인 배열
    old_idx = """    IDXP = fetch('search-index.json', { cache: 'no-cache' }).then(function (r) {
      if (!r.ok) throw new Error('search-index HTTP ' + r.status);
      return r.json();
    }).then(function (rows) {"""
    new_idx = """    IDXP = Promise.resolve().then(function () {
      var rows = inlineObj('__sn-search');
      if (!rows) throw new Error('검색 인덱스 없음');
      return rows;
    }).then(function (rows) {"""
    if idx.count(old_idx) != 1:
        fail('loadIndex fetch 앵커를 찾지 못함')
    else:
        idx = idx.replace(old_idx, new_idx)

    # 7) 단일 파일에 맞는 문구 (연결 확인 → 새로 고침)
    idx = idx.replace('본문을 불러오지 못했어요. 연결을 확인한 뒤 다시 눌러 주세요.',
                      '본문을 불러오지 못했어요. 새로 고친 뒤 다시 눌러 주세요.')
    idx = idx.replace('검색 목록을 불러오지 못했어요. 연결을 확인하고 다시 입력해 주세요.',
                      '검색 목록을 불러오지 못했어요. 새로 고친 뒤 다시 입력해 주세요.')

    # 8) 오프라인 저장 링크 스위치 — 상단 버튼은 위에서 지웠고, 홈 카드도 JS 에서 끈다.
    if idx.count('var SN_DL = true;') != 1:
        fail('SN_DL 스위치를 찾지 못함 (1개여야 함)')
    else:
        idx = idx.replace('var SN_DL = true;', 'var SN_DL = false;')

    # 9) 본문 스크립트의 raw-text 위험 시퀀스만 JS 문자열 이스케이프로 바꾼다.
    a = idx.find('<script>\n(function () {') + len('<script>')
    b = idx.rfind('})();\n</script>')
    if not (a > 0 and b > a):
        fail('본문 스크립트 범위를 찾지 못함')
        return idx
    head, body, tail = idx[:a], idx[a:b], idx[b:]
    body = body.replace('<!--', '\\u003c!--').replace('<script', '\\u003cscript')
    return head + body + tail


# ---------------------------------------------------------------- 검증
def extract_json_block(html, el_id):
    m = re.search(r'<script type="application/json" id="' + re.escape(el_id) + r'">(.*?)</script>',
                  html, re.S)
    if not m:
        return None
    return m.group(1)


def recipe_block(html):
    m = re.search(r'var RECIPE = \[(.*?)\n\];', html, re.S)
    return m.group(1) if m else None


def recipe_counts(text):
    """레시피 구조를 텍스트 단위로 센다 (형식이 같으니 개수 비교로 충분)."""
    if text is None:
        return None
    return {
        'subjects': len(re.findall(r"\{key:'", text)),
        'goals': len(re.findall(r"\{t:'", text)),
        'steps': len(re.findall(r"^\s*\['", text, re.M)),
    }


def js_literal_json(html, name):
    m = re.search(r'\n  var ' + name + r' = (\[.*?\]);\n', html, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError as e:
        fail('%s JSON 이 깨짐: %s' % (name, e))
        return None


def verify(source_index, tpl, rows, out_html):
    print()
    print('=' * 78)
    print('누락 검증 (하나라도 어긋나면 실패)')
    print('=' * 78)

    # 1. 템플릿 개수
    src_keys = sorted(tpl)
    got_tpl_raw = extract_json_block(out_html, '__sn-tpl')
    if got_tpl_raw is None:
        fail('결과물에 __sn-tpl 블록 없음')
        got_tpl = {}
    else:
        try:
            got_tpl = json.loads(got_tpl_raw)
        except json.JSONDecodeError as e:
            fail('__sn-tpl JSON 복원 실패: %s' % e)
            got_tpl = {}
    print('템플릿   원본 %d개 / 번들 %d개' % (len(src_keys), len(got_tpl)))
    if len(src_keys) != len(got_tpl):
        fail('템플릿 개수 불일치 %d != %d' % (len(src_keys), len(got_tpl)))
    if sorted(got_tpl) != src_keys:
        fail('템플릿 키 불일치: 빠짐 %s / 남음 %s'
             % (sorted(set(src_keys) - set(got_tpl)), sorted(set(got_tpl) - set(src_keys))))

    # 2. 과목별 <section> 개수 + 본문 완전 일치
    print('과목별 <section> (원본 / 번들)')
    total_src = total_got = 0
    for k in src_keys:
        n_src = tpl[k].count('<section')
        n_got = got_tpl.get(k, '').count('<section')
        total_src += n_src
        total_got += n_got
        same_text = got_tpl.get(k) == tpl[k]
        mark = 'OK' if (n_src == n_got and same_text) else 'FAIL'
        if n_src != n_got:
            fail('%s <section> %d != %d' % (k, n_src, n_got))
        elif not same_text:
            fail('%s 템플릿 본문이 원본과 다름' % k)
        print('  %-11s %4d / %4d  %s' % (k, n_src, n_got, mark))
    print('  합계        %4d / %4d' % (total_src, total_got))
    if total_src != total_got:
        fail('전체 <section> 불일치 %d != %d' % (total_src, total_got))

    # 3. 검색 인덱스
    got_rows_raw = extract_json_block(out_html, '__sn-search')
    if got_rows_raw is None:
        fail('결과물에 __sn-search 블록 없음')
        got_rows = []
    else:
        try:
            got_rows = json.loads(got_rows_raw)
        except json.JSONDecodeError as e:
            fail('__sn-search JSON 복원 실패: %s' % e)
            got_rows = []
    print('검색     원본 %d건 / 번들 %d건' % (len(rows), len(got_rows)))
    if len(rows) != len(got_rows):
        fail('검색 인덱스 개수 불일치 %d != %d' % (len(rows), len(got_rows)))
    if rows != got_rows:
        fail('검색 인덱스 내용 불일치')

    # 4. RECIPE 단계 수
    src_rcp = recipe_counts(recipe_block(source_index))
    got_rcp = recipe_counts(recipe_block(out_html))
    print('레시피   원본 %s / 번들 %s' % (src_rcp, got_rcp))
    if not src_rcp or not got_rcp:
        fail('RECIPE 블록을 찾지 못함')
    else:
        if src_rcp != got_rcp:
            fail('RECIPE 개수 불일치 %s != %s' % (src_rcp, got_rcp))
        if got_rcp['steps'] < 1 or got_rcp['subjects'] < 1:
            fail('RECIPE 가 비었음 %s' % got_rcp)
        if got_rcp['goals'] < got_rcp['subjects']:
            fail('RECIPE 목표 수가 과목 수보다 적음 %s' % got_rcp)

    # 5. SUBJ / LOG JSON 무결성
    for name in ('SUBJ', 'LOG'):
        a, b = js_literal_json(source_index, name), js_literal_json(out_html, name)
        if a is None or b is None:
            fail('%s 블록을 찾지 못함' % name)
            continue
        print('%-8s 원본 %d개 / 번들 %d개' % (name, len(a), len(b)))
        if a != b:
            fail('%s 내용 불일치' % name)

    # 6. 단일 파일 위생
    checks = [
        ('오프라인 저장 버튼 제거', 'id="dlBtn"' not in out_html and 'offline-link:start' not in out_html),
        ('오프라인 저장 카드 OFF', 'var SN_DL = false;' in out_html and 'var SN_DL = true;' not in out_html),
        ('원본에는 저장 버튼 있음', 'id="dlBtn"' in source_index),
        ('fetch(tpl/…) 제거', "fetch('tpl/" not in out_html),
        ('fetch(search-index) 제거', "fetch('search-index.json'" not in out_html),
        ('검색 점수순 정렬 유지', 'hits.sort' in out_html),
        ('주석 토글 유지', 'function keepCommentLine' in out_html and 'id="cmtBtn"' in out_html),
        ('테마 전환 유지', 'id="themeBtn"' in out_html and 'data-theme' in out_html),
        ('script 태그 균형', out_html.count('<script') == out_html.count('</script>')),
        ('인라인 데이터 1벌씩', out_html.count('id="__sn-tpl"') == 1 and out_html.count('id="__sn-search"') == 1),
    ]
    for label, ok in checks:
        print('  %-22s %s' % (label, 'OK' if ok else 'FAIL'))
        if not ok:
            fail(label)

    # 7. 번들 안 템플릿 위생 재확인 (중복 id · 가짜 태그)
    for k in src_keys:
        if k in got_tpl:
            check_tpl(k, got_tpl[k])


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=OUT)
    args = ap.parse_args()

    t0 = time.time()
    print('원본', ROOT)
    index_html = read(INDEX)
    subjects = load_subj(index_html)
    tpl, tpl_files = load_tpl(subjects)
    rows = load_search()
    print('과목 %d개 (tpl 파일 %d개) · 검색 인덱스 %d건' % (len(subjects), len(tpl_files), len(rows)))

    for k in sorted(tpl):
        check_tpl(k, tpl[k])
    if FAILS:
        print('\n원본 위생 검사에서 %d건 실패 — 빌드 중단' % len(FAILS))
        return 1

    out_html = build(index_html, tpl, rows)
    if FAILS:
        print('\n조립 중 %d건 실패 — 파일을 쓰지 않는다' % len(FAILS))
        return 1

    verify(index_html, tpl, rows, out_html)
    if FAILS:
        print('\n검증에서 %d건 실패 — 파일을 쓰지 않는다' % len(FAILS))
        return 1

    with open(args.out, 'w', encoding='utf-8') as f:
        f.write(out_html)

    size = os.path.getsize(args.out)
    print()
    print('저장 %s' % args.out)
    print('  %s chars / %.2f MB / %.2f s'
          % (format(len(out_html), ','), size / 1024 / 1024, time.time() - t0))
    print('  검증 실패 0건')
    return 0


if __name__ == '__main__':
    sys.exit(main())
