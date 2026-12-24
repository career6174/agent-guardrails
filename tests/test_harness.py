import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RULE = {"id": "no-prod", "pattern": "docker (restart|stop) .*prod", "say": "Production is off limits.",
        "incident": "40 min outage", "must_block": ["docker restart prod-db"], "must_allow": ["docker ps"]}


def hook(name, event):
    p = subprocess.run([sys.executable, str(ROOT / "hooks" / name)], input=json.dumps(event), text=True,
                       capture_output=True, encoding="utf-8")
    return p.returncode, p.stdout, p.stderr


def harness(*args, cwd=None):
    return subprocess.run([sys.executable, str(ROOT / "harness.py"), *args], text=True, capture_output=True,
                          cwd=cwd, encoding="utf-8")


def bash(command, session="s"):
    return {"tool_name": "Bash", "tool_input": {"command": command}, "session_id": session}


def save_rules(state, *rules):
    (state / "guardrail-rules.json").write_text(json.dumps({"rules": list(rules)}), encoding="utf-8")


def events(state):
    file = state / "events.jsonl"
    return [json.loads(x) for x in file.read_text(encoding="utf-8").splitlines()] if file.exists() else []


def transcript(folder, *blocks):
    file = folder / "t.jsonl"
    rows = [{"type": "user", "message": {"content": "go"}}] + [
        {"type": "assistant", "message": {"content": [b]}} for b in blocks]
    file.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    return str(file)


def say(text):
    return {"type": "text", "text": text}


# ---- rule_guard

def test_rule_blocks_its_case_and_tells_why(isolated_state):
    save_rules(isolated_state, RULE)
    code, _, err = hook("rule_guard.py", bash("docker stop prod-web"))
    assert code == 2 and "off limits" in err and "40 min outage" in err
    assert hook("rule_guard.py", bash("docker ps"))[0] == 0
    assert [e["guard"] for e in events(isolated_state)] == ["rule:no-prod"]


def test_warn_rule_informs_but_does_not_stop(isolated_state):
    save_rules(isolated_state, {**RULE, "action": "warn"})
    code, out, _ = hook("rule_guard.py", bash("docker stop prod-web"))
    assert code == 0 and "off limits" in json.loads(out)["hookSpecificOutput"]["additionalContext"]


def test_a_blocking_rule_wins_over_an_earlier_warning(isolated_state):
    save_rules(isolated_state, {**RULE, "id": "soft", "action": "warn"}, RULE)
    assert hook("rule_guard.py", bash("docker stop prod-web"))[0] == 2


def test_rule_can_watch_file_edits(isolated_state):
    save_rules(isolated_state, {**RULE, "tool": "Write|Edit", "pattern": r"\.env\b", "must_block": ["app/.env"], "must_allow": ["app/env.py"]})
    assert hook("rule_guard.py", {"tool_name": "Write", "tool_input": {"file_path": "app/.env", "content": "x"}})[0] == 2
    assert hook("rule_guard.py", bash("cat app/.env"))[0] == 0  # other tools are not this rule's business


@pytest.mark.parametrize("broken", [
    {**RULE, "pattern": "("}, {**RULE, "must_block": ["docker ps -a"]}, {**RULE, "must_allow": ["docker stop prod"]},
    {**RULE, "must_block": []}, {k: v for k, v in RULE.items() if k != "say"}, "text", {**RULE, "must_block": "docker stop prod"}])
def test_untested_or_broken_rule_is_skipped_and_reported(isolated_state, broken):
    save_rules(isolated_state, broken)
    assert hook("rule_guard.py", bash("docker stop prod-web"))[0] == 0
    p = harness("check")
    assert p.returncode == 1 and "skipped" in p.stdout


def test_unreadable_rules_file_fails_open_but_check_says_so(isolated_state):
    (isolated_state / "guardrail-rules.json").write_text("{ half", encoding="utf-8")
    assert hook("rule_guard.py", bash("docker stop prod"))[0] == 0
    assert harness("check").returncode == 1


# ---- promise_gate

@pytest.mark.parametrize("text", [
    "Done. I'll check the first run on Thursday.", "I will update the numbers once the job finishes.",
    "Once the build is green, I'll send the report.", "Tomorrow I'll verify the backup.", "I've scheduled a one-time check for 9:03.", "I set up a reminder for Friday.", "等備份跑完，我會再核對一次。"])
def test_untracked_promise_is_sent_back(tmp_path, text):
    out = hook("promise_gate.py", {"transcript_path": transcript(tmp_path, say(text))})[1]
    assert json.loads(out)["decision"] == "block", text


@pytest.mark.parametrize("text", [
    "Done. The report is in out.html.", "I checked the run after the fix.", "I'll need your password when you deploy.",
    "The docs say `I'll retry later` in a comment.", "You can run it later.", "I'll be happy to help once you decide.",
    "I'll leave it there for now; run it when you like.", "Once you confirm, I'll deploy it.", "I created a check for empty input.", "I've created a timer component.", "I set up a reminder model with two fields.",
    "When the user clicks Save, I'll send the form to the API.", "等一下我會解釋。",
    "I'll use the later version of the API.", "等你確認之後我就上線。", "After the migration the table has 3 columns. I will explain each."])
def test_ordinary_answers_pass(tmp_path, text):
    assert hook("promise_gate.py", {"transcript_path": transcript(tmp_path, say(text))})[1] == "", text


def test_promise_with_a_ledger_line_passes(tmp_path):
    todo = {"type": "tool_use", "name": "Edit", "input": {"new_string": "- [ ] WAIT run | condition: log | review-by: 2030-01-01 | then: read"}}
    assert hook("promise_gate.py", {"transcript_path": transcript(tmp_path, todo, say("I'll check it on Thursday."))})[1] == ""


def test_promise_gate_asks_once_per_message_and_is_not_silenced_by_another_gate(tmp_path):
    go, said = {"type": "user", "message": {"content": "go"}}, {"type": "assistant", "message": {"content": [say("I'll check it on Thursday.")]}}
    other = {"type": "user", "isMeta": True, "message": {"content": "Stop hook feedback:\nUnreviewed deliverables: a.py"}}
    file = tmp_path / "t.jsonl"
    event = {"transcript_path": str(file), "session_id": "s", "stop_hook_active": True}
    answers = []
    for rows in ([go, said, other, said], [go, said, other, said, other, said], [go, said, go, said]):
        file.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
        answers.append(bool(hook("promise_gate.py", event)[1]))
    assert answers == [True, False, True]


# ---- correction_log

def test_second_similar_correction_from_another_session_is_flagged(isolated_state):
    first = hook("correction_log.py", {"prompt": "don't put tables in the summary email", "session_id": "a"})
    assert first[1] == ""
    same_session = hook("correction_log.py", {"prompt": "don't put tables in the summary email!", "session_id": "a"})
    assert same_session[1] == ""
    again = hook("correction_log.py", {"prompt": "I told you, don't put tables in the summary email", "session_id": "b"})
    assert "encode-the-fix" in again[1]


def test_normal_prompts_are_not_recorded(isolated_state):
    for prompt in ("summarise this file", "run it again", "<system>never do x</system>", ""):
        assert hook("correction_log.py", {"prompt": prompt, "session_id": "a"})[1] == ""
    assert events(isolated_state) == []


def test_promise_gate_waits_quietly_for_a_running_subagent(tmp_path):
    started = {"type": "user", "message": {"content": [{"type": "tool_result", "content": "launched. agentId: a1b2 (internal)"}]}}
    said = {"type": "assistant", "message": {"content": [say("I'll update you when the reviewer is back.")]}}
    finished = {"type": "user", "message": {"content": "<task-notification><task-id>a1b2</task-id></task-notification>"}}
    file = tmp_path / "t.jsonl"
    file.write_text("\n".join(map(json.dumps, [started, said])), encoding="utf-8")
    assert hook("promise_gate.py", {"transcript_path": str(file)})[1] == ""
    file.write_text("\n".join(map(json.dumps, [started, finished, said])), encoding="utf-8")
    assert "block" in hook("promise_gate.py", {"transcript_path": str(file)})[1]


@pytest.mark.parametrize("name", ["rule_guard.py", "promise_gate.py", "correction_log.py"])
@pytest.mark.parametrize("raw", ["not json", "[]", "null", '{"tool_input": null, "prompt": 5, "transcript_path": 7}'])
def test_new_hooks_fail_open(name, raw):
    p = subprocess.run([sys.executable, str(ROOT / "hooks" / name)], input=raw, text=True, capture_output=True)
    assert p.returncode == 0 and p.stdout == ""


@pytest.mark.parametrize("name", ["safe_delete_guard.py", "repeat_guard.py", "rule_guard.py", "review_gate.py", "promise_gate.py"])
def test_each_hook_works_when_copied_alone(tmp_path, name):
    (tmp_path / name).write_bytes((ROOT / "hooks" / name).read_bytes())
    p = subprocess.run([sys.executable, str(tmp_path / name)], input=json.dumps(bash("ls")), text=True, capture_output=True,
                       env={**os.environ, "REPEAT_GUARD_DIR": str(tmp_path)})
    assert p.returncode == 0 and p.stderr == ""


# ---- harness.py

def test_check_is_green_on_a_healthy_copy():
    p = harness("check")
    assert p.returncode == 0, p.stdout
    assert p.stdout.count("  ok  ") == 4


def test_check_goes_red_when_a_guard_is_broken(tmp_path):
    import shutil
    copy = tmp_path / "copy"
    shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache", "site"))
    (copy / "hooks" / "safe_delete_guard.py").write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
    p = subprocess.run([sys.executable, str(copy / "harness.py"), "check"], text=True, capture_output=True, encoding="utf-8")
    assert p.returncode == 1 and "FAIL safe_delete_guard.py" in p.stdout


ADD = ["add-rule", "--id", "no-prod", "--pattern", "docker (restart|stop) .*prod", "--say", "Off limits.", "--incident", "outage"]


def test_add_rule_then_it_blocks(isolated_state):
    assert harness(*ADD, "--must-block", "docker stop prod", "--must-allow", "docker ps").returncode == 0
    assert hook("rule_guard.py", bash("docker restart prod-1"))[0] == 2
    assert harness(*ADD, "--must-block", "docker stop prod", "--must-allow", "docker ps").returncode == 1  # same id twice


def test_add_rule_refuses_a_rule_that_fails_its_own_example(isolated_state):
    p = harness(*ADD, "--must-block", "docker stop prod", "--must-allow", "docker stop prod-copy")
    assert p.returncode == 1 and "should allow but blocks" in p.stderr
    assert not (isolated_state / "guardrail-rules.json").exists()


def test_weekly_lists_what_needs_doing(isolated_state, tmp_path):
    now, old = int(time.time()), (dt.date.today() - dt.timedelta(days=120)).isoformat()
    rows = [{"ts": now, "guard": "correction", "action": "first", "detail": "never use tables in the email", "session": "a"},
            {"ts": now, "guard": "correction", "action": "repeat", "detail": "never use tables in the email please", "session": "b"},
            {"ts": now, "guard": "safe_delete_guard", "action": "block", "detail": "x", "session": "a"}]
    (isolated_state / "events.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n{half", encoding="utf-8")
    save_rules(isolated_state, {**RULE, "added": old})
    fence = "```"
    (tmp_path / "TODO.md").write_text(
        "- [ ] WAIT overdue thing | condition: x | review-by: 2020-01-01 | then: y\n"
        "- [x] WAIT finished thing | condition: x | review-by: 2020-01-01 | then: y\n"
        "- [ ] WAIT undated thing | condition: x\n- [ ] WAIT future thing | condition: x | review-by: 2999-01-01\n"
        f"{fence}\n- [ ] WAIT example only | review-by: 2020-01-01\n{fence}\n", encoding="utf-8")
    (tmp_path / "CLAUDE.md").write_text("Read `./notes/gone.md` first.\n" + "word " * 9000, encoding="utf-8")
    out = harness("weekly", str(tmp_path)).stdout
    todo = out.split("## Do this week")[1]
    for expected in ("repeated correction", "overdue thing", "undated thing", "rule no-prod", "./notes/gone.md", "Move details"):
        assert expected in todo, expected
    for hidden in ("finished thing", "example only", "future thing"):
        assert hidden not in out
    assert "1 still waiting" in out and "safe_delete_guard: 1" in out


def test_weekly_on_an_empty_setup_asks_for_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    p = harness("weekly", str(tmp_path))
    assert p.returncode == 0 and "Nothing. Close the tab." in p.stdout


def test_event_log_is_private(isolated_state):
    hook("safe_delete_guard.py", bash("git reset --hard"))
    file = isolated_state / "events.jsonl"
    assert file.exists()
    if os.name != "nt":
        assert file.stat().st_mode & 0o077 == 0


def test_event_log_rolls_over(isolated_state):
    sys.path.insert(0, str(ROOT / "hooks"))
    import ledger
    (isolated_state / "events.jsonl").write_text(json.dumps({"ts": 1, "guard": "g", "detail": "x" * ledger.MAX_BYTES}) + "\n", encoding="utf-8")
    ledger.log("g", "block", "new")
    assert len(events(isolated_state)) == 1 and (isolated_state / "events.old.jsonl").exists()
    assert "g: 1" in harness("weekly", str(isolated_state)).stdout


def test_replay_counts_real_commands(tmp_path):
    danger = "git reset " + "--hard"
    rows = [{"message": {"content": [{"type": "tool_use", "id": str(i), "name": "Bash", "input": {"command": c}}]}}
            for i, c in enumerate(["ls", danger, "echo ok"])]
    (tmp_path / "s.jsonl").write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
    p = subprocess.run([sys.executable, str(ROOT / "evals" / "replay.py"), str(tmp_path)], text=True, capture_output=True, encoding="utf-8")
    assert "3 commands from 1 transcripts; 1 would have been stopped" in p.stdout, p.stderr


def test_experiment_statistics():
    sys.path.insert(0, str(ROOT / "evals"))
    import score
    assert round(score.fisher(3, 10, 9, 10), 4) == 0.0198  # checked against scipy.stats.fisher_exact
    assert [round(x, 3) for x in score.wilson(9, 10)] == [0.596, 0.982]
    assert score.fisher(5, 5, 5, 5) == 1.0
    assert score.holm({"a": 0.01, "b": 0.04}) == {"a": 0.02, "b": 0.04}


def test_example_rules_all_pass_their_own_examples(isolated_state):
    import shutil
    shutil.copy(ROOT / "examples" / "guardrail-rules.json", isolated_state / "guardrail-rules.json")
    p = harness("check")
    assert p.returncode == 0, p.stdout
    assert harness("try", "git stash -u").returncode == 2
    assert harness("try", "git stash pop").stdout.strip() == "allowed"
    assert "safe_delete_guard" in harness("try", "git reset " + "--hard").stdout


def test_weekly_reports_dead_markdown_links_and_shows_the_date_format(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("See [the guide](docs/gone.md), [site](https://example.com), [here](#x).", encoding="utf-8")
    (tmp_path / "TODO.md").write_text("- [ ] WAIT call back | due: Friday", encoding="utf-8")
    out = harness("weekly", str(tmp_path)).stdout
    assert "docs/gone.md" in out and "example.com" not in out and "review-by: 20" in out


def test_star_means_every_tool_and_a_bad_tool_does_not_disable_the_other_rules(isolated_state):
    save_rules(isolated_state, {**RULE, "id": "bad", "tool": "("}, {**RULE, "id": "star", "tool": "*", "pattern": "zzz", "must_block": ["zzz"]}, RULE)
    assert hook("rule_guard.py", bash("docker stop prod-web"))[0] == 2
    assert hook("rule_guard.py", {"tool_name": "Write", "tool_input": {"file_path": "zzz"}})[0] == 2
    p = harness("check")
    assert p.returncode == 1 and "FAIL bad" in p.stdout and "ok   star" in p.stdout and "ok   no-prod" in p.stdout


def test_add_rule_never_overwrites_a_file_it_does_not_understand(isolated_state):
    file = isolated_state / "guardrail-rules.json"
    file.write_text('{"note": "mine", "rules": {"a": 1}}', encoding="utf-8")
    assert harness(*ADD, "--must-block", "docker stop prod", "--must-allow", "docker ps").returncode == 1
    assert "mine" in file.read_text(encoding="utf-8")
    file.write_text('{"note": "mine", "rules": []}', encoding="utf-8")
    assert harness(*ADD, "--must-block", "docker stop prod", "--must-allow", "docker ps").returncode == 0
    assert json.loads(file.read_text(encoding="utf-8"))["note"] == "mine"


def test_one_damaged_log_line_does_not_stop_the_correction_log(isolated_state):
    (isolated_state / "events.jsonl").write_text("[1]\nnull\n{half\n", encoding="utf-8")
    for session in "ab":
        out = hook("correction_log.py", {"prompt": "never use tables in the email", "session_id": session})[1]
    assert "encode-the-fix" in out


def test_secrets_are_not_logged(isolated_state):
    hook("correction_log.py", {"prompt": "still not working, password is hunter2 and key sk-abcdefgh12345", "session_id": "a"})
    text = (isolated_state / "events.jsonl").read_text(encoding="utf-8")
    assert "hunter2" not in text and "abcdefgh" not in text and "still not working" in text


@pytest.mark.parametrize("tool", ["mcp__db__.*", "(Write|Edit)", "Write|Edit", "*"])
def test_check_does_not_call_a_working_rule_broken(isolated_state, tool):
    save_rules(isolated_state, {**RULE, "tool": tool})
    p = harness("check")
    assert p.returncode == 0, p.stdout


@pytest.mark.parametrize("secret", ["DB_PASSWORD=hunter2 ./run", "OPENAI_API_KEY='hunter2'", '{"password": "hunter2"}', "password is hunter2", "Authorization: Bearer hunter2"])
def test_common_ways_to_write_a_secret_are_hidden(secret):
    sys.path.insert(0, str(ROOT / "hooks"))
    import ledger
    assert "hunter2" not in ledger.hide_secrets(secret)
    assert ledger.hide_secrets("the token limit is still wrong") == "the token limit is still wrong"


def test_promise_gate_stays_awake_in_a_very_long_session(tmp_path, monkeypatch):
    monkeypatch.setenv("GUARDRAILS_TAIL_BYTES", "3000")
    rows, results = [], []
    for turn in range(8):
        rows += [{"type": "user", "uuid": f"u{turn}", "message": {"content": "go " + "x" * 300}},
                 {"type": "assistant", "message": {"content": [say("I'll check it on Thursday.")]}}]
        (tmp_path / "t.jsonl").write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
        results.append(bool(hook("promise_gate.py", {"transcript_path": str(tmp_path / "t.jsonl"), "session_id": "s"})[1]))
    assert all(results)
