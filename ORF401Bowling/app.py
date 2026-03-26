import json
import math
import os
import random
from html import escape
from typing import Any
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server


TOTAL_PINS = 10


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def json_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, indent=2).encode("utf-8")


def parse_mode(params: dict[str, list[str]]) -> str:
    mode = params.get("mode", [None])[0]
    if mode not in {"frame", "game", "viz"}:
        raise ValueError("mode must be one of frame, game, or viz")
    return mode


def parse_skill(params: dict[str, list[str]]) -> float:
    raw = params.get("skill", [None])[0]
    if raw is None:
        raise ValueError("skill is required")
    try:
        skill = float(raw)
    except ValueError as exc:
        raise ValueError("skill must be a float in [0, 1]") from exc
    if not 0.0 <= skill <= 1.0:
        raise ValueError("skill must be a float in [0, 1]")
    return skill


def parse_seed(params: dict[str, list[str]]) -> int:
    raw = params.get("seed", [None])[0]
    if raw is None:
        raise ValueError("seed is required")
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError("seed must be an integer") from exc


def parse_is_last_frame(params: dict[str, list[str]]) -> bool:
    raw = params.get("isLastFrame", [None])[0]
    if raw is None:
        raise ValueError("isLastFrame is required for frame mode")
    if raw not in {"0", "1"}:
        raise ValueError("isLastFrame must be 0 or 1")
    return raw == "1"


def parse_view(params: dict[str, list[str]]) -> str:
    view = params.get("view", ["game"])[0]
    if view not in {"frame", "game"}:
        raise ValueError("view must be frame or game")
    return view


def first_ball_accuracy(skill: float, rng: random.Random) -> float:
    lane_variation = rng.uniform(-0.05, 0.05)
    return clamp(0.32 + 0.60 * math.pow(skill, 0.9) + lane_variation, 0.05, 0.96)


def follow_up_accuracy(skill: float, pins_left: int, rng: random.Random) -> float:
    ease_bonus = (TOTAL_PINS - pins_left) * 0.018
    lane_variation = rng.uniform(-0.04, 0.04)
    return clamp(0.36 + 0.52 * skill + ease_bonus + lane_variation, 0.08, 0.985)


def knock_down_pins(standing_pins: int, accuracy: float, rng: random.Random) -> int:
    pins_hit = 0
    for _ in range(standing_pins):
        if rng.random() < accuracy:
            pins_hit += 1
    return pins_hit


def simulate_opening_roll(skill: float, rng: random.Random) -> int:
    accuracy = first_ball_accuracy(skill, rng)
    return knock_down_pins(TOTAL_PINS, accuracy, rng)


def simulate_follow_up_roll(skill: float, pins_left: int, rng: random.Random) -> int:
    accuracy = follow_up_accuracy(skill, pins_left, rng)
    return knock_down_pins(pins_left, accuracy, rng)


def simulate_frame(skill: float, rng: random.Random, is_last_frame: bool) -> dict[str, Any]:
    roll1 = simulate_opening_roll(skill, rng)
    if not is_last_frame:
        if roll1 == TOTAL_PINS:
            return {"is_last_frame": False, "rolls": [roll1], "roll1": roll1}
        pins_left = TOTAL_PINS - roll1
        roll2 = simulate_follow_up_roll(skill, pins_left, rng)
        return {
            "is_last_frame": False,
            "rolls": [roll1, roll2],
            "roll1": roll1,
            "roll2": roll2,
        }

    rolls = [roll1]
    payload: dict[str, Any] = {"is_last_frame": True, "rolls": rolls, "roll1": roll1}

    if roll1 == TOTAL_PINS:
        roll2 = simulate_opening_roll(skill, rng)
        rolls.append(roll2)
        payload["roll2"] = roll2

        if roll2 == TOTAL_PINS:
            roll3 = simulate_opening_roll(skill, rng)
        else:
            roll3 = simulate_follow_up_roll(skill, TOTAL_PINS - roll2, rng)
        rolls.append(roll3)
        payload["roll3"] = roll3
        return payload

    pins_left = TOTAL_PINS - roll1
    roll2 = simulate_follow_up_roll(skill, pins_left, rng)
    rolls.append(roll2)
    payload["roll2"] = roll2

    if roll1 + roll2 == TOTAL_PINS:
        roll3 = simulate_opening_roll(skill, rng)
        rolls.append(roll3)
        payload["roll3"] = roll3

    return payload


def frame_score(frames: list[dict[str, Any]], index: int) -> int:
    rolls: list[int] = []
    for frame in frames[index:]:
        rolls.extend(frame["rolls"])

    current = frames[index]["rolls"]
    if index == 9:
        return sum(current)
    if current[0] == TOTAL_PINS:
        return TOTAL_PINS + rolls[1] + rolls[2]
    if sum(current[:2]) == TOTAL_PINS:
        return TOTAL_PINS + rolls[2]
    return sum(current[:2])


def simulate_game(skill: float, seed: int) -> dict[str, Any]:
    rng = random.Random(seed)
    raw_frames = [simulate_frame(skill, rng, frame_number == 10) for frame_number in range(1, 11)]

    frames: list[dict[str, Any]] = []
    cumulative = 0
    for index, frame in enumerate(raw_frames):
        score = frame_score(raw_frames, index)
        cumulative += score
        frames.append(
            {
                "frame_number": index + 1,
                "rolls": frame["rolls"],
                "frame_score": score,
                "cumulative_score": cumulative,
            }
        )

    return {"skill": skill, "seed": seed, "total_score": cumulative, "frames": frames}


def simulate_single_frame(skill: float, seed: int, is_last_frame: bool) -> dict[str, Any]:
    rng = random.Random(seed)
    frame = simulate_frame(skill, rng, is_last_frame)
    payload = {
        "skill": skill,
        "seed": seed,
        "is_last_frame": is_last_frame,
        **frame,
    }
    return payload


def roll_symbol(roll: int, previous: int | None = None, tenth_fill: bool = False) -> str:
    if roll == TOTAL_PINS:
        return "X"
    if previous is not None and previous + roll == TOTAL_PINS and not tenth_fill:
        return "/"
    return "-" if roll == 0 else str(roll)


def render_scoreboard(game: dict[str, Any]) -> str:
    frame_cells: list[str] = []
    score_cells: list[str] = []

    for frame in game["frames"]:
        rolls = frame["rolls"]
        frame_number = frame["frame_number"]
        if frame_number < 10:
            if rolls[0] == TOTAL_PINS:
                marks = "X"
            else:
                second = roll_symbol(rolls[1], rolls[0])
                marks = f"{roll_symbol(rolls[0])} {second}"
        else:
            display: list[str] = []
            for idx, roll in enumerate(rolls):
                prev = None if idx == 0 else rolls[idx - 1]
                tenth_fill = idx == 2 and prev == TOTAL_PINS
                if idx == 1 and rolls[0] == TOTAL_PINS:
                    display.append(roll_symbol(roll))
                else:
                    display.append(roll_symbol(roll, prev, tenth_fill=tenth_fill))
            marks = " ".join(display)

        frame_cells.append(
            f"<div class='frame'><div class='number'>{frame_number}</div><div class='marks'>{marks}</div></div>"
        )
        score_cells.append(f"<div class='score'>{frame['cumulative_score']}</div>")

    return "".join(frame_cells) + "<div class='totals'>" + "".join(score_cells) + "</div>"


def render_viz(params: dict[str, list[str]]) -> str:
    skill = parse_skill(params)
    seed = parse_seed(params)
    view = parse_view(params)

    if view == "frame":
        is_last_frame = parse_is_last_frame(params)
        frame = simulate_single_frame(skill, seed, is_last_frame)
        title = "Single Frame Visualization"
        content = (
            f"<pre>{escape(json.dumps(frame, indent=2))}</pre>"
            f"<p>Rolls: {' | '.join(str(roll) for roll in frame['rolls'])}</p>"
        )
    else:
        game = simulate_game(skill, seed)
        title = "Full Game Visualization"
        content = (
            f"<div class='board'>{render_scoreboard(game)}</div>"
            f"<pre>{escape(json.dumps(game, indent=2))}</pre>"
        )

    return f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Bowling Simulation Engine</title>
    <style>
      :root {{
        color-scheme: light;
        --bg: #f4efe3;
        --ink: #1f2a37;
        --accent: #1d5c63;
        --card: #fffaf0;
        --line: #d3c4a6;
      }}
      body {{
        margin: 0;
        font-family: Georgia, serif;
        background: radial-gradient(circle at top, #fff8e7 0%, var(--bg) 55%, #e6dcc4 100%);
        color: var(--ink);
      }}
      main {{
        max-width: 980px;
        margin: 0 auto;
        padding: 32px 20px 48px;
      }}
      h1 {{
        margin-bottom: 8px;
      }}
      .meta {{
        color: #425466;
        margin-bottom: 24px;
      }}
      .board {{
        display: grid;
        grid-template-columns: repeat(10, minmax(0, 1fr));
        gap: 10px;
        margin: 24px 0;
      }}
      .frame, .score {{
        background: var(--card);
        border: 2px solid var(--line);
        border-radius: 12px;
        padding: 12px;
        box-shadow: 0 8px 24px rgba(31, 42, 55, 0.08);
      }}
      .number {{
        font-size: 0.8rem;
        text-transform: uppercase;
        letter-spacing: 0.08em;
        color: var(--accent);
      }}
      .marks {{
        margin-top: 6px;
        font-size: 1.3rem;
        font-weight: 700;
      }}
      .totals {{
        grid-column: 1 / -1;
        display: grid;
        grid-template-columns: repeat(10, minmax(0, 1fr));
        gap: 10px;
      }}
      pre {{
        overflow-x: auto;
        background: #13212b;
        color: #eef5ff;
        padding: 18px;
        border-radius: 14px;
      }}
      p {{
        font-size: 1.05rem;
      }}
    </style>
  </head>
  <body>
    <main>
      <h1>{title}</h1>
      <div class="meta">Deterministic output for skill={skill}, seed={seed}, view={view}</div>
      {content}
    </main>
  </body>
</html>"""


def error_response(start_response: Any, message: str, status: str = "400 Bad Request") -> list[bytes]:
    payload = {"error": message}
    body = json_bytes(payload)
    start_response(status, [("Content-Type", "application/json"), ("Content-Length", str(len(body)))])
    return [body]


def application(environ: dict[str, Any], start_response: Any) -> list[bytes]:
    try:
        params = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True)
        mode = parse_mode(params)

        if mode == "frame":
            skill = parse_skill(params)
            seed = parse_seed(params)
            is_last_frame = parse_is_last_frame(params)
            payload = simulate_single_frame(skill, seed, is_last_frame)
            body = json_bytes(payload)
            start_response(
                "200 OK",
                [("Content-Type", "application/json"), ("Content-Length", str(len(body)))],
            )
            return [body]

        if mode == "game":
            skill = parse_skill(params)
            seed = parse_seed(params)
            payload = simulate_game(skill, seed)
            body = json_bytes(payload)
            start_response(
                "200 OK",
                [("Content-Type", "application/json"), ("Content-Length", str(len(body)))],
            )
            return [body]

        body = render_viz(params).encode("utf-8")
        start_response("200 OK", [("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(body)))])
        return [body]
    except ValueError as exc:
        return error_response(start_response, str(exc))
    except Exception:
        return error_response(start_response, "internal server error", status="500 Internal Server Error")


if __name__ == "__main__":
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8000"))
    print(f"Serving bowling simulation engine on http://{host}:{port}")
    with make_server(host, port, application) as server:
        server.serve_forever()
