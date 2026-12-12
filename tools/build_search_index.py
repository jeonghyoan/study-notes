#!/usr/bin/env python3
"""Rebuild search-index.json from the current tpl/*.html and index.html SUBJ data.

Run from anywhere:
  python3 tools/build_search_index.py

- Reads the subject/section list from index.html (var SUBJ = ...).
- `n` is the chapter number carried over from the subject's `ch0` offset, so a
  subject that continues another one's numbering keeps the whole-track numbers.
- Rebuilds one row per chapter and per h3 section from tpl/<subject>.html.
- Keeps keyword-only rows ({"subj","secId",...}) that were added by hand,
  converting them to the standard row shape so the app can use them.
"""
import json
import os
import re
import sys
from lxml import html as LH

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TPL = os.path.join(ROOT, 'tpl')
OUT = os.path.join(ROOT, 'search-index.json')
SRC = os.path.join(ROOT, 'index.html')

src = open(SRC, encoding='utf-8').read()
m = re.search(r'var SUBJ = (\[.*?\]);\n', src, re.S)
if not m:
    sys.exit('SUBJ not found in index.html')
SUBJ = json.loads(m.group(1))
SECS = {s['key']: s['secs'] for s in SUBJ}
CH0 = {s['key']: s.get('ch0', 0) for s in SUBJ}
ORDER = [s['key'] for s in SUBJ]
print('subjects:', len(ORDER))


def norm(t):
    return re.sub(r'\s+', ' ', t).strip()


def text_of(el):
    return ''.join(el.itertext())


def build_for(key):
    raw = open(os.path.join(TPL, key + '.html'), encoding='utf-8').read()
    root = LH.fragment_fromstring(raw, create_parent='div')
    rows = []
    for si, secdef in enumerate(SECS[key]):
        sid, stitle = secdef[0], secdef[1]
        sec = root.get_element_by_id(sid, None)
        if sec is None:
            cand = [e for e in root.iter() if isinstance(e.tag, str) and e.get('id') == sid]
            sec = cand[0] if cand else None
        if sec is None:
            print('  MISSING section', key, sid)
            continue
        h2 = sec.find('h2')
        sec2 = text_of(h2).strip() if h2 is not None else stitle
        h3s = [e for e in sec.iter() if isinstance(e.tag, str) and e.tag == 'h3' and e.get('id')]
        parts, ids, titles = [[]], [sid], ['']
        state = {'k': 0}

        def visit(el):
            if isinstance(el.tag, str):
                if state['k'] < len(h3s) and el is h3s[state['k']]:
                    state['k'] += 1
                    parts.append([])
                    ids.append(el.get('id'))
                    titles.append(norm(text_of(el)))
                parts[-1].append(' ')
                if el.text:
                    parts[-1].append(el.text)
                for ch in el:
                    visit(ch)
                    if ch.tail:
                        parts[-1].append(ch.tail)
            else:
                if el.text:
                    parts[-1].append(el.text)

        if sec.text:
            parts[0].append(sec.text)
        for ch in sec:
            visit(ch)
            if ch.tail:
                parts[-1].append(ch.tail)

        for i, p in enumerate(parts):
            rows.append({'k': key, 'n': CH0[key] + si + 1, 'sec': sec2, 'id': ids[i],
                         'title': titles[i], 'text': norm(''.join(p))})
    return rows


# Keep hand-added keyword rows so they are not lost on rebuild.
extra = []
if os.path.exists(OUT):
    for e in json.load(open(OUT, encoding='utf-8')):
        if 'k' in e or 'subj' not in e:
            continue
        key = e['subj']
        n = None
        sectitle = ''
        for i, secdef in enumerate(SECS.get(key, [])):
            sid, stitle = secdef[0], secdef[1]
            if sid == e.get('secId'):
                n = i + 1
                sectitle = stitle
                break
        if n is None:
            print('  skip keyword row (section not found):', key, e.get('secId'))
            continue
        extra.append({'k': key, 'n': n, 'sec': sectitle, 'id': e['secId'],
                      'title': e.get('title', ''), 'text': norm(e.get('text', ''))})

allrows = []
for key in ORDER:
    rows = build_for(key)
    allrows.extend(rows)
    print('%-11s %3d rows' % (key, len(rows)))

if extra:
    print('kept keyword rows:', len(extra))
    allrows.extend(extra)

json.dump(allrows, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
print('rows:', len(allrows), 'bytes:', os.path.getsize(OUT))
