import io
import json
from types import SimpleNamespace

import pytest
from PIL import Image
from test_desktop import FakeDesktop

from geoagent.computer import play_computer_round
from geoagent.models import Point, Settings


class Desktop(FakeDesktop):
    def grab(self, rect, path):
        buffer = io.BytesIO()
        Image.new("RGB", (int(rect.width), int(rect.height)), "white").save(buffer, "PNG")
        path.write_bytes(buffer.getvalue())
        return buffer.getvalue()

    def click(self, point):
        super().click(point)
        self.position = point

    def drag_path(self, path):
        self.events.append(("drag_path", [p.model_dump() for p in path]))
        self.position = path[-1]


class Responses:
    def __init__(self, outputs, during_api=None):
        self.outputs = iter(outputs)
        self.requests = []
        self.during_api = during_api

    def create(self, **kwargs):
        self.requests.append(kwargs)
        if self.during_api:
            self.during_api()
        raw = {
            "id": f"resp_{len(self.requests)}",
            "status": "completed",
            "output": next(self.outputs),
        }
        return SimpleNamespace(
            id=raw["id"], model_dump=lambda **_: raw, output_text="Pin visibly confirmed; stopping."
        )


def call(*actions, **extra):
    return [{"type": "computer_call", "call_id": "c1", "actions": list(actions), **extra}]


def run(tmp_path, outputs, desktop=None, **kwargs):
    desktop = desktop or Desktop()
    api = Responses(outputs)
    report = play_computer_round(
        desktop, Settings(), tmp_path, client=SimpleNamespace(responses=api), **kwargs
    )
    return report, api, desktop


def test_same_agent_from_street_to_pin_with_batches_and_offsets(tmp_path):
    report, api, desktop = run(
        tmp_path,
        [
            call(
                {
                    "type": "drag",
                    "path": [{"x": 900, "y": 300}, {"x": 700, "y": 310}, {"x": 600, "y": 300}],
                },
                {"type": "move", "x": 1725, "y": 851},
            ),
            call(
                {"type": "scroll", "x": 1400, "y": 600, "scroll_y": -240, "scroll_x": 0},
                {"type": "click", "button": "left", "x": 1400, "y": 600},
            ),
            [{"type": "message", "role": "assistant", "content": []}],
        ],
    )
    assert report["status"] == "agent_stopped"
    assert len(report["steps"]) == 4
    assert ("click", 1400, 709) in desktop.events
    assert ("scroll", 2) in desktop.events
    assert desktop.events[0][1] == [
        {"x": 900, "y": 409},
        {"x": 700, "y": 419},
        {"x": 600, "y": 409},
    ]
    assert [r["previous_response_id"] for r in api.requests] == [None, "resp_1", "resp_2"]
    for request in api.requests[1:]:
        assert request["input"][0]["type"] == "computer_call_output"
        assert request["input"][0]["output"]["image_url"].startswith("data:image/png;base64,")
    assert "1917 by 1032" in api.requests[0]["instructions"]
    assert api.requests[0]["tools"] == [{"type": "computer"}]
    for step in report["steps"]:
        assert (tmp_path / step["image"]).exists() and step["action_s"] >= 0
    assert json.loads((tmp_path / "report.json").read_text())["status"] == "agent_stopped"


@pytest.mark.parametrize(
    "action",
    [
        {"type": "click", "x": 1448, "y": 989},
        {"type": "double_click", "x": 1200, "y": 989},
        {"type": "drag", "path": [{"x": 1000, "y": 500}, {"x": 1000, "y": 989}]},
        {"type": "keypress", "keys": ["SPACE"]},
        {"type": "type", "text": "anything"},
        {"type": "click", "x": 1917, "y": 500},
        {"type": "click", "x": -1, "y": 500},
        {"type": "click", "x": float("nan"), "y": 500},
        {"type": "click", "x": 500, "y": 500, "button": "right"},
        {"type": "scroll", "x": 500, "y": 500, "scroll_y": 2500},
    ],
)
def test_unsafe_actions_stop_before_input(tmp_path, action):
    report, _, desktop = run(tmp_path, [call(action)])
    assert report["status"] == "stopped"
    assert not desktop.events
    assert report["steps"][0]["status"] == "stopped"


def test_submit_authorizes_guess(tmp_path):
    report, _, desktop = run(
        tmp_path, [call({"type": "click", "x": 1448, "y": 989}), []], submit=True
    )
    assert report["status"] == "agent_stopped"
    assert ("click", 1448, 1098) in desktop.events


def test_hand_movement_during_api_aborts(tmp_path):
    desktop = Desktop()
    api = Responses(
        [call({"type": "click", "x": 500, "y": 500})],
        during_api=lambda: setattr(desktop, "position", Point(x=30, y=30)),
    )
    report = play_computer_round(
        desktop, Settings(), tmp_path, client=SimpleNamespace(responses=api)
    )
    assert report["status"] == "stopped" and "moved by hand" in report["stop_reason"]
    assert not desktop.events


def test_wrong_foreground_and_safety_review_stop(tmp_path):
    report, _, desktop = run(tmp_path, [], desktop=Desktop(title="Terminal"))
    assert report["status"] == "stopped" and not desktop.events
    report, _, desktop = run(
        tmp_path,
        [call({"type": "click", "x": 500, "y": 500}, pending_safety_checks=[{"id": "review"}])],
    )
    assert report["status"] == "stopped" and not desktop.events


def test_limits_keep_last_screenshot_and_trace(tmp_path):
    report, _, _ = run(tmp_path, [call({"type": "screenshot"})], max_turns=1)
    assert report["status"] == "limit_reached"
    assert (tmp_path / "step_0000.png").exists()


def test_model_config_and_cli_override(tmp_path, monkeypatch):
    from geoagent import cli

    desktop = Desktop()
    monkeypatch.delenv("GEOAGENT_COMPUTER_MODEL", raising=False)
    settings = Settings(computer={"model": "chosen-model"})
    api = Responses([[]])
    play_computer_round(desktop, settings, tmp_path, client=SimpleNamespace(responses=api))
    assert api.requests[0]["model"] == "chosen-model"
    args = cli.parser().parse_args(["computer-run", "--delay", "0", "--model", "override"])
    assert args.model == "override" and not args.submit


def test_five_rounds_skip_initial_result_and_stop_on_fifth(tmp_path, monkeypatch):
    from geoagent import computer

    desktop = Desktop()
    phases = iter(["result"] + ["street", "pinned", "unknown", "loading", "result"] * 5)

    def inspect(*args):
        return {
            "phase": next(phases),
            "button": "Next",
            "x": 1300,
            "y": 800,
            "summary": "Round result",
        }

    monkeypatch.setattr(computer, "inspect_game", inspect)
    api = Responses([call({"type": "click", "x": 1450, "y": 600}), []] * 5)
    report = computer.play_computer_series(
        desktop, Settings(), tmp_path, rounds=5, client=SimpleNamespace(responses=api)
    )
    assert report["status"] == "completed"
    assert len(report["rounds"]) == 5
    assert [e for e in desktop.events if e[0] == "click"] == [
        ("click", 1300, 909),
        ("click", 1450, 709),
    ] * 5
    assert len(list(tmp_path.glob("round_*/report.json"))) == 5


def test_fake_next_over_guess_stays_blocked():
    from geoagent.computer import ComputerMouse, ComputerStopped, advance

    desktop = Desktop()
    mouse = ComputerMouse(desktop, Settings().desktop_layout, False, [])
    buffer = io.BytesIO()
    Image.new("RGB", (1917, 1032), "green").save(buffer, "PNG")
    state = {"phase": "result", "button": "Next", "x": 1448, "y": 989}
    with pytest.raises(ComputerStopped, match="score panel"):
        advance(mouse, state, buffer.getvalue())
    assert not desktop.events


def test_world_final_result_to_new_game(tmp_path, monkeypatch):
    from geoagent import computer

    desktop = Desktop()
    phases = iter(
        [("result", "View Results"), ("summary", "New Game"), ("street", ""), ("result", "Next")]
    )

    def inspect(*args):
        phase, button = next(phases)
        return {
            "phase": phase,
            "button": button,
            "x": 1433 if phase == "result" else 980,
            "y": 959 if phase == "result" else 938,
            "summary": "World",
        }

    monkeypatch.setattr(computer, "inspect_game", inspect)
    api = Responses(
        [call({"type": "click", "x": 1450, "y": 600}, {"type": "click", "x": 1448, "y": 989}), []]
    )
    report = computer.play_computer_series(
        desktop, Settings(), tmp_path, rounds=1, submit=True, client=SimpleNamespace(responses=api)
    )
    assert report["status"] == "completed"
    assert [e for e in desktop.events if e[0] == "click"] == [
        ("click", 1433, 1068),
        ("click", 980, 1047),
        ("click", 1450, 709),
        ("click", 1448, 1098),
    ]
