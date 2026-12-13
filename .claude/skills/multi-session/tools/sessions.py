#!/usr/bin/env python3
"""여러 세션 방식의 작업 세션 띄우기·상태·정리 (multi-session sessions.md).

  spawn   --task-file F --role R --cwd D --owns "경로,경로" --first "첫 지시" --permission-mode <이 세션과 같은 모드>
          [--coordinator 이름] [--max 3] [--model M] [--effort E] [--add-dir D1,D2] [--dry-run]
  status  --task-file F
  cleanup --task-file F [--yes]
  watch   --task-file F [--interval 30] [--settle 60] [--stall-min 30] [--max-hours 4]   (일이 생기면 JSON 한 줄 내고 끝남 — 백그라운드로)

task = task 파일 이름(확장자 뺀 것). 띄운 세션은 task 파일 끝 '## 세션' 절에 한 줄씩 남긴다 (이름은 재개하면 바뀔 수 있어 id도).
이 task 의 세션 = '## 세션' 절에 id 가 적힌 bg 세션 — 상한·상태·정리·감시가 모두 이것만 센다 (이름 앞부분으로 고르면
`ledger` 를 정리할 때 다른 task `ledger-v2-*` 까지 지운다). 상한은 여기서 센다 (지침이 아니라 명령이 거부).
"""
import argparse, datetime, json, os, re, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent  # 스킬 폴더
RULE_FILES = [HERE / "worker.md", HERE / "session-worker.md"]


def agents():
    r = subprocess.run(["claude", "agents", "--json"], capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        sys.exit(f"claude agents --json 실패: {r.stderr.strip()[:300]}")
    return json.loads(r.stdout or "[]")


def logged_ids(task_file):
    """task 파일 '## 세션' 절에 sessions.py 가 적은 id 들 (띄움 줄 `(id <id>)`)."""
    p = Path(task_file)
    text = p.read_text(encoding="utf-8") if p.exists() else ""
    sec = text.split("\n## 세션", 1)[1] if "\n## 세션" in "\n" + text else ""
    return set(re.findall(r"\(id ([0-9A-Za-z_-]+)\)", sec))


def mine(task_file, rows=None):
    ids = logged_ids(task_file)
    return [a for a in (agents() if rows is None else rows) if a.get("kind") == "background" and a.get("id") in ids]


def alive(pid):
    try:
        os.kill(int(pid), 0)
    except (ProcessLookupError, ValueError, TypeError):
        return False
    except PermissionError:
        return True
    return True


CLAUDE_HOME = Path.home() / ".claude"
AGENTS_SAFETY = 600   # watch: 지문이 그대로여도 이 간격(초)마다 한 번은 agents 로 확인 (새로 적힌 id·형식 변화 대비)
CALLS = [0]           # watch 가 루프에서 부른 agents 횟수 (시험용)


def file_sig(ids):
    """bg 세션 상태의 값싼 지문 — ~/.claude/jobs/<id>/state.json 의 state + 세션 파일(sessions/<pid>.json, jobId)의 status·살아 있음.
    `claude agents` 는 실행마다 무겁다 (WSL 에선 Windows 쪽 reg.exe 2번 + Windows PATH 50곳을 훑어 C: 끊김을 불렀다 — 작성자 측정 2026-12-13) —
    watch 는 이 지문이 바뀔 때만 agents 를 부른다. 내부 형식이라 읽기 실패는 None (그러면 지문이 바뀐 것으로 보고 agents 로 확인)."""
    sig = {}
    for i in ids:
        try:
            sig[i] = [json.loads((CLAUDE_HOME / "jobs" / i / "state.json").read_text()).get("state"), None, False]
        except (OSError, ValueError):
            sig[i] = [None, None, False]
    for f in (CLAUDE_HOME / "sessions").glob("*.json"):
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if d.get("jobId") in sig and alive(d.get("pid")):  # /proc 는 macOS 에 없다
            sig[d["jobId"]][1:] = [d.get("status"), True]
    return {i: tuple(v) for i, v in sig.items()}


def git_guard_warnings(paths, task_file, base="."):
    """git 저장소 안 경로면 bg 세션 worktree 격리 장치를 알린다 (sessions.md 1 끝, F10). 막지는 않는다.
    상대 경로는 base(--cwd) 기준 — 이 명령을 실행한 폴더 기준으로 풀면 헛경보가 난다 (2026-12-13, 스킬 저장소에서 실행)."""
    out = []
    for raw in list(paths) + [task_file]:
        d = (Path(base) / (raw.split("*")[0] or ".")).resolve()
        while not d.exists() and d != d.parent:
            d = d.parent
        if d.is_file():
            d = d.parent
        r = subprocess.run(["git", "-C", str(d), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
        if r.returncode != 0:
            continue
        top = Path(r.stdout.strip())
        if isolation_off(top):
            continue
        what = "task 파일" if raw == task_file else "맡은 파일"
        out.append(f"[주의] {what} {raw} 는 git 저장소 {top} 안 — bg 세션은 쓰기 전에 worktree 격리를 요구받는다 (sessions.md 1 끝)")
    return out


def isolation_off(top):
    """저장소·로컬·사용자 설정 어디든 worktree.bgIsolation == "none" 이면 격리 장치가 꺼진 것."""
    for cfg in (top / ".claude" / "settings.json", top / ".claude" / "settings.local.json", Path.home() / ".claude" / "settings.json"):
        try:
            d = json.loads(cfg.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and isinstance(d.get("worktree"), dict) and d["worktree"].get("bgIsolation") == "none":
            return True
    return False


def task_name(task_file):
    return Path(task_file).stem


def log_line(task_file, text):
    p = Path(task_file)
    body = p.read_text(encoding="utf-8") if p.exists() else ""
    if "\n## 세션" not in "\n" + body:
        body = body.rstrip("\n") + "\n\n## 세션\n"
    p.write_text(body.rstrip("\n") + "\n" + text + "\n", encoding="utf-8")


def spawn(a):
    task = task_name(a.task_file)
    name = f"{task}-{a.role}"
    rows = agents()
    live = mine(a.task_file, rows)
    if any(x.get("name") == name for x in rows if x.get("kind") == "background"):
        sys.exit(f"[거부] 같은 이름이 이미 있음: {name} — 이어서 시키려면 SendMessage, 새로 띄우려면 다른 역할 이름")
    if len(live) >= a.max:
        names = ", ".join(f"{x['name']}({x.get('state')})" for x in live)
        sys.exit(f"[거부] 상한 {a.max} 도달 — 지금 {len(live)}개: {names}. 끝난 세션을 cleanup 하거나, 늘릴 이유를 사용자에게 말하고 --max")
    for w in git_guard_warnings([x.strip() for x in a.owns.split(",") if x.strip()], a.task_file, a.cwd):
        print(w, file=sys.stderr)
    rules = "\n\n".join(f.read_text(encoding="utf-8") for f in RULE_FILES)
    role = (f"\n\n## 이 세션\n- 이름: {name} / 역할: {a.role}\n- task 파일: {Path(a.task_file).resolve()}\n"
            f"- 맡은 파일(이 밖은 고치지 않는다): {a.owns}\n"
            f"- 소통용 세션: {a.coordinator or '(없음 — task 파일에만 남긴다)'}\n")
    cmd = ["claude", "--bg", "-n", name, "--permission-mode", a.permission_mode,
           "--append-system-prompt", rules + role]
    if a.model:
        cmd += ["--model", a.model]
    if a.effort:
        cmd += ["--effort", a.effort]
    for d in filter(None, a.add_dir.split(",")):
        cmd += ["--add-dir", d.strip()]
    cmd.append(a.first)  # 첫 지시에는 다른 세션 이름을 넣지 않는다 (bg 세션 제목이 됨 — board gotchas)
    if a.dry_run:
        print(json.dumps({"dry_run": True, "cwd": a.cwd, "cmd": ["<rules+role>" if x == rules + role else x for x in cmd]}, ensure_ascii=False))
        return
    r = subprocess.run(cmd, cwd=a.cwd, capture_output=True, text=True, timeout=60)
    out = (r.stdout + r.stderr).strip()
    if "not trusted" in out:  # cwd 와 --add-dir 둘 다 이 문구로 거부된다 — 어느 폴더인지는 claude 출력이 말한다 (F13)
        sys.exit(f"[거부] 신뢰 안 된 폴더 — claude 출력: {out[:300]}\n사람이 그 폴더에서 `claude`를 한 번 열어 신뢰를 수락해야 함 (cwd {a.cwd}, --add-dir {a.add_dir or '없음'})")
    m = re.search(r"backgrounded\s*·\s*(\w+)\s*·\s*(.+)", out)
    if r.returncode != 0 or not m:
        sys.exit(f"[실패] claude --bg 출력: {out[:500]}")
    sid = m.group(1)
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    log_line(a.task_file, f"- {ts} 띄움 `{name}` (id {sid}) — {a.role} — 맡은 파일: {a.owns} — 폴더 {a.cwd} — 모드 {a.permission_mode}" + (f" — {a.model or '세션 모델'} {a.effort}" if a.effort else (f" — {a.model}" if a.model else "")))
    print(json.dumps({"name": name, "id": sid, "live_after": len(live) + 1, "max": a.max}, ensure_ascii=False))


def status(a):
    rows = mine(a.task_file)
    for x in rows:
        print(f"{x['name']}\t{x.get('state') or x.get('status')}\t{x.get('id')}")
    print(f"합계 {len(rows)}")


def cleanup(a):
    rows = mine(a.task_file)
    if not a.yes:
        print("지울 세션 — task 파일에 id 가 적힌 것만 (--yes 로 실행):")
        for x in rows:
            print(f"  {x['name']}\t{x.get('state')}\t{x.get('id')}")
        return
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    failed = 0
    for x in rows:
        subprocess.run(["claude", "stop", x["id"]], capture_output=True, text=True, timeout=30)  # 이미 끝난 세션이면 실패해도 정상
        r = subprocess.run(["claude", "rm", x["id"]], capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            failed += 1
            print(f"[정리 실패] {x['name']} (id {x['id']}): {(r.stdout + r.stderr).strip()[:200]}")
            continue
        log_line(a.task_file, f"- {ts} 정리 `{x['name']}` (id {x['id']})")
    left = mine(a.task_file)
    print(f"정리 {len(rows) - failed}개, 실패 {failed}개, 남은 것 {len(left)}개")
    if left:
        sys.exit(1)


def watch(a):
    """조용한 멈춤 감지 (sessions.md 4). LLM 없이 상태만 보고, 일이 생기면 한 줄 내고 끝난다 —
    소통용이 백그라운드로 돌려 두면 끝나는 순간 하네스가 깨운다. task 하나에 묶이고 상한 시간이 있어 상시 실행이 아니다."""
    import time
    task, tf = task_name(a.task_file), Path(a.task_file)
    def tracked():  # task 파일에 id 가 적힌 세션만 — 작업 세션이 시험용으로 띄웠다 지운 세션은 무시 (헛경보가 났었다)
        return mine(a.task_file)

    def st(x):  # bg 세션은 턴을 마쳐도 state=working 으로 남고 status=idle 이 된다 (2026-12-12 실측) — 둘을 합쳐 본다
        if x.get("state") == "blocked" and x.get("status") == "idle" and not x.get("waitingFor"):
            return "idle"  # 막 띄워 첫 입력 대기 — 승인 대기는 status=waiting + waitingFor (2026-12-12 실측)
        return "idle" if x.get("state") == "working" and x.get("status") == "idle" else x.get("state")

    prev = {x["id"]: (x["name"], st(x)) for x in tracked()}
    if not prev:
        sys.exit("[감시 안 함] 이 task 의 세션이 없음")
    start = time.time()
    now, sig, checked = dict(prev), file_sig(list(prev)), time.time()
    pending = {}  # working 에서 벗어난 세션 id → (처음 본 시각, 그때 이전 상태) — --settle 초 동안 그대로여야 알린다

    def done(kind, **kw):
        print(json.dumps({"event": kind, "task": task, **kw}, ensure_ascii=False))
        sys.exit(0)

    while True:
        time.sleep(a.interval)
        new_sig = file_sig(list(prev))
        if new_sig != sig or pending or time.time() - checked >= AGENTS_SAFETY:  # 지문이 그대로면 agents 를 안 부른다 (지켜보는 변화가 있으면 부른다)
            try:
                now = {x["id"]: (x["name"], st(x)) for x in tracked()}
            except (SystemExit, subprocess.TimeoutExpired, json.JSONDecodeError):
                continue  # 목록 조회가 한 번 실패한 건 멈춤이 아니다
            sig, checked = new_sig, time.time()
            CALLS[0] += 1
        gone = [prev[i][0] for i in prev if i not in now]
        if not now:
            done("모두 끝남", gone=gone)
        if gone:
            done("세션 사라짐", gone=gone, live={n: s for n, s in now.values()})
        t = time.time()
        for i in now:  # working↔idle 깜빡임마다 깨우지 않는다 — 소통용이 10번 넘게 깬 적이 있다
            if now[i][1] == "working":
                pending.pop(i, None)
            elif i in prev and prev[i][1] == "working" and i not in pending:
                pending[i] = (t, prev[i][1])
        moved = {now[i][0]: f"{pending[i][1]}→{now[i][1]}" for i in now if i in pending and t - pending[i][0] >= a.settle}
        if moved:
            done("일 멈춤", changed=moved, hint="done·idle=턴 끝(정상), blocked=승인 대기(waitingFor) — claude logs <id> 로 확인")
        prev.update(now)
        quiet = (time.time() - tf.stat().st_mtime) / 60
        if quiet >= a.stall_min and all(s == "working" for _, s in now.values()):
            done("진척 없음", quiet_min=round(quiet), hint="working 인데 task 파일이 안 바뀜 — 로그 확인")
        if time.time() - start >= a.max_hours * 3600:
            done("감시 시간 끝", live={n: s for n, s in now.values()}, agents_calls=CALLS[0])


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("spawn")
    s.add_argument("--task-file", required=True)
    s.add_argument("--role", required=True)
    s.add_argument("--cwd", required=True)
    s.add_argument("--owns", required=True)
    s.add_argument("--first", required=True)
    s.add_argument("--coordinator", default="")
    s.add_argument("--max", type=int, default=3)
    s.add_argument("--permission-mode", required=True, choices=["default", "acceptEdits", "auto", "plan", "dontAsk", "bypassPermissions"],
                   help="이 세션과 같은 모드 — 기본값을 두지 않는다 (모르는 사이 auto 로 띄우지 않게)")
    s.add_argument("--model", default="")
    s.add_argument("--effort", default="", choices=["", "low", "medium", "high", "xhigh", "max"], help="routing.md 표로 고른다")
    s.add_argument("--add-dir", default="", help="쉼표로 여러 개 — cwd는 CLAUDE.md·메모리가 필요한 폴더, 작업 폴더가 따로면 여기")
    s.add_argument("--dry-run", action="store_true")
    for n in ("status", "cleanup", "watch"):
        q = sub.add_parser(n)
        q.add_argument("--task-file", required=True)
        if n == "cleanup":
            q.add_argument("--yes", action="store_true")
        if n == "watch":
            q.add_argument("--interval", type=float, default=30, help="초")
            q.add_argument("--settle", type=float, default=60, help="working 에서 벗어난 상태가 이만큼(초) 그대로여야 알림 — 깜빡임 무시")
            q.add_argument("--stall-min", type=float, default=30, help="모두 working 인데 task 파일이 이만큼 안 바뀌면 알림")
            q.add_argument("--max-hours", type=float, default=4)
    a = p.parse_args()
    {"spawn": spawn, "status": status, "cleanup": cleanup, "watch": watch}[a.cmd](a)


if __name__ == "__main__":
    main()
