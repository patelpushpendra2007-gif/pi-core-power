"""Agent logic with a scripted model and a fake sandbox: no Docker, no network."""
from __future__ import annotations

import json

import pytest

from app.agent.flags import FlagEvidence, compile_format, is_placeholder
from app.agent.loop import Agent, AgentState, compact
from app.agent.strategy import StrategyTracker
from app.agent.tools import TOOLS, Toolbox, clip
from app.llm.client import Completion, ToolCall, strip_tool_text, tool_calls_from_text
from app.llm.config import Profile
from app.sandbox.base import ExecResult

NAMES = {t["function"]["name"] for t in TOOLS}


# --- flags -------------------------------------------------------------------
def test_formats():
    ev = FlagEvidence(["flag{...}", "picoCTF{...}", r"re:key-\d{4}"])
    assert ev.find("x flag{a_b-c!} picoCTF{Zz9} key-1234 myflag{no} flag{}") == ["flag{a_b-c!}", "picoCTF{Zz9}", "key-1234"]
    for bad in ("flag", "...", "re:.*", "re:("):
        with pytest.raises(Exception):  # noqa: B017
            compile_format(bad)


@pytest.mark.parametrize("flag,expected", [
    ("flag{...}", True), ("flag{your_flag_here}", True), ("flag{fake_flag}", True), ("flag{xxxx}", True),
    ("flag{text_hidden_in_lsb}", False), ("flag{this_is_the_way}", False), ("flag{r3al}", False)])
def test_placeholder(flag, expected):
    assert is_placeholder(flag) is expected


def test_catastrophic_user_pattern_is_cut_off():
    assert FlagEvidence([r"re:(a+)+b$x"]).find("a" * 5000) == []


def test_hallucinated_flag_is_rejected():
    ev = FlagEvidence()
    assert "never appeared" in ev.check("flag{made_up}")
    ev.observe("the answer is flag{real_one}", "step 1")
    assert ev.check("flag{real_one}") is None


@pytest.mark.parametrize("command", [
    "echo flag{gu3ss}", "echo fl''ag{gu3ss}", "python3 -c \"print('fl'+'ag{gu3ss}')\"", "printf 'flag{%s}' gu3ss"])
def test_model_cannot_prove_its_own_text(command):
    ev = FlagEvidence()
    ev.note_authored(command)
    assert ev.observe("flag{gu3ss}", "echo") == []
    assert "you typed this" in ev.check("flag{gu3ss}")


def test_flag_seen_first_stays_valid_when_repeated():
    ev = FlagEvidence()
    ev.observe("flag{real}", "strings")
    ev.note_authored("grep 'flag{real}' x")
    assert ev.check("flag{real}") is None


# --- strategy ----------------------------------------------------------------
def test_three_failures_block_the_approach():
    st = StrategyTracker()
    assert st.record("Caesar shift", "a 1", False, "err1") is None
    assert st.record("caesar-shift", "b 1", False, "err2") is None
    assert "SWITCH REQUIRED" in st.record("Caesar  Shift", "c 1", False, "err3")
    assert st.blocked("caesar shift", "anything") and st.blocked("xor", "new") is None


def test_same_command_with_new_number_counts_as_a_retry():
    st = StrategyTracker()
    for i in range(3):
        st.record(f"idea {i}", f"./try --key {i}", False, f"bad {i}")
    assert st.blocked("fresh name", "./try --key 99")


def test_success_resets_and_repeated_output_is_a_failure():
    st = StrategyTracker()
    st.record("x", "a", False, "1")
    st.record("x", "b", True, "new info")
    assert not st.failures["a:x"]
    st.record("x", "c", True, "new info")
    assert st.failures["a:x"] == 1


# --- parsing tool calls written as text ----------------------------------------
@pytest.mark.parametrize("text", [
    'Hi <tool_call>\n{"name": "run_command", "arguments": {"command": "ls"}}\n</tool_call>',
    'Hi ```json\n{"name": "run_command", "arguments": {"command": "ls"}}\n```',
    'Hi {"name": "run_command", "parameters": {"command": "ls"}}',
    'Hi {"name": "run_command", "arguments": "{\\"command\\": \\"ls\\"}"}'])
def test_textual_tool_calls(text):
    calls = tool_calls_from_text(text, NAMES)
    assert [(c.name, c.arguments) for c in calls] == [("run_command", {"command": "ls"})]


def test_other_json_is_not_a_tool_call():
    assert tool_calls_from_text('{"name": "alice", "arguments": {}} and {"a": 1}', NAMES) == []
    assert strip_tool_text('Look.\n```json\n{"name": "x"}\n```') == "Look."


# --- the loop ----------------------------------------------------------------
class ScriptedLLM:
    profile = Profile(label="t", base_url="http://x", model="m")

    def __init__(self, *turns):
        self.turns, self.seen = list(turns), []

    async def stream(self, messages, tools=None):
        self.seen.append(json.loads(json.dumps(messages)))
        turn = self.turns.pop(0) if self.turns else "I am stuck."
        yield Completion(turn) if isinstance(turn, str) else Completion("thinking", [turn])


class FakeBox:
    def __init__(self, outputs):
        self.outputs, self.ran = outputs, []

    async def exec(self, command, timeout, on_output=None):
        self.ran.append(command)
        out = self.outputs.get(command, b"")
        if on_output:
            await on_output(out)
        return ExecResult(out, 0 if out else 1)

    async def write_file(self, path, data):
        return ExecResult(b"", 0)


class NullSink:
    def __init__(self):
        self.candidates = []

    async def candidate(self, flag, source):
        self.candidates.append(flag)

    async def step_started(self, index, call):
        return str(index)

    def __getattr__(self, _name):
        async def nothing(*_args):
            return None
        return nothing


def run(command, approach="a"):
    return ToolCall("run_command", {"command": command, "approach": approach})


def submit(flag):
    return ToolCall("submit_flag", {"flag": flag, "vulnerability": "v"})


async def play(llm, outputs, max_steps=10):
    box, sink = FakeBox(outputs), NullSink()
    state = AgentState(messages=[{"role": "system", "content": "s"}, {"role": "user", "content": "go"}])
    outcome = await Agent(llm, Toolbox(box, None, "misc"), sink, max_steps).run(state)
    return outcome, box, sink, state


async def test_solves_and_reports_candidate():
    llm = ScriptedLLM(run("strings a"), submit("flag{y3s}"))
    outcome, _, sink, state = await play(llm, {"strings a": b"junk flag{y3s} junk"})
    assert (outcome.status, outcome.flag, outcome.steps, outcome.vulnerability) == ("solved", "flag{y3s}", 2, "v")
    assert sink.candidates == ["flag{y3s}"]
    assert "possible flag: flag{y3s}" in llm.seen[1][-1]["content"]


async def test_invented_flag_does_not_end_the_run():
    llm = ScriptedLLM(submit("flag{inv3nted}"), run("echo flag{inv3nted}"), submit("flag{inv3nted}"), "Not solved.")
    outcome, *_ = await play(llm, {"echo flag{inv3nted}": b"flag{inv3nted}\n"})
    assert outcome.status == "answered" and outcome.flag is None


async def test_strategy_switch_is_enforced():
    llm = ScriptedLLM(*(run(f"try{c}", "brute force") for c in "abcd"), run("other", "read source"))
    _, box, _, state = await play(llm, {"other": b"ok"})
    assert box.ran == ["trya", "tryb", "tryc", "other"]  # the 4th try never ran
    assert any("STRATEGY SWITCH REQUIRED" in m["content"] for m in state.messages if m["role"] == "tool")


async def test_step_limit_and_resume_round_trip():
    outputs = {f"c{c}": c.encode() for c in "abcdef"}
    outcome, _, _, state = await play(ScriptedLLM(*(run(f"c{c}", c) for c in "abcdef")), outputs, max_steps=3)
    assert outcome.status == "max_steps" and state.steps == 3
    copy = AgentState.load(json.loads(json.dumps(state.dump())))
    assert copy.dump() == state.dump()


async def test_bad_arguments_go_back_to_the_model():
    llm = ScriptedLLM(ToolCall("run_command", {}), ToolCall("nope", {}), "done", "done")
    _, _, _, state = await play(llm, {})
    results = [m["content"] for m in state.messages if m["role"] == "tool"]
    assert "`command` is required" in results[0] and "Unknown tool" in results[1]


def test_compact_keeps_task_and_pairs():
    messages = [{"role": "system", "content": "S"}, {"role": "user", "content": "T"}]
    for i in range(40):
        messages += [{"role": "assistant", "content": "", "tool_calls": [{"id": str(i)}]},
                     {"role": "tool", "tool_call_id": str(i), "content": "x" * 3000}]
    out = compact(messages, 6000)
    assert out[:2] == messages[:2] and out[-1] == messages[-1] and len(out) < len(messages)
    ids = {c["id"] for m in out for c in m.get("tool_calls", [])}
    assert all(m["tool_call_id"] in ids for m in out if m["role"] == "tool")


def test_clip():
    assert clip("abc") == "abc"
    assert "characters cut" in clip("a" * 10000) and len(clip("a" * 10000)) < 7700
