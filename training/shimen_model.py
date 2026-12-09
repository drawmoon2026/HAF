"""Train and run the offline Shimen task model."""

import argparse
from collections import Counter
import json
from math import log
from pathlib import Path


# The pilot exporter stores observation names. Convert them to observable facts
# at the dataset boundary. The model accepts only the resulting structured state.
PILOT_FACTS = {
    "小地图画面已确认": {"map_open": True, "landing_click_sent": False},
    "已点地图，等待坐标变化": {"map_open": True, "landing_click_sent": True},
    "送信到达已确认": {"recipient_verified": True},
    "任务已完成，回师领奖": {"objective_done": True},
    "本环已交付，原地领取下一环": {"turn_in_confirmed": True},
    "连续10秒无进展，复查现场": {"stalled": True},
}
TARGETS = {
    "点击地图落点": ("execute", "navigate", "in_progress", "click_landing"),
    "观察坐标和到达范围": ("execute", "verify", "in_progress", "verify_arrival"),
    "向已核实的收件人交付书信": ("execute", "interact", "in_progress", "give_letter"),
    "向师父交付当前任务": ("turn_in", "turn_in", "objective_done", "turn_in"),
    "领取下一环": ("accept", "accept", "ring_confirmed", "accept_next"),
    "暂停并等待人工协助": ("unknown", "request_assistance", "unknown", "wait_for_help"),
}
FIELDS = ("phase", "action", "completion", "action_detail")


def encode_pilot_observation(state):
    facts = dict(PILOT_FACTS[state["observation"]])
    context = state["context"]
    if facts.get("stalled"):
        facts["paused"] = context.get("control_state") == "PAUSED"
    return facts


def features(observation):
    names = {name for facts in PILOT_FACTS.values() for name in facts} | {"paused"}
    return {f"{name}={value}" for name, value in observation.items()
            if name in names and type(value) is bool}


def fit(samples):
    counts = Counter()
    conditional = {}
    for observation, label in samples:
        counts[label] += 1
        conditional.setdefault(label, Counter()).update(features(observation))
    return {"schema_version": 1, "task": "shimen", "counts": counts,
            "feature_counts": conditional}


def predict(model, observation):
    observed = features(observation)
    # Unsupported and ambiguous states defer to the task executor.
    eligible = [
        label for label, counts in model["feature_counts"].items()
        if observed and observed == set(counts)
    ]
    if len(eligible) != 1:
        return dict(zip(FIELDS, ("unknown", "abstain", "unknown", "abstain")))
    scores = {}
    for label, counts in model["feature_counts"].items():
        n = model["counts"][label]
        scores[label] = log(n) + sum(log((counts.get(f, 0) + 1) / (n + 2)) for f in observed)
    if max(scores, key=scores.get) != eligible[0]:
        return dict(zip(FIELDS, ("unknown", "abstain", "unknown", "abstain")))
    return dict(zip(FIELDS, TARGETS[eligible[0]]))


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def train(source, output):
    rows = [json.loads(line) for line in source.read_text(encoding="utf-8").splitlines()]
    train_rows = [row for row in rows if row["split"] == "draft_train"]
    test_rows = [row for row in rows if row["split"] == "eval"]
    if {row["batch"] for row in train_rows} & {row["batch"] for row in test_rows}:
        raise ValueError("batch overlap between training and evaluation")
    model = fit((encode_pilot_observation(row["state"]), row["label"]) for row in train_rows)
    output.mkdir(parents=True, exist_ok=True)
    model_path = output / "model.json"
    write_json(model_path, model)
    model = json.loads(model_path.read_text(encoding="utf-8"))
    results = []
    for row in test_rows:
        expected = dict(zip(FIELDS, TARGETS[row["label"]]))
        predicted = predict(model, encode_pilot_observation(row["state"]))
        results.append({"source": row["source"], "observation_seq": row["observation_seq"],
                        "expected": expected, "predicted": predicted})
    unknown = predict(model, {})
    assert unknown["action"] == "abstain"
    summary = {
        "training_rows": len(train_rows),
        "evaluation_rows": len(results),
        "correct_by_field": {
            field: sum(row["expected"][field] == row["predicted"][field] for row in results)
            for field in FIELDS
        },
        "abstentions": sum(row["predicted"]["action"] == "abstain" for row in results),
        "ring_completion_false_positives": sum(
            row["predicted"]["completion"] == "ring_confirmed"
            and row["expected"]["completion"] != "ring_confirmed" for row in results
        ),
    }
    write_json(output / "evaluation.json", {"summary": summary, "results": results})
    print(json.dumps(summary))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    train_command = commands.add_parser("train")
    train_command.add_argument("source", type=Path)
    train_command.add_argument("output", type=Path)
    predict_command = commands.add_parser("predict")
    predict_command.add_argument("model", type=Path)
    predict_command.add_argument("observation")
    args = parser.parse_args()
    if args.command == "train":
        train(args.source, args.output)
    else:
        model = json.loads(args.model.read_text(encoding="utf-8"))
        print(json.dumps(predict(model, json.loads(args.observation))))


if __name__ == "__main__":
    main()
