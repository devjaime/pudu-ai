"""Record one real run of the model-driven repository search over the Transformers fixture, as evidence for the PyCon talk.

`gemma4:e4b` answers four Spanish questions about the fixture, one after another, by calling the read-only tools in
`pudu_agent.repo_agent` through the validated tool loop. Code then grades each final answer against ground truth that
was computed by code (`pudu_agent.repo_agent_eval`): every `file:line` citation is checked for existence and against
the expected locations. One deterministic, scrubbed JSON document (`pudu.repo-agent-run/v1`) keeps, per question, the
tool-call trace, the answer, the grade, the timings and the tokens per second, plus the totals. The run uses a 4096-token
context and moves to 8192 only if 4096 truncated a prompt (both attempts are recorded). Failures and hallucinated
citations stay in the record. The model is unloaded afterwards and `/api/ps` must be empty.

    PUDU_TRANSFORMERS_FIXTURE=/path/to/transformers PYTHONPATH=python python3 -m pudu_agent.repo_agent_record
        [--repo PATH] [--ollama-url URL] [--model TAG] [--seed N] [--out PATH]
"""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import time

from pudu_agent import repo_agent, repo_agent_eval
from pudu_agent.gemma4_smoke import (
    DEFAULT_MACHINE, DEFAULT_MODEL, DEFAULT_URL, EVIDENCE_DIR, _model_metadata, build_transport, scrub, tokens_per_second, validate_model,
)
from pudu_agent.model_client import OllamaError, validate_endpoint
from pudu_agent.model_memory_probe import UNLOAD_TIMEOUT, ProbeError, unload_all
from pudu_agent.talk_snapshot import find_forbidden
from pudu_agent.tool_loop import ChatTransport
from pudu_agent.transformers_ollama_demo import FIXTURE, resolve_fixture_root
from pudu_agent.transformers_repo_profile import write_profile as write_canonical_json

RECORD_SCHEMA = "pudu.repo-agent-run/v1"
DEFAULT_OUTPUT = EVIDENCE_DIR / "repo-agent-run.json"
DEFAULT_SEED = 7
CONTEXTS = (4096, 8192)
TRUNCATION_MARGIN = 32
REQUEST_TIMEOUT = 600.0
MAX_ANSWER_CHARS = 2000
PROMPT_REVISIONS = 1
LABEL = "medido en este equipo; fixture transformers v5.20.2; una corrida por pregunta; seed fijo"
NOTES = (
    "La primera pregunta incluye la carga del modelo en memoria; el índice AST del repositorio se construye una vez antes de las preguntas y su tiempo se informa aparte.",
    "La verdad de referencia se calculó con código (ripgrep y ast), no a mano; el calificador comprueba que cada ruta y línea citada exista y que coincida con una ubicación esperada.",
    "Una corrida por pregunta, con seed fijo y temperatura 0: no es un benchmark y no mide la variación entre corridas.",
    "Antes de registrar se hicieron corridas de prueba que no se guardaron; tras ellas se ajustó una vez el formato de cita pedido en el prompt (revisiones: 1) y el calificador aprendió a leer `ruta`:línea con comillas de Markdown. Después de la corrida registrada no se cambió nada.",
    "Contexto: se usa 4096 tokens y se pasa a 8192 solo si 4096 truncó algún prompt; los intentos quedan en context_attempts.",
)


class RecordError(RuntimeError):
    """The recorded run cannot continue or cannot be trusted."""


def _utc_today():
    return datetime.now(timezone.utc).date().isoformat()


class _AnswerTap:
    """Wraps a chat transport and keeps the last assistant reply that carried no tool call (the full final answer)."""

    def __init__(self, inner):
        self.inner = inner
        self.answer = ""

    def chat(self, model, messages, tools=None, think=False, format=None):
        response = self.inner.chat(model, messages, tools, think) if format is None else self.inner.chat(model, messages, tools, think, format)
        message = response.get("message") if isinstance(response, dict) else None
        if isinstance(message, dict) and not message.get("tool_calls") and isinstance(message.get("content"), str):
            self.answer = message["content"]
        return response


def _iterations(events):
    rows = []
    for event in events:
        if event["type"] == "model_reply":
            rows.append({"iteration": event["iteration"], "tool_call_count": event["tool_call_count"], "wall_seconds": event["wall_seconds"],
                         "eval_count": event["eval_count"], "prompt_eval_count": event["prompt_eval_count"],
                         "tokens_per_second": event["tokens_per_second"]})
    return rows


def _context_used(rows):
    return max([(row["prompt_eval_count"] or 0) + (row["eval_count"] or 0) for row in rows], default=0)


def _run_question(repo, chat, model, spec, truth, index, clock, user_name):
    tap = _AnswerTap(chat)
    log = repo_agent.CallLog()
    registry = repo_agent.build_registry(repo, index, log)
    loop = repo_agent.run_repo_question(tap, model, repo, spec["text"], registry=registry, clock=clock)
    answer = scrub((tap.answer or loop.final_text)[:MAX_ANSWER_CHARS], (user_name,))
    trace = repo_agent.trace_from_loop(loop, log)
    iterations = _iterations(loop.events)
    totals = loop.totals
    entry = {
        "id": spec["id"], "text": spec["text"], "truth": {"kind": truth["kind"], "method": truth["method"], "expected": truth["expected"]},
        "status": loop.status, "answer": answer, "trace": trace, "iterations": iterations,
        "tool_calls": {"executed": totals["executed_calls"], "rejected": totals["rejected_calls"]},
        "grade": repo_agent_eval.grade_answer(repo, truth, answer),
        "timing": {"wall_seconds": totals["wall_seconds"]},
        "tokens": {"eval_count": totals["eval_count"], "prompt_eval_count": totals["prompt_eval_count"],
                   "eval_duration": totals["eval_duration"], "tokens_per_second": totals["tokens_per_second"]},
        "context_used_max": _context_used(iterations),
    }
    if loop.error:
        entry["error"] = loop.error
    return entry


def _attempt_totals(questions):
    grades = [item["grade"] for item in questions]
    return repo_agent_eval.summarize_grades(grades)["verdicts"]


def _totals(questions):
    summary = repo_agent_eval.summarize_grades([item["grade"] for item in questions])
    walls = [item["timing"]["wall_seconds"] for item in questions]
    evals = sum(item["tokens"]["eval_count"] for item in questions)
    durations = sum(item["tokens"]["eval_duration"] for item in questions)
    return {
        "questions": len(questions), "verdicts": summary["verdicts"],
        "tool_calls_executed": sum(item["tool_calls"]["executed"] for item in questions),
        "tool_calls_rejected": sum(item["tool_calls"]["rejected"] for item in questions),
        "citations": summary["citations"], "correct": summary["correct"], "wrong": summary["wrong"],
        "hallucinated": summary["hallucinated"], "file_only": summary["file_only"], "hallucinated_rate": summary["hallucinated_rate"],
        "wall_seconds_total": round(sum(walls), 3), "wall_seconds_mean": round(sum(walls) / len(walls), 3) if walls else None,
        "eval_count": evals, "tokens_per_second": tokens_per_second({"eval_count": evals, "eval_duration": durations}),
    }


def _confirmed_unload(admin, sleep, timeout):
    try:
        unload_all(admin, sleep, timeout)
    except ProbeError as exc:
        raise RecordError(str(exc)) from exc


def collect_repo_run(repo, chat_factory, admin, *, questions=repo_agent_eval.QUESTIONS, model=DEFAULT_MODEL, seed=DEFAULT_SEED,
                     machine=DEFAULT_MACHINE, today=_utc_today, clock=time.monotonic, sleep=time.sleep, user_name=None, ollama_url=DEFAULT_URL,
                     unload_timeout=UNLOAD_TIMEOUT, fixture=None, contexts=CONTEXTS):
    """Ask every question once and return the scrubbed evidence document.

    `chat_factory(num_ctx)` returns a seeded, temperature-0 chat transport for that context; `admin(path, payload)` talks to
    Ollama for version, model metadata, `/api/ps` and unloading. Inputs and ground truth are checked before any request.
    """
    validate_model(model)
    if not isinstance(seed, int) or isinstance(seed, bool) or not 0 <= seed <= 2**31 - 1:
        raise ValueError("seed must be an integer between 0 and 2147483647")
    root = Path(repo).resolve()
    if not root.is_dir():
        raise ValueError("repo must be a directory")
    try:
        truths = repo_agent_eval.build_ground_truth(root, questions)
    except repo_agent_eval.TruthError as exc:
        raise RecordError(f"ground truth could not be computed: {exc}") from exc
    fixture = dict(fixture or FIXTURE)
    user = user_name if user_name is not None else Path.home().name
    version = admin("/api/version").get("version")
    try:
        metadata = _model_metadata(model, admin("/api/show", {"model": model}))
    except OllamaError:
        metadata = {"parameter_size": None, "quantization": None}
    try:
        _confirmed_unload(admin, sleep, unload_timeout)
        index = repo_agent.RepoIndex(root)
        started = clock()
        index.ensure()
        index_info = {"build_seconds": round(clock() - started, 3), "files": index.ensure().files, "parse_errors": index.parse_errors,
                      "source_roots": list(index.source_roots)}
        attempts, final_questions, final_ctx = [], [], contexts[0]
        for num_ctx in contexts:
            chat = chat_factory(num_ctx)
            final_questions = [_run_question(root, chat, model, spec, truth, index, clock, user)
                               for spec, truth in zip(questions, truths)]
            final_ctx = num_ctx
            used = max((item["context_used_max"] for item in final_questions), default=0)
            truncated = used >= num_ctx - TRUNCATION_MARGIN
            attempts.append({"num_ctx": num_ctx, "truncated": truncated, "context_used_max": used, "verdicts": _attempt_totals(final_questions)})
            if not truncated:
                break
        _confirmed_unload(admin, sleep, unload_timeout)
    finally:
        try:
            unload_all(admin, sleep, unload_timeout)
        except (OllamaError, ProbeError):
            pass
    document = {
        "schema": RECORD_SCHEMA, "label": LABEL, "captured": today(), "machine": machine, "ollama_version": version,
        "model": {"tag": model, "parameter_size": metadata["parameter_size"], "quantization": metadata["quantization"]},
        "fixture": fixture,
        "settings": {"num_ctx": final_ctx, "seed": seed, "temperature": 0, "think": False, "max_iterations": repo_agent.MAX_ITERATIONS,
                     "max_result_chars": repo_agent.MAX_RESULT_CHARS, "max_list": repo_agent.MAX_LIST,
                     "context_truncated": attempts[-1]["truncated"]},
        "context_attempts": attempts,
        "prompt": {"system": repo_agent.SYSTEM_PROMPT, "revisions": PROMPT_REVISIONS, "tuned_per_question": False},
        "tools": repo_agent.describe_tools(repo_agent.build_registry(root, index)),
        "index": index_info,
        "questions": final_questions,
        "totals": _totals(final_questions),
        "notes": list(NOTES),
    }
    return scrub(document, (user,))


def serialize(document):
    """Canonical JSON text (sorted keys, two-space indent, trailing newline); refuses leaked local fragments."""
    text = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    fragment = find_forbidden(text)
    if fragment is not None:
        raise ValueError(f"repo agent evidence contains forbidden fragment {fragment!r}")
    return text


def write_run(document, path):
    serialize(document)
    return write_canonical_json(document, path)


def build_parser():
    parser = argparse.ArgumentParser(description="Record one real run of the model-driven repository search over the Transformers fixture.")
    parser.add_argument("--repo", type=Path, default=None, help="Fixture root (default: PUDU_TRANSFORMERS_FIXTURE or the pinned location)")
    parser.add_argument("--ollama-url", default=DEFAULT_URL, help="Loopback Ollama URL (default: %(default)s)")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Local model tag (default: %(default)s)")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="Sampling seed (default: %(default)s)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT, help="Output JSON path (default: %(default)s)")
    parser.add_argument("--machine", default=DEFAULT_MACHINE, help="Machine label (default: %(default)s)")
    return parser


def _default_chat_factory(url, seed, num_ctx):
    return ChatTransport(url, num_ctx=num_ctx, seed=seed, temperature=0, timeout=REQUEST_TIMEOUT)


def _default_admin_factory(url):
    return build_transport(url, REQUEST_TIMEOUT)


def main(argv=None, *, questions=repo_agent_eval.QUESTIONS, fixture=None, chat_factory=_default_chat_factory,
         admin_factory=_default_admin_factory, sleep=time.sleep, clock=time.monotonic):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        url = validate_endpoint(args.ollama_url)
        validate_model(args.model)
        repo = args.repo or resolve_fixture_root()
        document = collect_repo_run(repo, lambda num_ctx: chat_factory(url, args.seed, num_ctx), admin_factory(url), questions=questions,
                                    model=args.model, seed=args.seed, machine=args.machine, ollama_url=url, fixture=fixture, sleep=sleep,
                                    clock=clock)
        print(f"Wrote {write_run(document, args.out)}")
        for item in document["questions"]:
            counts = item["grade"]["counts"]
            print(f"{item['id']} {item['grade']['verdict']} llamadas={item['tool_calls']['executed']} correctas={counts['correct']} "
                  f"incorrectas={counts['wrong']} alucinadas={counts['hallucinated']} {item['timing']['wall_seconds']}s "
                  f"{item['tokens']['tokens_per_second']} t/s")
        totals = document["totals"]
        print(f"preguntas {totals['questions']} · citas {totals['citations']} · citas alucinadas {totals['hallucinated']} "
              f"(tasa {totals['hallucinated_rate']}) · contexto {document['settings']['num_ctx']} · promedio {totals['wall_seconds_mean']} s")
    except (OSError, ValueError, OllamaError, RecordError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
