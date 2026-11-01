"""Record one real local review run over a fixed commit range of this repository, as evidence for the PyCon talk.

Runs `pudu_agent.review_watch` once (deterministic rules, then `gemma4:e4b`, then the cross-check against the diff) over a
fixed list of commits that added Python modules, in a throwaway state directory, and writes one deterministic, scrubbed
JSON document (`pudu.review-watch-run/v1`): per commit the deterministic findings, the model findings with their
cross-check labels, risk, timings and tokens/s; the totals; and an arithmetic projection. The prompt is the generic
`review_watch` prompt, written once and never tuned to these commits or to the answers. Failures and hallucinated
locations are kept as they happened. The model is unloaded afterwards and `/api/ps` must be empty.

    PYTHONPATH=python python3 -m pudu_agent.review_record [--ollama-url URL] [--model TAG] [--seed N] [--out PATH]
"""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import time

from pudu_agent import review_watch
from pudu_agent.gemma4_smoke import (
    DEFAULT_MACHINE, DEFAULT_MODEL, DEFAULT_URL, EVIDENCE_DIR, PROJECT_ROOT, _model_metadata, build_transport, scrub, validate_model,
)
from pudu_agent.json_task import NUM_CTX, build_chat
from pudu_agent.model_client import OllamaError, validate_endpoint
from pudu_agent.model_memory_probe import UNLOAD_TIMEOUT, ProbeError, unload_all
from pudu_agent.talk_snapshot import find_forbidden
from pudu_agent.transformers_repo_profile import write_profile as write_canonical_json

RECORD_SCHEMA = "pudu.review-watch-run/v1"
DEFAULT_OUTPUT = EVIDENCE_DIR / "review-watch-run.json"
DEFAULT_SEED = review_watch.DEFAULT_SEED
REQUEST_TIMEOUT = 600.0
LABEL = "medido en este equipo; una corrida sobre commits de este mismo repositorio"
PROJECTION_LABEL = "proyección aritmética, no medida 24 h"

# Commits of this repository that added Python modules, oldest first: model memory probe, tool-call loop, simulated
# house (module, recorder, policy scenario) and the JSON task helper with the classification eval.
FIXED_RANGE = (
    "d8ec1f8f3eed7bdb1e86ee464d4a32349be80bc0",  # feat(pycon): add measured model memory table
    "bc250c4189d66a51aa452ff4bebb732d26320332",  # feat(agent): add validated tool-call loop engine
    "ac2e8a514a4aff1940599723aad9727d94e6e718",  # feat(pycon): add simulated house with validated local-model control
    "ae979bc259efad36f4e998f1915699a0103aec0b",  # feat(pycon): record live house runs as fallback evidence
    "0d5550dfdb4fef5f9f5be92bf30ec1f0bb166efc",  # feat(pycon): add policy scenario and refresh house recording
    "b5d00c724faac6d660cfdc1ab7103e7cf9206199",  # feat(agent): add enum-validated json task helper and classify eval
    "3546596cbd2f53a345bce1d0feb8ddbdd2e9b46e",  # feat(pycon): add classification and eval chapter
)
NOTES = (
    "La primera revisión incluye la carga del modelo en memoria.",
    "El prompt se escribió una vez y no se ajustó después de ver las respuestas (revisiones: 0).",
    "Validez estructural no es veracidad: cada hallazgo del modelo se contrastó con el diff por código, no por otro modelo.",
    "Cuando el diff no cabe en el prompt, el modelo solo ve la primera parte; el campo diff.prompt lo registra.",
    "Una sola corrida sobre commits de este mismo repositorio: no es un benchmark ni una medición de 24 horas.",
)


class RecordError(RuntimeError):
    """The recorded run cannot continue or cannot be trusted."""


def _utc_today():
    return datetime.now(timezone.utc).date().isoformat()


def _validate_range(repo, shas):
    if not isinstance(shas, (list, tuple)) or not shas or len(set(shas)) != len(shas):
        raise ValueError("commits must be a non-empty list without repeats")
    for sha in shas:
        review_watch._check_sha(sha)
        if review_watch._resolve(repo, f"{sha}^{{commit}}") != sha:
            raise RecordError(f"commit {sha[:7]} is not in the repository")


def _commit_entry(record):
    entry = {key: value for key, value in record.items() if key not in ("schema", "reviewed_at")}
    entry["short"] = record["sha"][:7]
    return entry


def _mean(values):
    return round(sum(values) / len(values), 3) if values else None


def _projection(records):
    modeled = [record for record in records if record.get("model", {}).get("status") in ("ok", "invalid")]
    walls = [record["timing"]["wall_seconds"] for record in modeled]
    loads = [record["model"]["timing"].get("load_seconds") or 0 for record in modeled]
    seconds = _mean(walls)
    warm = round((sum(walls) - sum(loads)) / len(walls), 3) if walls else None
    return {
        "label": PROJECTION_LABEL,
        "basis": "3600 s divididos entre el promedio medido de segundos por commit revisado con el modelo; "
                 "el promedio incluye la carga del modelo en el primer commit",
        "seconds_per_commit": seconds,
        "commits_per_hour": round(3600 / seconds, 1) if seconds else None,
        "commits_per_day": round(86400 / seconds) if seconds else None,
        "seconds_per_commit_excluding_load": warm,
        "commits_per_hour_excluding_load": round(3600 / warm, 1) if warm else None,
    }


def _totals(records):
    summary = review_watch.summarize(records, now="")
    return {
        "commits": summary["commits"]["total"], "commits_reviewed": summary["commits"]["reviewed"],
        "commits_skipped": summary["commits"]["skipped"],
        "model_calls": summary["model"]["calls"], "model_valid": summary["model"]["valid"],
        "model_invalid": summary["model"]["invalid"],
        "deterministic_findings": summary["deterministic"]["findings"],
        "model_findings": summary["cross_check"]["total"],
        "findings_by_label": summary["findings_by_label"],
        "hallucinated_location_rate": summary["cross_check"]["outside_diff_rate"],
        "risk": summary["risk"],
        "wall_seconds_total": summary["timing"]["wall_seconds_total"],
        "wall_seconds_mean": summary["timing"]["wall_seconds_mean"],
        "tokens_per_second": summary["timing"]["tokens_per_second"],
    }


def _confirmed_unload(admin, sleep, timeout):
    try:
        unload_all(admin, sleep, timeout)
    except ProbeError as exc:
        raise RecordError(str(exc)) from exc


def collect_review_run(repo, shas, chat, admin, *, model=DEFAULT_MODEL, seed=DEFAULT_SEED, machine=DEFAULT_MACHINE, today=_utc_today,
                       clock=time.monotonic, sleep=time.sleep, user_name=None, ollama_url=DEFAULT_URL, unload_timeout=UNLOAD_TIMEOUT):
    """Review `shas` once with `review_watch` and return the scrubbed evidence document.

    `chat` is a chat transport (seeded, temperature 0, 4096-token context); `admin(path, payload)` talks to Ollama for
    version, model metadata, `/api/ps` and unloading. Nothing is requested until the inputs are validated.
    """
    validate_model(model)
    if not isinstance(seed, int) or isinstance(seed, bool) or not 0 <= seed <= 2**31 - 1:
        raise ValueError("seed must be an integer between 0 and 2147483647")
    shas = list(shas)
    _validate_range(repo, shas)
    version = admin("/api/version").get("version")
    try:
        metadata = _model_metadata(model, admin("/api/show", {"model": model}))
    except OllamaError:
        metadata = {"parameter_size": None, "quantization": None}
    try:
        _confirmed_unload(admin, sleep, unload_timeout)
        with tempfile.TemporaryDirectory(prefix="pudu-review-run-") as state:
            config = review_watch.ReviewConfig(repo=str(repo), state_dir=state, model=model, ollama_url=ollama_url, max_commits=max(1, min(len(shas), 100)),
                                               seed=seed)
            stamp = f"{today()}T00:00:00+00:00"
            result = review_watch.run_cycle(config, chat, commits=shas, clock=clock, now=lambda: stamp)
            if result["stopped"] or result["processed"] != len(shas):
                raise RecordError(f"the review stopped early ({result['stopped'] or 'incomplete'}); nothing was recorded")
            records = review_watch.read_records(Path(state) / review_watch.RECORDS_FILE)
        if [record.get("sha") for record in records] != shas or any(record["status"] == "error" for record in records):
            raise RecordError("a commit could not be read; nothing was recorded")
        _confirmed_unload(admin, sleep, unload_timeout)
    finally:
        try:
            unload_all(admin, sleep, unload_timeout)
        except (OllamaError, ProbeError):
            pass
    document = {
        "schema": RECORD_SCHEMA, "label": LABEL, "captured": today(), "machine": machine, "ollama_version": version,
        "model": {"tag": model, "parameter_size": metadata["parameter_size"], "quantization": metadata["quantization"]},
        "settings": {"num_ctx": NUM_CTX, "seed": seed, "temperature": 0, "think": False,
                     "complexity_limit": config.complexity_limit, "max_diff_bytes": config.max_diff_bytes,
                     "max_prompt_diff_chars": config.max_prompt_diff_chars, "max_findings": 8,
                     "stages": ["determinista", "modelo", "verificación contra el diff"]},
        "prompt": {"version": 1, "revisions": 0, "tuned": False, "system": review_watch.SYSTEM_PROMPT,
                   "user_template": review_watch.USER_TEMPLATE},
        "range": {"repository": "pudu-ai (este repositorio)", "commits": shas},
        "commits": [_commit_entry(record) for record in records],
        "totals": _totals(records),
        "projection": _projection(records),
        "notes": list(NOTES),
    }
    return scrub(document, (user_name if user_name is not None else Path.home().name,))


def serialize(document):
    """Canonical JSON text (sorted keys, two-space indent, trailing newline); refuses leaked local fragments."""
    text = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    fragment = find_forbidden(text)
    if fragment is not None:
        raise ValueError(f"review watch evidence contains forbidden fragment {fragment!r}")
    return text


def write_run(document, path):
    serialize(document)
    return write_canonical_json(document, path)


def build_parser():
    parser = argparse.ArgumentParser(description="Record one real local review run over a fixed commit range of this repository.")
    parser.add_argument("--ollama-url", default=DEFAULT_URL, help="Loopback Ollama URL (default: %(default)s)")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Local model tag (default: %(default)s)")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="Sampling seed (default: %(default)s)")
    parser.add_argument("--repo", type=Path, default=PROJECT_ROOT, help="Repository holding the fixed commits (default: this repository)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT, help="Output JSON path (default: %(default)s)")
    parser.add_argument("--machine", default=DEFAULT_MACHINE, help="Machine label (default: %(default)s)")
    return parser


def _default_chat_factory(url, seed):
    return build_chat(url, seed=seed, temperature=0)


def _default_admin_factory(url):
    return build_transport(url, REQUEST_TIMEOUT)


def main(argv=None, *, range_shas=FIXED_RANGE, chat_factory=_default_chat_factory, admin_factory=_default_admin_factory, sleep=time.sleep,
         clock=time.monotonic):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        url = validate_endpoint(args.ollama_url)
        validate_model(args.model)
        review_watch.check_repository(args.repo)
        document = collect_review_run(args.repo, range_shas, chat_factory(url, args.seed), admin_factory(url), model=args.model, seed=args.seed,
                                      machine=args.machine, clock=clock, sleep=sleep, ollama_url=url)
        print(f"Wrote {write_run(document, args.out)}")
        for item in document["commits"]:
            print(f"{item['short']} {item['status']} risk={item['model']['risk'] or '-'} determinista={len(item['deterministic']['findings'])} "
                  f"modelo={len(item['model']['findings'])} fuera={item['cross_check']['outside_diff']} {item['timing']['wall_seconds']}s")
        totals, projection = document["totals"], document["projection"]
        print(f"commits {totals['commits']} · determinista {totals['deterministic_findings']} · modelo {totals['model_findings']} · "
              f"tasa fuera del diff {totals['hallucinated_location_rate']} · promedio {totals['wall_seconds_mean']} s · "
              f"tok/s {totals['tokens_per_second']}")
        print(f"{projection['label']}: {projection['commits_per_hour']} commits por hora")
    except (OSError, ValueError, OllamaError, RecordError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
