"""Measured classification eval of local models, for the PyCon talk chapter "Clasificar y evaluar".

Asks each model, strictly one at a time, to classify short change titles with a hand-labeled gold set, validating every
answer with `pudu_agent.json_task` (parse, exact keys, types, enum, bounds). The point it measures: a structurally valid
JSON answer is not the same as a correct one. Per model it records the valid-JSON rate, accuracy over the valid items and
over all items (invalid counts as wrong), per-class precision and recall, the confusion matrix, repeatability with the
same seed and with a different seed per repeat, latency percentiles, throughput and wall time. One deterministic,
scrubbed JSON document is written. The gold labels were written by a person, not by a model; this is a small set made for
the talk, not a public benchmark. Standard library only.

    PYTHONPATH=python python3 -m pudu_agent.classify_eval [--models a,b] [--repeats 3] [--seed 7] [--out PATH]
"""

import argparse
import json
import math
import time
from pathlib import Path

from pudu_agent.gemma4_smoke import (
    DEFAULT_MACHINE, DEFAULT_URL, EVIDENCE_DIR, _model_metadata, build_transport, scrub, utc_today, validate_model,
)
from pudu_agent.json_task import FORMAT_MODES, NUM_CTX, build_chat, run_json_task
from pudu_agent.model_client import OllamaError, validate_endpoint
from pudu_agent.model_memory_probe import UNLOAD_TIMEOUT, ProbeError, unload_all
from pudu_agent.talk_snapshot import find_forbidden
from pudu_agent.transformers_repo_profile import write_profile as write_canonical_json

EVAL_SCHEMA = "pudu.classify-eval/v1"
DATASET_SCHEMA = "pudu.classify-dataset/v1"
DEFAULT_DATASET = EVIDENCE_DIR / "classify-dataset.json"
DEFAULT_OUTPUT = EVIDENCE_DIR / "classify-eval.json"
DEFAULT_MODELS = ("gemma4:e4b", "gemma3:1b")
DEFAULT_REPEATS = 3
DEFAULT_SEED = 7
DEFAULT_TEMPERATURE = 0.7
MAX_REPEATS = 10
REQUEST_TIMEOUT = 600.0
RATE_DIGITS = 4
CONDITIONS = (
    {"id": "greedy", "temperature": 0, "seed": "fixed"},
    {"id": "same_seed", "temperature": "sampling", "seed": "fixed"},
    {"id": "different_seed", "temperature": "sampling", "seed": "per_repeat"},
)

# One generic prompt for every model. It lists the categories with their definitions and nothing else: no gold labels,
# no examples taken from the dataset, and no per-model wording.
PROMPT_VERSION = 1
PROMPT_REVISIONS = 0
SYSTEM_PROMPT = "Eres un clasificador de cambios de código. Respondes únicamente con un objeto JSON válido."
USER_TEMPLATE = (
    "Clasifica el título de un cambio del repositorio Transformers en exactamente una categoría.\n\n"
    "Categorías:\n{categories}\n\n"
    "Título: {text}\n\n"
    'Responde con un objeto JSON que tenga solo la clave "label" con el nombre de la categoría.'
)
TASK_SCHEMA = {"type": "object", "properties": {"label": {"type": "string", "enum": []}}, "required": ["label"]}


class EvalError(RuntimeError):
    """The eval cannot continue safely (for example a model could not be unloaded)."""


# ---------------------------------------------------------------- dataset and prompt

def load_dataset(path):
    """Read and validate the labeled dataset; raise ValueError when it is not usable."""
    try:
        dataset = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"dataset is not readable JSON: {exc}") from exc
    if not isinstance(dataset, dict) or dataset.get("schema") != DATASET_SCHEMA:
        raise ValueError(f"dataset schema must be {DATASET_SCHEMA}")
    labels = dataset.get("labels")
    if not isinstance(labels, list) or not labels or len(set(labels)) != len(labels) or not all(isinstance(x, str) for x in labels):
        raise ValueError("dataset labels must be a non-empty list of unique strings")
    definitions = dataset.get("label_definitions")
    if not isinstance(definitions, dict) or set(definitions) != set(labels):
        raise ValueError("dataset needs one definition for every label")
    items = dataset.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError("dataset needs at least one item")
    seen = set()
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not isinstance(item.get("text"), str):
            raise ValueError("every item needs a string id and text")
        if item["id"] in seen:
            raise ValueError(f"duplicate item id {item['id']!r}")
        seen.add(item["id"])
        if item.get("gold") not in labels:
            raise ValueError(f"item {item['id']!r} has a gold label outside the enum")
        if item.get("ambiguous") and not str(item.get("rationale", "")).strip():
            raise ValueError(f"ambiguous item {item['id']!r} needs a rationale")
    return dataset


def task_schema(dataset):
    """The JSON schema the model must answer with: one `label` string restricted to the dataset labels."""
    schema = json.loads(json.dumps(TASK_SCHEMA))
    schema["properties"]["label"]["enum"] = list(dataset["labels"])
    return schema


def build_messages(dataset, item):
    categories = "\n".join(f"- {label}: {dataset['label_definitions'][label]}" for label in dataset["labels"])
    return [{"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": USER_TEMPLATE.format(categories=categories, text=item["text"])}]


# ---------------------------------------------------------------- metrics (pure)

def _rate(numerator, denominator):
    return round(numerator / denominator, RATE_DIGITS) if denominator else None


def percentile(values, p):
    """Nearest-rank percentile of a list of numbers, or None when it is empty."""
    ordered = sorted(values)
    if not ordered:
        return None
    rank = max(1, math.ceil(p * len(ordered) / 100 - 1e-9))
    return ordered[min(rank, len(ordered)) - 1]


def latency_stats(values):
    return {"p50": percentile(values, 50), "p95": percentile(values, 95),
            "mean": round(sum(values) / len(values), 3) if values else None, "count": len(values)}


def throughput(pairs):
    """Aggregate generation rate from (eval_count, eval_duration in ns) pairs; unusable pairs are ignored."""
    usable = [(count, duration) for count, duration in pairs
              if isinstance(count, (int, float)) and isinstance(duration, (int, float)) and duration > 0]
    tokens, nanoseconds = sum(count for count, _ in usable), sum(duration for _, duration in usable)
    return {"tokens_per_second": round(tokens / (nanoseconds / 1e9), 1) if nanoseconds else None, "eval_tokens": tokens}


def _label_or_none(label, labels):
    return label if label in labels else None


def _identical(runs):
    return bool(runs) and runs[0] is not None and all(run == runs[0] for run in runs)


def summarize_predictions(labels, predictions, ambiguous_ids):
    """Metrics from per-item predictions.

    Each prediction is {id, gold, greedy, same_seed, different_seed} with one label per repeat (None for an invalid
    answer). The headline metrics (validity, accuracy, confusion, precision, recall) use the first greedy run, so every
    item counts once. Repeatability counts the items whose repeats all gave the same valid label.
    """
    labels = list(labels)
    first = [(p["gold"], _label_or_none(p["greedy"][0], labels) if p["greedy"] else None, p["id"]) for p in predictions]
    total = len(first)
    valid_count = sum(1 for _, predicted, _ in first if predicted is not None)
    correct = sum(1 for gold, predicted, _ in first if predicted == gold)
    plain = [(gold, predicted) for gold, predicted, item_id in first if item_id not in ambiguous_ids]
    matrix = [[0] * len(labels) for _ in labels]
    invalid = [0] * len(labels)
    for gold, predicted, _ in first:
        row = labels.index(gold)
        if predicted is None:
            invalid[row] += 1
        else:
            matrix[row][labels.index(predicted)] += 1
    per_class = []
    for index, label in enumerate(labels):
        support = sum(matrix[index]) + invalid[index]
        predicted = sum(matrix[row][index] for row in range(len(labels)))
        per_class.append({"label": label, "support": support, "predicted": predicted,
                          "precision": _rate(matrix[index][index], predicted), "recall": _rate(matrix[index][index], support)})
    repeatability, by_condition = {}, {}
    for condition in (c["id"] for c in CONDITIONS):
        runs = [p[condition] for p in predictions]
        identical = sum(1 for run in runs if _identical(run))
        repeatability[condition] = {"identical": identical, "total": len(runs), "share": _rate(identical, len(runs))}
        calls = [(p["gold"], run) for p in predictions for run in p[condition]]
        by_condition[condition] = _rate(sum(1 for gold, run in calls if run == gold), len(calls))
    return {
        "valid": {"count": valid_count, "total": total, "rate": _rate(valid_count, total)},
        "accuracy": {"valid": _rate(correct, valid_count), "all": _rate(correct, total),
                     "unambiguous": _rate(sum(1 for gold, predicted in plain if predicted == gold), len(plain))},
        "correct": correct,
        "per_class": per_class,
        "confusion": {"labels": labels, "matrix": matrix, "invalid": invalid},
        "repeatability": repeatability,
        "accuracy_by_condition": by_condition,
    }


# ---------------------------------------------------------------- collection

def parse_models(text):
    """Parse a comma-separated list of distinct plain local model tags."""
    tags = [part.strip() for part in str(text).split(",") if part.strip()]
    if not tags:
        raise ValueError("models must list at least one model tag")
    if len(set(tags)) != len(tags):
        raise ValueError("models must not repeat a tag")
    for tag in tags:
        validate_model(tag)
    return tags


def _confirmed_unload(admin, sleep, timeout):
    """Unload everything and wait until /api/ps is empty; a model that stays loaded aborts the run."""
    try:
        unload_all(admin, sleep, timeout)
    except ProbeError as exc:
        raise EvalError(str(exc)) from exc


def _model_document(tag, dataset, schema, chat_for, admin, *, repeats, seed, temperature, format_mode, clock):
    items = dataset["items"]
    try:
        metadata = _model_metadata(tag, admin("/api/show", {"model": tag}))
    except OllamaError:
        metadata = {"parameter_size": None, "quantization": None}
    started = clock()
    warmup = run_json_task(chat_for(seed, 0), tag, build_messages(dataset, items[0]), schema, format_mode=format_mode, clock=clock)
    labels_by_condition = {c["id"]: [[] for _ in items] for c in CONDITIONS}
    raw_first = [""] * len(items)
    latencies, rates = [], []
    for condition in CONDITIONS:
        for repeat in range(repeats):
            run_seed = seed + repeat if condition["seed"] == "per_repeat" else seed
            run_temperature = 0 if condition["id"] == "greedy" else temperature
            chat = chat_for(run_seed, run_temperature)
            for index, item in enumerate(items):
                result = run_json_task(chat, tag, build_messages(dataset, item), schema, format_mode=format_mode, clock=clock)
                label = result["value"]["label"] if result["valid"] else None
                labels_by_condition[condition["id"]][index].append(label)
                if condition["id"] == "greedy" and repeat == 0:
                    raw_first[index] = result["raw_bounded"]
                latencies.append(result["timing"]["wall_seconds"])
                rates.append((result["tokens"]["eval_count"], result["tokens"]["eval_duration"]))
    predictions = [{"id": item["id"], "gold": item["gold"], "ambiguous": bool(item.get("ambiguous")),
                    **{c["id"]: labels_by_condition[c["id"]][i] for c in CONDITIONS}, "raw": raw_first[i]}
                   for i, item in enumerate(items)]
    ambiguous = {item["id"] for item in items if item.get("ambiguous")}
    return {
        "tag": tag, "parameter_size": metadata["parameter_size"], "quantization": metadata["quantization"],
        "warmup_seconds": warmup["timing"]["wall_seconds"], "wall_seconds_total": round(clock() - started, 3),
        "calls": len(latencies),
        **{key: value for key, value in summarize_predictions(dataset["labels"], predictions, ambiguous).items() if key != "correct"},
        "latency": latency_stats(latencies), "throughput": throughput(rates), "predictions": predictions,
    }


def collect_eval(dataset, models, chat_factory, admin, *, repeats=DEFAULT_REPEATS, seed=DEFAULT_SEED,
                 temperature=DEFAULT_TEMPERATURE, format_mode="schema", machine=DEFAULT_MACHINE, today=utc_today,
                 clock=time.monotonic, sleep=time.sleep, user_name=None, unload_timeout=UNLOAD_TIMEOUT):
    """Evaluate every model on the dataset, one at a time, and return the scrubbed evidence document.

    `chat_factory(seed, temperature)` returns a chat transport with those sampling settings; `admin(path, payload)`
    talks to Ollama for version, model metadata, `/api/ps` and unloading.
    """
    models = list(models)
    if not models or len(set(models)) != len(models):
        raise ValueError("models must be a non-empty list without repeats")
    for tag in models:
        validate_model(tag)
    if not isinstance(repeats, int) or isinstance(repeats, bool) or not 1 <= repeats <= MAX_REPEATS:
        raise ValueError(f"repeats must be an integer between 1 and {MAX_REPEATS}")
    if format_mode not in FORMAT_MODES:
        raise ValueError(f"format must be one of {', '.join(FORMAT_MODES)}")
    schema = task_schema(dataset)
    chats = {}

    def chat_for(run_seed, run_temperature):
        if (run_seed, run_temperature) not in chats:
            chats[(run_seed, run_temperature)] = chat_factory(run_seed, run_temperature)
        return chats[(run_seed, run_temperature)]

    version = admin("/api/version").get("version")
    documents = []
    try:
        for tag in models:
            _confirmed_unload(admin, sleep, unload_timeout)  # never two models in memory
            documents.append(_model_document(tag, dataset, schema, chat_for, admin, repeats=repeats, seed=seed,
                                             temperature=temperature, format_mode=format_mode, clock=clock))
        _confirmed_unload(admin, sleep, unload_timeout)
    finally:
        try:
            unload_all(admin, sleep, unload_timeout)
        except (OllamaError, ProbeError):
            pass
    items = dataset["items"]
    document = {
        "schema": EVAL_SCHEMA,
        "label": f"medido en este equipo; conjunto pequeño etiquetado a mano; {len(items)} ítems × {repeats} repeticiones",
        "captured": today(), "machine": machine, "ollama_version": version,
        "dataset": {"file": "classify-dataset.json", "schema": dataset["schema"], "items": len(items),
                    "ambiguous": sum(1 for item in items if item.get("ambiguous")), "labels": list(dataset["labels"])},
        "settings": {
            "num_ctx": NUM_CTX, "seed": seed, "repeats": repeats, "temperature_sampling": temperature,
            "format": format_mode, "think": False, "conditions": [dict(c) for c in CONDITIONS],
            "metrics_basis": "first greedy run (temperature 0) for validity, accuracy, confusion, precision and recall; "
                             "repeatability and accuracy_by_condition use every run; latency and throughput use every measured call",
            "warmup": "one unmeasured greedy call before the measured runs absorbs the model load",
        },
        "prompt": {"version": PROMPT_VERSION, "revisions": PROMPT_REVISIONS, "system": SYSTEM_PROMPT,
                   "user_template": USER_TEMPLATE, "same_for_every_model": True},
        "models": documents,
        "notes": [
            "Las etiquetas de referencia las escribió una persona; ningún modelo las generó.",
            "Un solo prompt genérico para todos los modelos; no se ajustó por modelo.",
            "Las respuestas con formato forzado por esquema siempre son JSON válido: la validez no dice nada de la corrección.",
        ],
    }
    return scrub(document, (user_name if user_name is not None else Path.home().name,))


def serialize(document):
    """Canonical JSON text (sorted keys, two-space indent, trailing newline); refuses leaked local fragments."""
    text = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    fragment = find_forbidden(text)
    if fragment is not None:
        raise ValueError(f"classify eval evidence contains forbidden fragment {fragment!r}")
    return text


def write_eval(document, path):
    serialize(document)
    return write_canonical_json(document, path)


def build_parser():
    parser = argparse.ArgumentParser(description="Measure a classification task with an eval on local Ollama models.")
    parser.add_argument("--ollama-url", default=DEFAULT_URL, help="Loopback Ollama URL (default: %(default)s)")
    parser.add_argument("--models", default=",".join(DEFAULT_MODELS), help="Comma-separated local model tags (default: %(default)s)")
    parser.add_argument("--repeats", type=int, default=DEFAULT_REPEATS, help="Repeats per item and condition (default: %(default)s)")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="Base sampling seed (default: %(default)s)")
    parser.add_argument("--temperature", type=float, default=DEFAULT_TEMPERATURE,
                        help="Sampling temperature of the repeatability conditions (default: %(default)s)")
    parser.add_argument("--format", dest="format_mode", choices=FORMAT_MODES, default="schema",
                        help="Structured-output mode (default: %(default)s)")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET, help="Labeled dataset (default: %(default)s)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT, help="Output JSON path (default: %(default)s)")
    parser.add_argument("--machine", default=DEFAULT_MACHINE, help="Machine label (default: %(default)s)")
    return parser


def _default_chat_factory(url):
    return lambda run_seed, run_temperature: build_chat(url, seed=run_seed, temperature=run_temperature)


def _default_admin_factory(url):
    return build_transport(url, REQUEST_TIMEOUT)


def main(argv=None, *, chat_factory=_default_chat_factory, admin_factory=_default_admin_factory, sleep=time.sleep,
         clock=time.monotonic):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        url = validate_endpoint(args.ollama_url)
        models = parse_models(args.models)
        dataset = load_dataset(args.dataset)
        document = collect_eval(dataset, models, chat_factory(url), admin_factory(url), repeats=args.repeats,
                                seed=args.seed, temperature=args.temperature, format_mode=args.format_mode,
                                machine=args.machine, clock=clock, sleep=sleep)
        print(f"Wrote {write_eval(document, args.out)}")
        for model in document["models"]:
            print(f"{model['tag']}: valid {model['valid']['rate']} accuracy {model['accuracy']['all']} "
                  f"same-seed {model['repeatability']['same_seed']['share']} "
                  f"different-seed {model['repeatability']['different_seed']['share']} "
                  f"p50 {model['latency']['p50']}s tok/s {model['throughput']['tokens_per_second']}")
    except (OSError, ValueError, OllamaError, EvalError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
