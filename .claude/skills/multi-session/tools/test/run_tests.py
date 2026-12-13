"""multi-session tools 시험 — 가짜 claude(PATH 앞) 로 sessions.py·review.py 를 실제로 돌린다. 진짜 claude·모델은 안 부른다.
사용: python3 tools/test/run_tests.py [스킬 폴더]   (약 10초, 끝 줄 n/n PASS)
고치기 전 사본에 돌려 결함 시험이 실패하는지(시험이 결함을 잡는지)도 본다."""
import json, os, subprocess, sys, tempfile, threading, time
from pathlib import Path

SKILL = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
FAKE = Path(__file__).resolve().parent / "fakeclaude"
os.chmod(FAKE / "claude", 0o755)  # 클론하면 실행 비트가 빠질 수 있다
results = []

def check(name, ok, detail=""):
    results.append((name, ok)); print(("PASS " if ok else "FAIL ") + name + (f" -- {detail}" if detail and not ok else ""))

def env_for(d, **extra):
    home = d / "home"; (home / ".claude" / "sessions").mkdir(parents=True, exist_ok=True); (home / ".claude" / "jobs").mkdir(exist_ok=True)
    e = dict(os.environ, PATH=f"{FAKE}:{os.environ['PATH']}", FAKE_DIR=str(d), HOME=str(home))
    e.update(extra); return e

def run(d, *args, env=None, timeout=60):
    return subprocess.run([sys.executable, str(SKILL / "tools" / "sessions.py"), *args], capture_output=True, text=True,
                          env=env or env_for(d), timeout=timeout, cwd=d)

def agent(i, name, state="working", status="busy"):
    return {"id": i, "name": name, "kind": "background", "state": state, "status": status}

def setup(agents, logged):
    d = Path(tempfile.mkdtemp(prefix="mstest-"))
    json.dump(agents, open(d / "agents.json", "w"))
    tf = d / "ledger.md"
    tf.write_text("# ledger — 시험\n\n## 세션\n" + "".join(f"- 2026-12-14 10:00 띄움 `{n}` (id {i}) — x\n" for i, n in logged), encoding="utf-8")
    return d, tf

# 1. 정리: 이름 앞부분이 같은 다른 task(ledger-v2) 세션은 안 지운다
d, tf = setup([agent("aaa1", "ledger-impl"), agent("bbb2", "ledger-v2-impl"), agent("ccc3", "other-x")], [("aaa1", "ledger-impl")])
r = run(d, "cleanup", "--task-file", str(tf), "--yes")
calls = (d / "calls.log").read_text()
check("정리: task 파일에 적힌 세션만 지움 (ledger-v2-impl 은 그대로)", "rm aaa1" in calls and "bbb2" not in calls, calls + r.stdout + r.stderr)

# 2. 정리 실패는 task 파일에 '정리'로 안 적힘
d, tf = setup([agent("aaa1", "ledger-impl")], [("aaa1", "ledger-impl")])
r = run(d, "cleanup", "--task-file", str(tf), "--yes", env=env_for(d, FAKE_FAIL_RM="aaa1"))
check("정리 실패: '[정리 실패]' 출력, task 파일에 정리 줄 없음", "[정리 실패]" in r.stdout and "정리 `ledger-impl`" not in tf.read_text(), r.stdout + r.stderr)

# 3. 상한: 다른 task(ledger-v2) 세션은 안 셈
d, tf = setup([agent("aaa1", "ledger-impl")] + [agent(f"v{k}", f"ledger-v2-w{k}") for k in range(3)], [("aaa1", "ledger-impl")])
r = run(d, "spawn", "--task-file", str(tf), "--role", "data", "--cwd", str(d), "--owns", "x", "--first", "go", "--permission-mode", "default", "--dry-run")
check("상한: 이 task 세션 1개만 셈 → 띄움 (다른 task 3개 무시)", r.returncode == 0 and '"dry_run": true' in r.stdout, r.stdout + r.stderr)

# 4. 권한 모드는 필수
r = run(d, "spawn", "--task-file", str(tf), "--role", "data2", "--cwd", str(d), "--owns", "x", "--first", "go", "--dry-run")
check("권한 모드 빠지면 거부 (기본 auto 로 띄우지 않음)", r.returncode != 0 and "permission-mode" in r.stderr, r.stdout + r.stderr[-300:])

# 5. 같은 이름은 거부
r = run(d, "spawn", "--task-file", str(tf), "--role", "impl", "--cwd", str(d), "--owns", "x", "--first", "go", "--permission-mode", "default", "--dry-run")
check("같은 이름(ledger-impl) 이미 있으면 거부", r.returncode != 0 and "같은 이름" in (r.stdout + r.stderr), r.stdout + r.stderr)

# 6. 감시: 잠깐 깜빡임은 무시, 계속 멈추면 알림
d, tf = setup([agent("aaa1", "ledger-impl")], [("aaa1", "ledger-impl")])
ch = d / "home" / ".claude"; (ch / "jobs" / "aaa1").mkdir(parents=True, exist_ok=True); (ch / "sessions").mkdir(parents=True, exist_ok=True)
def put(status):  # 실제 장치처럼: agents 출력 + jobs/<id>/state.json + sessions/<pid>.json (감시는 이 파일 지문이 바뀔 때 agents 를 부른다)
    json.dump([agent("aaa1", "ledger-impl", "working", status)], open(d / "agents.json", "w"))
    json.dump({"state": "working"}, open(ch / "jobs" / "aaa1" / "state.json", "w"))
    json.dump({"pid": os.getpid(), "jobId": "aaa1", "status": status}, open(ch / "sessions" / f"{os.getpid()}.json", "w"))
put("busy")
def flip():
    time.sleep(0.8); put("idle")    # 턴 끝
    time.sleep(0.6); put("busy")    # 다시 일함
    time.sleep(2.5); put("idle")    # 이번엔 계속 쉼
threading.Thread(target=flip, daemon=True).start()
t0 = time.time()
args = ["watch", "--task-file", str(tf), "--interval", "0.2", "--stall-min", "999", "--max-hours", "0.01"]
if "--settle" in (SKILL / "tools" / "sessions.py").read_text():
    args += ["--settle", "1.5"]
r = run(d, *args)
el = time.time() - t0
ev = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}
check("감시: 0.6초 깜빡임엔 안 깨고, 계속 쉬면 '일 멈춤'", ev.get("event") == "일 멈춤" and el > 4.0, f"{el:.1f}s {r.stdout} {r.stderr[-200:]}")

# 7·8. 결론 직전 검토: 한 검토자 실패해도 나머지 결과·비용, 비밀값 파일은 사본에 없음
d = Path(tempfile.mkdtemp(prefix="mstest-rv-")); data = d / "data"; data.mkdir()
(data / "answer.md").write_text("결론"); (data / ".env").write_text("SECRET=1")
e = env_for(d)
rp = subprocess.run([sys.executable, str(SKILL / "tools" / "review.py"), "persona", "--question", "q", "--files", "answer.md"],
                    capture_output=True, text=True, env=e, cwd=d, timeout=60)
(d / "roles.json").write_text(rp.stdout)
rr = subprocess.run([sys.executable, str(SKILL / "tools" / "review.py"), "run", "--question", "q", "--dir", str(data), "--made", "answer.md",
                     "--conclusion", "answer.md", "--roles", str(d / "roles.json")], capture_output=True, text=True, env=e, cwd=d, timeout=60)
out = rr.stdout + rr.stderr
check("검토: 셋 중 하나 실패해도 나머지 둘의 검토가 나옴 + 실패 비용 합산", out.count("### 검토 —") == 2 and "검토 실패" in out and "1.21" in out, out[-500:])
check("검토: 비밀값 파일(.env)은 검토자 사본에 없음", "answer.md" in out and ".env" not in out.split("보인 파일")[-1].split("\n")[0], out[-400:])

# 9. 격리 설정: 다른 키의 "none" 으로 경고가 꺼지지 않음
d, tf = setup([], [])
repo = d / "repo"; (repo / ".claude").mkdir(parents=True)
subprocess.run(["git", "init", "-q", str(repo)])
(repo / ".claude" / "settings.json").write_text(json.dumps({"worktree": {"bgIsolation": "worktree"}, "theme": "none"}))
r = run(d, "spawn", "--task-file", str(tf), "--role", "w", "--cwd", str(repo), "--owns", "src/**", "--first", "go", "--permission-mode", "default", "--dry-run")
check("격리 경고: bgIsolation 이 none 이 아니면 경고 (다른 키의 none 에 속지 않음)", "[주의]" in r.stderr, r.stderr)
(repo / ".claude" / "settings.json").write_text(json.dumps({"worktree": {"bgIsolation": "none"}}))
r = run(d, "spawn", "--task-file", str(tf), "--role", "w2", "--cwd", str(repo), "--owns", "src/**", "--first", "go", "--permission-mode", "default", "--dry-run")
check("격리 경고: bgIsolation none 이면 경고 없음", "[주의]" not in r.stderr, r.stderr)

print(f"\n{sum(ok for _, ok in results)}/{len(results)} PASS")
