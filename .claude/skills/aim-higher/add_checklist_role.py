"""끝 검토에 강연 체크리스트 역할을 붙이고, 판정 근거인 이 세션의 동작 기록을 검토 폴더에 넣는다.
사용: python3 add_checklist_role.py roles.json <검토 폴더>  → review.py run ... --dir <검토 폴더> --roles roles.json --pick 0,1,2,3
      python3 add_checklist_role.py --log <검토 폴더>      → 동작 기록만 (검토를 Agent 서브에이전트로 띄울 때 — 지시문에 그 파일을 가리킨다)
검토자는 폴더만 본다 — 결과 파일만 주면 서브에이전트 지시문·검색·스크립트 실행이 안 보여 "안 함"으로 잘못 판정한다 (invoke-check A1, 2026-12-16).
기록은 CLAUDE_CODE_SESSION_ID 로 찾은 지금 세션의 도구 호출 (최근 400건)."""
import glob, json, os, sys

def tool_line(c):
    n, x = c['name'], c.get('input', {})
    if n == 'Agent': return f"Agent [{x.get('model')}/{x.get('effort')}] {x.get('description')} :: {x.get('prompt', '')[:5000]}"
    if n == 'Bash': return 'Bash ' + x.get('command', '')[:300]
    if n in ('Read', 'Write', 'Edit'): return f"{n} {x.get('file_path', '')}" + (' :: ' + x.get('content', '')[:200] if n == 'Write' else '')
    if n == 'Skill': return f"Skill {x.get('skill', '')} {str(x.get('args', ''))[:200]}"
    if n in ('WebSearch', 'WebFetch'): return f"{n} {x.get('query') or x.get('url')}"
    return f"{n} {json.dumps(x, ensure_ascii=False)[:300]}"

def process_log(out_dir):
    sid = os.environ.get('CLAUDE_CODE_SESSION_ID')
    hits = glob.glob(os.path.expanduser(f'~/.claude/projects/*/{sid}.jsonl')) if sid else []
    if not hits:
        print('동작 기록 못 찾음 (CLAUDE_CODE_SESSION_ID 없음) — 검토 폴더에 단계 산출물을 파일로 넣을 것', file=sys.stderr); return
    ev = []
    for line in open(hits[0], encoding='utf-8'):
        try: d = json.loads(line)
        except ValueError: continue
        if d.get('type') != 'assistant': continue
        for c in d.get('message', {}).get('content', []):
            if isinstance(c, dict) and c.get('type') == 'tool_use':
                ev.append(f"{d.get('timestamp', '')[11:19]}Z {tool_line(c)}".replace('\n', ' '))
    ev = ev[-400:]
    with open(os.path.join(out_dir, 'process_log.txt'), 'w', encoding='utf-8') as f:
        f.write('# 이 세션의 동작 기록 (도구 호출 순서, 최근 400건) — 착수 글의 단계를 실제로 했나는 이것으로 판정 (Agent 지시문·검색·스크립트가 여기 있다 — 폴더에 산출물이 없어도 기록에 있으면 함)\n')
        f.write('\n'.join(f'{i:4} {e}' for i, e in enumerate(ev)))
    print(f'동작 기록 {len(ev)}건 → {out_dir}/process_log.txt')

if sys.argv[1] == '--log':
    process_log(sys.argv[2]); sys.exit()
p = sys.argv[1]
d = json.load(open(p, encoding='utf-8'))
role = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'checklist-role.json'), encoding='utf-8'))
if not any(r.get('name') == role['name'] for r in d['roles']):
    d['roles'].append(role)
json.dump(d, open(p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
if len(sys.argv) > 2: process_log(sys.argv[2])
else: print('검토 폴더를 안 줌 — 동작 기록 없이 결과 파일만으로 판정하게 된다', file=sys.stderr)
print(f"역할 {len(d['roles'])}개 — --pick {','.join(str(i) for i in range(len(d['roles'])))}")
