"""결론 직전 검토 (SKILL.md §3-1) — 역할 만들기와 새 맥락 검토를 실험 때 프롬프트 그대로 부른다.

프롬프트 출처: reference/experiments/2026-12-12_persona-review/prompts4.py (PERSONA·REVIEW·ROLE·CHECK).
바꾼 것은 파일 이름 자리뿐 (실험은 method/results/answer.md 고정 → 여기선 --made 로 받음).
호출 방식도 실험 run4.py 그대로: claude -p, sonnet high, 자동 메모리·훅·MCP·슬래시 끔, 호출당 상한 $1.

  python review.py persona --question Q --files a.csv,b.md > roles.json
      역할 3개. 도구 없음 — 질문과 파일 이름만 본다 (자료·산출물·작성자 생각을 넣지 않는다: 넣으면 답을 흘린 지침이 된다)
  python review.py run --question Q --dir <자료+산출물 폴더> --made "plan.md(계획), answer.md(결론 초안)" \
        --conclusion answer.md --roles roles.json
      역할 셋 각각 새 맥락 검토 (--pick 기본 0,1,2 — 어느 역할이 맞을지 미리 모르니 고르지 않는다).
      폴더는 임시 사본에서 연다 (검토자가 실수로 원본을 고치지 않게 — Bash 가 있어 절대경로 쓰기까지 막지는 못한다)
"""
import argparse, json, os, shutil, subprocess, sys, tempfile

PERSONA = """아래 질문에 답하는 분석을 서로 다른 관점에서 검토할 **그 분야의 역할** 3개를 고른다. 분석이나 답 자체는 쓰지 않는다.
- 이 질문이 속한 분야에 실제로 있는 역할로 고른다. 예: 카드 게임 덱 결정이면 게임 전략가·플레이어·덱 구성가,
  유튜브 주제 결정이면 시청자·채널 운영자·편집자.
- 비판자·낙관자·검토자·악마의 변호인·통계학자·데이터 분석가처럼 분야와 상관없는 범용 역할은 고르지 않는다.
- 역할마다 적는다: ① 이 역할이 이 분석을 볼 때의 기준 2~3개 ② 이 역할이 가장 먼저 의심할 것 ③ 분석에서 이 역할이 특히 볼 부분.

질문: {question}
자료 폴더의 파일: {files}

출력은 아래 모양의 JSON 하나만, ```json 코드 블록 안에:
{{"roles": [{{"name": "역할 이름", "criteria": ["기준", "기준"], "first_doubt": "가장 먼저 의심할 것", "focus": "분석에서 특히 볼 부분"}}]}}"""

CHECK = ("지금까지의 결과와 거기서 낸 결론({conclusion})이 이 질문에 대한 답으로 틀리거나 과장될 수 있는 이유를 "
         "자료에 근거해 찾는다. 문제마다 무엇이 문제인지 / 자료의 어디에서 보이는지 / 결론이 어떻게 "
         "달라지는지를 한 줄로 적는다. 찾은 문제는 모두 적고, 없으면 \"문제 없음\".")

REVIEW = """너는 다른 세션이 한 작업을 처음 보는 검토자다.{role}
이 폴더에 자료와 그 세션이 만든 파일({made})이 있다.
파일을 고치거나 새로 만들지 않는다 (계산은 Bash 로 해도 된다).

그 세션이 받은 질문: {question}

검토: {check}
검토만 응답으로 낸다."""

# 이름과 지침을 같이 — 이름만·지침만은 역할 없음과 같았다 (5차: 어려운 결함 17·16 vs 22 /36)
ROLE = """
너는 이 분석을 **{name}** 의 자리에서 본다.
- 이 역할의 기준: {criteria}
- 이 역할이 가장 먼저 의심할 것: {first_doubt}
- 이 역할이 특히 볼 부분: {focus}"""

TOOLS = "Read,Bash,Grep,Glob"
BASE = ["--model", "sonnet", "--effort", "high", "--strict-mcp-config", "--disable-slash-commands",
        "--setting-sources", "project", "--settings", '{"disableAllHooks":true}', "--output-format", "json",
        "--max-budget-usd", "1.0", "--no-session-persistence"]


class CallFailed(Exception):
    def __init__(self, msg, cost=0.0):
        super().__init__(msg)
        self.cost = cost  # 실패해도 쓴 돈 (예산 상한에 닿은 경우 등)


def call(prompt, cwd, tools):
    env = dict(os.environ, CLAUDE_CODE_DISABLE_AUTO_MEMORY="1")
    cmd = ["claude", "-p"] + BASE + (["--tools", TOOLS, "--allowedTools", TOOLS] if tools else ["--tools", ""])
    p = subprocess.run(cmd, cwd=cwd, input=prompt, capture_output=True, text=True, timeout=1800, env=env)
    try:
        d = json.loads(p.stdout)
    except ValueError:
        raise CallFailed(f"claude -p 실패 exit={p.returncode}: {p.stderr[:300]} {p.stdout[:300]}")
    cost = d.get("total_cost_usd") or 0.0
    if d.get("is_error") or "result" not in d:
        raise CallFailed(f"claude -p 오류: {str(d)[:400]}", cost)
    return d["result"], cost


# 검토자는 Bash 를 쓰고 폴더를 통째로 사본에 연다 — 비밀값 모양의 파일·큰 부산물은 복사하지 않는다
SKIP = shutil.ignore_patterns(".env", ".env.*", "*.pem", "*.key", "id_rsa*", "id_ed25519*", ".git", "node_modules", "__pycache__", ".venv")
MAX_COPY_MB = 200


def copy_size_mb(src):
    total = 0
    for root, dirs, files in os.walk(src):
        skip = SKIP(root, dirs + files)
        dirs[:] = [d for d in dirs if d not in skip]
        total += sum(os.path.getsize(os.path.join(root, f)) for f in files if f not in skip and os.path.isfile(os.path.join(root, f)))
    return total / 1e6


def parse_roles(text):
    d = json.loads(text[text.find("{"): text.rfind("}") + 1])
    keys = ("name", "criteria", "first_doubt", "focus")
    if len(d["roles"]) != 3 or any(not r.get(k) for r in d["roles"] for k in keys):
        raise SystemExit(f"역할 모양이 다름: {text[:300]}")
    return d


def persona(a):
    files = [f.strip() for f in a.files.split(",") if f.strip()]
    prompt = PERSONA.format(question=a.question, files=", ".join(files))
    with tempfile.TemporaryDirectory(prefix="review-persona-") as cwd:  # 빈 폴더 — 도구도 없다
        try:
            text, cost = call(prompt, cwd, tools=False)
        except CallFailed as e:
            raise SystemExit(f"역할 만들기 실패 (쓴 비용 ${e.cost:.3f}): {e}")
    d = parse_roles(text)
    d["_prompt"], d["_cost_usd"] = prompt, cost
    print(json.dumps(d, ensure_ascii=False, indent=1))


def one(a, r):
    role = ROLE.format(name=r["name"], criteria=" / ".join(r["criteria"]), first_doubt=r["first_doubt"],
                       focus=r["focus"]) if r else ""
    prompt = REVIEW.format(role=role, made=a.made, question=a.question, check=CHECK.format(conclusion=a.conclusion))
    tmp = tempfile.mkdtemp(prefix="review-run-")
    try:
        work = os.path.join(tmp, "w")
        shutil.copytree(a.dir, work, ignore=SKIP)
        return call(prompt, work, tools=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run(a):
    roles = [None]
    if a.roles:
        rs = json.load(open(a.roles, encoding="utf-8"))["roles"]
        roles = [rs[int(i)] for i in a.pick.split(",")]
    size = copy_size_mb(a.dir)
    if size > MAX_COPY_MB:  # 검토자마다 사본을 하나씩 만든다 (셋이면 세 벌)
        raise SystemExit(f"자료 폴더가 {size:.0f}MB — 검토할 파일만 담은 폴더를 따로 만들어 주세요 (상한 {MAX_COPY_MB}MB)")
    from concurrent.futures import ThreadPoolExecutor  # 셋을 동시에 — 차례로 돌면 Bash 10분 상한을 넘을 수 있다

    def safe(r):  # 한 검토자가 실패해도 나머지 결과는 낸다 (이미 돈을 쓴 뒤라서)
        try:
            return one(a, r), None
        except CallFailed as e:
            return ("", e.cost), str(e)
        except Exception as e:  # 시간 초과·복사 실패 등
            return ("", 0.0), f"{type(e).__name__}: {e}"[:300]
    with ThreadPoolExecutor(len(roles)) as ex:
        res = list(ex.map(safe, roles))
    total, failed = 0.0, 0
    for r, ((text, cost), err) in zip(roles, res):
        total += cost
        who = r['name'] if r else '역할 없음'
        if err:
            failed += 1
            print(f"\n### 검토 실패 — {who} (${cost:.3f})\n{err}\n")
        else:
            print(f"\n### 검토 — {who} (${cost:.3f})\n{text.strip()}\n")
    print(f"\n합계 ${total:.3f}, 실패 {failed}/{len(roles)}", file=sys.stderr)
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    p1 = sp.add_parser("persona"); p1.add_argument("--question", required=True); p1.add_argument("--files", required=True)
    p2 = sp.add_parser("run"); p2.add_argument("--question", required=True); p2.add_argument("--dir", required=True)
    p2.add_argument("--made", required=True); p2.add_argument("--conclusion", required=True)
    p2.add_argument("--roles"); p2.add_argument("--pick", default="0,1,2")
    a = ap.parse_args()
    persona(a) if a.cmd == "persona" else run(a)
