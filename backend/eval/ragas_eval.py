"""Phase 2C: RAGAS scoring of the answered in-scope answers from Phase 2B.

Metrics: Faithfulness, AnswerRelevancy (RAGAS's name for ResponseRelevancy) and FactualCorrectness in
recall mode (does the answer contain the reference facts? Extra correct detail is not penalized).

Works only from the Phase 2B results file (answers.jsonl). It makes no calls to the generator (Llama).
The judge is an OpenAI-compatible endpoint set in the repo .env (JUDGE_BASE_URL, JUDGE_API_KEY,
JUDGE_MODEL), at temperature 0. Embeddings for AnswerRelevancy come from the local nomic-embed-text.
Reference answers for FactualCorrectness come from eval/reference_answers.json.

Every judge call goes through one transport that keeps under a tokens-per-minute budget, waits out
per-minute 429s using the wait Groq gives, and stops cleanly on a daily limit. Judge responses are
cached on disk, so a re-run pays only for calls it has not made yet.

Requires the eval extra (ragas==0.4.4), already installed in the main venv.

Usage (from backend/):
    .\\.venv\\Scripts\\python.exe -m eval.ragas_eval                # score (resumable)
    .\\.venv\\Scripts\\python.exe -m eval.ragas_eval --plan-only    # estimate only, no judge calls

If the judge's daily limit is reached, the run stops with exit code 3 and prints
"daily limit reached, re-run later to resume". Saved scores are kept and no summary is written.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import random
import re
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import httpx
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.settings import Settings
from app.rag.ollama import EmbeddingClient
from eval.metrics import mean
from eval.ragas_stats import (
    group_stats,
    least_faithful,
    pearson,
    sanity_sample,
    select_answered_in_scope,
    strip_citation_markers,
)

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"  # the repo-root .env
GENERATOR_MARKERS = ("llama3.1", "llama-3.1-8b")  # the Phase 2B generator family, not allowed as judge
JUDGE_TEMPERATURE = 0
REASONING_EFFORT = "low"  # gpt-oss on Groq: fewer reasoning tokens, so fewer tokens per minute
FACTUAL_MODE = "recall"
REFERENCE_FILE = Path(__file__).with_name("reference_answers.json")

# Rate limits. Groq's free tier for openai/gpt-oss-120b, per third-party summaries (verify in the
# Groq console, Limits page): 30 requests/min, 8,000 tokens/min, 200,000 tokens/day.
TPM_BUDGET = 7000  # stay under 8,000 with a margin
GROQ_FREE_DAILY_TOKENS = 200_000
RATE_MAX_ATTEMPTS = 8
RETRY_MARGIN_S = 2.0
FALLBACK_WAIT_S = 30.0
DEFAULT_MAX_OUT_TOKENS = 1024  # used when a request does not state max_tokens
REQUEST_CHARS_PER_TOKEN = 3  # conservative: JSON bodies have more tokens per character than prose

# Output caps per metric (tokens). A cap that is too low truncates the JSON and costs a retry.
FAITH_MAX_TOKENS = 1024
RELEVANCY_MAX_TOKENS = 512
FC_MAX_TOKENS = 1024
PROMPT_OVERHEAD_TOKENS = 350  # instructions and schema, for the estimate only
CHARS_PER_TOKEN = 4

CONCURRENCY = 1
JUDGE_TIMEOUT_S = 90
ATTEMPT_TIMEOUT_S = 240
MAX_ATTEMPTS = 4
BACKOFF_BASE_S = 4
SANITY_COUNT = 8
CONSISTENCY_SAMPLES = 3
CONSISTENCY_SEED = 20260101
CONSISTENCY_TOL = 1e-9
DAILY_LIMIT_MARKERS = ("tokens per day", "requests per day", "per day", "(tpd)", "(rpd)")
EXIT_DAILY_LIMIT = 3
EXCERPT_CHARS = 200
DEFAULT_IN = Path(r"D:\dev\eval-data\answers\phase2b\answers.jsonl")
DEFAULT_OUT = Path(r"D:\dev\eval-data\answers\phase2c")
EXPERIMENT = "rag-answer-eval"
SCORED_METRICS = ("faithfulness", "answer_relevancy", "factual_correctness")

SECRET_SHAPES = re.compile(r"(gsk_[A-Za-z0-9]+|sk-[A-Za-z0-9_\-]{8,}|org[_-][A-Za-z0-9]+)")
_known_secrets: list[str] = []  # the judge key is added in main(); never printed


class DailyLimitReached(RuntimeError):
    """The judge's daily quota is spent. Retrying in this run cannot succeed."""


class JudgeSettings(BaseSettings):
    """Reads JUDGE_* from the repo .env. The key is a SecretStr, so it never prints."""

    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")
    judge_base_url: str
    judge_api_key: SecretStr
    judge_model: str


def redact(text: str) -> str:
    """Remove the judge key and any key- or organization-shaped id from text before it is printed."""
    for secret in _known_secrets:
        if secret:
            text = text.replace(secret, "[redacted]")
    return SECRET_SHAPES.sub("[redacted]", text)


def check_judge(settings: JudgeSettings) -> None:
    name = settings.judge_model.lower()
    if any(marker in name for marker in GENERATOR_MARKERS):
        raise SystemExit(f"JUDGE_MODEL={settings.judge_model!r} is the generator family; choose a different model.")


def make_embeddings(client: EmbeddingClient):
    """Adapt the app's local nomic-embed-text client to RAGAS's embedding interface."""
    from ragas.embeddings.base import BaseRagasEmbedding

    class OllamaNomicEmbeddings(BaseRagasEmbedding):
        def embed_text(self, text: str, **kwargs) -> list[float]:
            return client.embed([text])[0]

        async def aembed_text(self, text: str, **kwargs) -> list[float]:
            return (await asyncio.to_thread(client.embed, [text]))[0]

    return OllamaNomicEmbeddings()


class TokenBudget:
    """A sliding 60-second token budget, shared by every judge call in the run."""

    def __init__(self, tokens_per_minute: int):
        self.limit = tokens_per_minute
        self.events: deque[tuple[float, int]] = deque()
        self.lock = asyncio.Lock()

    def _used(self, now: float) -> int:
        while self.events and now - self.events[0][0] >= 60:
            self.events.popleft()
        return sum(tokens for _, tokens in self.events)

    async def acquire(self, tokens: int) -> None:
        async with self.lock:
            while True:
                now = time.monotonic()
                # A single request larger than the budget goes through once the window is empty.
                if self._used(now) + tokens <= self.limit or not self.events:
                    self.events.append((now, tokens))
                    return
                wait = 60 - (now - self.events[0][0]) + 0.5
                await asyncio.sleep(max(wait, 0.5))


def estimate_request_tokens(request: httpx.Request) -> int:
    """Tokens this request will count against the budget: body size plus the reserved max output."""
    body = request.content
    try:
        payload = json.loads(body)
    except (ValueError, TypeError):
        payload = {}
    max_out = payload.get("max_completion_tokens") or payload.get("max_tokens") or DEFAULT_MAX_OUT_TOKENS
    return len(body) // REQUEST_CHARS_PER_TOKEN + int(max_out)


DURATION = re.compile(r"(\d+(?:\.\d+)?)(ms|m|s)")


def retry_after_seconds(headers: httpx.Headers, message: str) -> float:
    """The wait Groq gives: the retry-after header, else 'try again in 1m30.5s' in the message."""
    header = headers.get("retry-after")
    if header:
        try:
            return float(header)
        except ValueError:
            pass
    match = re.search(r"try again in ((?:\d+(?:\.\d+)?(?:ms|m|s))+)", message)
    if not match:
        return FALLBACK_WAIT_S
    total = 0.0
    for value, unit in DURATION.findall(match.group(1)):
        total += float(value) * {"ms": 0.001, "s": 1.0, "m": 60.0}[unit]
    return total or FALLBACK_WAIT_S


def is_daily_limit_text(message: str) -> bool:
    lowered = message.lower()
    return any(marker in lowered for marker in DAILY_LIMIT_MARKERS)


class RateLimitedTransport(httpx.AsyncBaseTransport):
    """Wraps the judge's HTTP transport: budgets tokens, waits out per-minute 429s, and returns
    daily-limit 429s at once so the caller can stop."""

    def __init__(self, inner: httpx.AsyncBaseTransport, budget: TokenBudget):
        self.inner = inner
        self.budget = budget

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        estimate = estimate_request_tokens(request)
        for attempt in range(1, RATE_MAX_ATTEMPTS + 1):
            await self.budget.acquire(estimate)
            response = await self.inner.handle_async_request(request)
            if response.status_code != 429:
                return response
            body = await response.aread()
            await response.aclose()
            message = body.decode("utf-8", "replace")
            keep = [(k, v) for k, v in response.headers.items()
                    if k.lower() not in ("content-length", "content-encoding", "transfer-encoding")]
            if is_daily_limit_text(message) or attempt == RATE_MAX_ATTEMPTS:
                # Returned to the caller, which raises it. A daily limit is not retried here.
                return httpx.Response(429, headers=keep, content=body, request=request)
            await asyncio.sleep(retry_after_seconds(response.headers, message) + RETRY_MARGIN_S)
        raise AssertionError("unreachable")


def build_metrics(judge_settings: JudgeSettings, embeddings_client: EmbeddingClient, cache_dir: Path,
                  budget: TokenBudget):
    from openai import AsyncOpenAI
    from ragas.cache import DiskCacheBackend
    from ragas.llms.base import llm_factory
    from ragas.metrics.collections import AnswerRelevancy, FactualCorrectness, Faithfulness

    http_client = httpx.AsyncClient(
        transport=RateLimitedTransport(httpx.AsyncHTTPTransport(), budget),
        timeout=JUDGE_TIMEOUT_S,
    )
    client = AsyncOpenAI(
        base_url=judge_settings.judge_base_url,
        api_key=judge_settings.judge_api_key.get_secret_value(),  # never printed or logged
        timeout=JUDGE_TIMEOUT_S,
        max_retries=0,  # 429s are handled by RateLimitedTransport, not by the SDK
        http_client=http_client,
    )
    cache = DiskCacheBackend(cache_dir=str(cache_dir))

    def judge(max_tokens: int):
        return llm_factory(judge_settings.judge_model, provider="openai", client=client, cache=cache,
                           temperature=JUDGE_TEMPERATURE, reasoning_effort=REASONING_EFFORT,
                           max_tokens=max_tokens)

    embeddings = make_embeddings(embeddings_client)
    return (Faithfulness(llm=judge(FAITH_MAX_TOKENS)),
            AnswerRelevancy(llm=judge(RELEVANCY_MAX_TOKENS), embeddings=embeddings, strictness=3),
            FactualCorrectness(llm=judge(FC_MAX_TOKENS), mode=FACTUAL_MODE))


def load_references(path: Path = REFERENCE_FILE) -> dict[tuple[str, str], str]:
    entries = json.loads(path.read_text(encoding="utf-8"))
    refs = {(e["repo"], e["id"]): e["reference"] for e in entries}
    if len(refs) != len(entries):
        raise ValueError(f"duplicate repo/id entries in {path.name}")
    return refs


def is_daily_limit(exc: BaseException) -> bool:
    """True when the error (or its cause chain) reports a daily quota."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if is_daily_limit_text(str(current)):
            return True
        current = current.__cause__ or current.__context__
    return False


def estimate_judge_load(rows: list[dict], references: dict) -> tuple[int, int]:
    """Rough judge calls and tokens for these rows. Each call counts its prompt plus its max output."""
    calls = 0
    tokens = 0
    for row in rows:
        answer = len(strip_citation_markers(row["answer"])) / CHARS_PER_TOKEN
        question = len(row["question"]) / CHARS_PER_TOKEN
        contexts = sum(len(c["text"]) for c in row["retrieved"]) / CHARS_PER_TOKEN
        planned = [
            (PROMPT_OVERHEAD_TOKENS + question + answer, FAITH_MAX_TOKENS),              # statements
            (PROMPT_OVERHEAD_TOKENS + contexts + 2 * answer, FAITH_MAX_TOKENS),         # verdicts
            (PROMPT_OVERHEAD_TOKENS + answer, RELEVANCY_MAX_TOKENS),                    # questions
        ]
        reference = references.get((row["repo"], row["id"]))
        if reference is not None:
            ref = len(reference) / CHARS_PER_TOKEN
            planned += [(PROMPT_OVERHEAD_TOKENS + ref, FC_MAX_TOKENS),                 # claims
                        (PROMPT_OVERHEAD_TOKENS + ref + answer, FC_MAX_TOKENS)]         # verdicts
        calls += len(planned)
        tokens += sum(prompt + out for prompt, out in planned)
    return calls, int(tokens)


def print_estimate(todo: list[dict], references: dict) -> None:
    calls, tokens = estimate_judge_load(todo, references)
    print(f"Estimate for {len(todo)} answers still to score: about {calls} judge calls and {tokens:,} tokens "
          "(prompts plus reserved max output; a rough worst case, not a measurement).")
    print(f"At {TPM_BUDGET:,} tokens per minute that is at least {tokens / TPM_BUDGET:.0f} minutes of waiting. "
          "The consistency check adds about 6 more calls (3 rows, faithfulness only).")
    if tokens > GROQ_FREE_DAILY_TOKENS:
        print(f"This is more than the free daily token limit for this model (about {GROQ_FREE_DAILY_TOKENS:,} "
              "tokens, per third-party summaries; the Limits page in your Groq console is authoritative). "
              "The run will stop at the daily limit and resume later from saved rows.")


async def faithfulness_with_claims(metric, question: str, answer: str, contexts: list[str]) -> tuple[float, list[str], int]:
    """Same steps as Faithfulness.ascore (contexts joined with newlines), keeping the claim verdicts."""
    statements = await metric._create_statements(question, answer)
    if not statements:
        return float("nan"), [], 0
    verdicts = await metric._create_verdicts(statements, "\n".join(contexts))
    score = metric._compute_score(verdicts)
    unsupported = [s.statement for s in verdicts.statements if s.verdict == 0]
    return float(score), unsupported, len(verdicts.statements)


async def consistency_check(faith, rows: list[dict]) -> None:
    """Check on a fixed sample that the internal-steps faithfulness equals Faithfulness.ascore().

    The judge cache is on, so the second path reuses the first path's judge outputs. The check
    therefore tests the score computation and wiring, not judge determinism.
    """
    sample = random.Random(CONSISTENCY_SEED).sample(rows, min(CONSISTENCY_SAMPLES, len(rows)))
    print(f"Consistency check on {len(sample)} samples: internal steps vs Faithfulness.ascore()")
    for row in sample:
        question = row["question"]
        answer = strip_citation_markers(row["answer"])
        contexts = [chunk["text"] for chunk in row["retrieved"]]
        internal, _, _ = await faithfulness_with_claims(faith, question, answer, contexts)
        official = float((await faith.ascore(user_input=question, response=answer,
                                             retrieved_contexts=contexts)).value)
        same = (math.isnan(internal) and math.isnan(official)) or abs(internal - official) <= CONSISTENCY_TOL
        print(f"  {row['repo']}:{row['id']} internal={internal:.6f} ascore={official:.6f} "
              f"{'match' if same else 'MISMATCH'}")
        if not same:
            raise SystemExit("Consistency check failed: internal faithfulness differs from Faithfulness.ascore(). "
                             "No scoring was run.")


async def score_row(row: dict, faith, relevancy, factual, references: dict) -> dict:
    question = row["question"]
    answer = strip_citation_markers(row["answer"])
    contexts = [chunk["text"] for chunk in row["retrieved"]]
    reference = references.get((row["repo"], row["id"]))
    result = {"repo": row["repo"], "id": row["id"], "type": row["type"], "question": question,
              "answer": row["answer"], "gold_hit": bool(row["gold_hit"]),
              "faithfulness": None, "unsupported": [], "statements": 0,
              "answer_relevancy": None, "factual_correctness": None, "error": None}
    last_error = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            faithfulness, unsupported, n_statements = await asyncio.wait_for(
                faithfulness_with_claims(faith, question, answer, contexts), ATTEMPT_TIMEOUT_S)
            relevance = await asyncio.wait_for(relevancy.ascore(user_input=question, response=answer),
                                               ATTEMPT_TIMEOUT_S)
            factual_score = None
            if reference is not None:
                factual_result = await asyncio.wait_for(factual.ascore(response=answer, reference=reference),
                                                        ATTEMPT_TIMEOUT_S)
                factual_score = float(factual_result.value)
            result.update(faithfulness=faithfulness, unsupported=unsupported, statements=n_statements,
                          answer_relevancy=float(relevance.value), factual_correctness=factual_score, error=None)
            return result
        except Exception as exc:  # rate limits, timeouts and parse errors are retried alike
            if is_daily_limit(exc):
                raise DailyLimitReached(redact(f"{type(exc).__name__}: {str(exc)[:200]}")) from exc
            last_error = redact(f"{type(exc).__name__}: {str(exc)[:200]}")
            if attempt < MAX_ATTEMPTS:
                await asyncio.sleep(BACKOFF_BASE_S * 2 ** (attempt - 1))
    result["error"] = last_error
    return result


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _status(result: dict) -> str:
    if result["error"]:
        return "error"
    fc = result["factual_correctness"]
    fc_text = "n/a" if fc is None else f"{fc:.2f}"
    return f"faith={result['faithfulness']:.2f} fc={fc_text}"


async def run_scoring(todo: list[dict], out_path: Path, faith, relevancy, factual, references: dict) -> bool:
    """Score the rows, appending each result. Returns False if the daily limit stopped the run."""
    semaphore = asyncio.Semaphore(CONCURRENCY)
    stop = asyncio.Event()
    timings: list[float] = []
    total = len(todo)

    async def one(row: dict) -> None:
        if stop.is_set():
            return
        async with semaphore:
            if stop.is_set():
                return
            started = time.perf_counter()
            try:
                result = await score_row(row, faith, relevancy, factual, references)
            except DailyLimitReached as exc:
                stop.set()
                print(f"Daily limit hit at {row['repo']}:{row['id']} ({exc}). No new judge calls.")
                return
            timings.append(time.perf_counter() - started)
        with out_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(result, ensure_ascii=False) + "\n")
        remaining = total - len(timings)
        eta = mean(timings) * remaining / CONCURRENCY
        print(f"[{len(timings)}/{total}] {result['repo']}:{result['id']} {_status(result)}  ETA {eta / 60:.1f}m")

    await asyncio.gather(*(one(row) for row in todo))
    return not stop.is_set()


async def score_pending(todo: list[dict], selected: list[dict], out_path: Path,
                        faith, relevancy, factual, references: dict) -> bool:
    try:
        await consistency_check(faith, selected)
    except Exception as exc:
        if is_daily_limit(exc):
            raise DailyLimitReached(redact(f"{type(exc).__name__}: {str(exc)[:200]}")) from exc
        raise
    return await run_scoring(todo, out_path, faith, relevancy, factual, references)


def stop_for_daily_limit(out_path: Path) -> None:
    saved = len(load_jsonl(out_path))
    print(f"daily limit reached, re-run later to resume. {saved} rows are saved in {out_path}. "
          "No summary was written.")
    raise SystemExit(EXIT_DAILY_LIMIT)


def summary_markdown(scores: list[dict], planned: int, judge_model: str, embed_model: str,
                     correlation: float, correlation_n: int) -> str:
    ok = [s for s in scores if not s["error"]]
    fc_n = sum(1 for s in ok if s["factual_correctness"] is not None)
    lines = ["# RAGAS evaluation (Phase 2C)", "",
             f"Inputs: answered in-scope answers from Phase 2B. Scored {len(ok)} of {planned} "
             f"({len(scores) - len(ok)} errors after retries).",
             f"Judge: `{judge_model}` (OpenAI-compatible, temperature {JUDGE_TEMPERATURE}, "
             f"reasoning effort {REASONING_EFFORT}). Embeddings for AnswerRelevancy: `{embed_model}`.",
             "Faithfulness is judged against all retrieved chunks, in order (what the model saw), "
             "with the [n] markers removed from the answer. AnswerRelevancy is RAGAS's current name "
             "for ResponseRelevancy. FactualCorrectness is in recall mode: the share of reference facts "
             f"the answer contains. It is scored on {fc_n} rows; reference answers are in "
             "`eval/reference_answers.json`.", "",
             "Mean with 95% bootstrap CI (1000 resamples, seed 20260101).", ""]
    for metric in SCORED_METRICS:
        lines += [f"## {metric} by repo", "", "| repo | n | mean | 95% CI |", "|---|---|---|---|"]
        for name, s in group_stats(ok, metric, "repo").items():
            lines.append(f"| {name} | {s['n']} | {s['mean']:.3f} | {s['ci_lo']:.3f} to {s['ci_hi']:.3f} |")
        lines += ["", f"## {metric} by question type", "", "| type | n | mean | 95% CI |", "|---|---|---|---|"]
        for name, s in group_stats(ok, metric, "type").items():
            lines.append(f"| {name} | {s['n']} | {s['mean']:.3f} | {s['ci_lo']:.3f} to {s['ci_hi']:.3f} |")
        lines.append("")
    lines += ["## Five least faithful answers", ""]
    for s in least_faithful(ok, 5):
        excerpt = s["answer"][:EXCERPT_CHARS].replace("\n", " ").replace("|", "\\|")
        unsupported = "; ".join(s["unsupported"]) or "(none listed)"
        lines += [f"**{s['repo']} {s['id']}** (faithfulness {s['faithfulness']:.2f}): {s['question']}", "",
                  f"- Answer: {excerpt}", f"- Unsupported claims: {unsupported}", ""]
    lines += ["## Faithfulness vs citation hitting a gold span (Phase 2B)", "",
              f"Pearson r = {correlation:.3f} over n = {correlation_n} answered in-scope answers. "
              "Gold hit is 1 when a cited chunk covers at least 50% of a gold span. With this sample size, "
              "treat the correlation as indicative only.", ""]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--answers", type=Path, default=DEFAULT_IN)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--plan-only", action="store_true")
    args = parser.parse_args()

    all_rows = load_jsonl(args.answers)
    selected = select_answered_in_scope(all_rows)
    references = load_references()
    missing = [f"{r['repo']}:{r['id']}" for r in selected if (r["repo"], r["id"]) not in references]
    out_path = args.out / "ragas_scores.jsonl"
    done = {(r["repo"], r["id"]) for r in load_jsonl(out_path)}
    todo = [r for r in selected if (r["repo"], r["id"]) not in done]
    print(f"Inputs: {len(selected)} answered in-scope answers from {args.answers.name}")
    print(f"Reference answers: {len(references)} loaded; {len(selected) - len(missing)} selected rows have one.")
    if missing:
        print("No reference for: " + ", ".join(missing) + " (FactualCorrectness skipped for these)")
    print(f"Resuming: {len(selected) - len(todo)} done, {len(todo)} to score.")
    print_estimate(todo, references)
    if args.plan_only:
        return

    judge = JudgeSettings()
    check_judge(judge)
    _known_secrets[:] = [judge.judge_api_key.get_secret_value()]
    args.out.mkdir(parents=True, exist_ok=True)
    print(f"Judge model: {judge.judge_model}")

    settings = Settings()
    embeddings_client = EmbeddingClient(settings.ollama_base_url, settings.effective_embedding_model)
    budget = TokenBudget(TPM_BUDGET)
    faith, relevancy, factual = build_metrics(judge, embeddings_client, args.out / "judge_cache", budget)
    if todo:
        try:
            completed = asyncio.run(score_pending(todo, selected, out_path, faith, relevancy, factual, references))
        except DailyLimitReached as exc:
            print(f"Daily limit detail: {exc}")
            completed = False
        if not completed:
            stop_for_daily_limit(out_path)

    scores = [r for r in load_jsonl(out_path) if (r["repo"], r["id"]) in {(s["repo"], s["id"]) for s in selected}]
    by_key = {(r["repo"], r["id"]): r for r in selected}
    for s in scores:
        s["gold_hit_float"] = float(by_key[(s["repo"], s["id"])]["gold_hit"])
    ok = [s for s in scores if s["faithfulness"] is not None and not math.isnan(s["faithfulness"])]
    correlation = pearson([s["faithfulness"] for s in ok], [s["gold_hit_float"] for s in ok])

    for sample in sanity_sample(ok, SANITY_COUNT, seed=20260101):
        print("-" * 80)
        print(f"{sample['repo']} {sample['id']} ({sample['type']}) faithfulness={sample['faithfulness']:.2f}")
        print(f"Q: {sample['question']}")
        print(f"A: {strip_citation_markers(sample['answer'])[:600]}")
        print(f"Unsupported: {sample['unsupported'] or '(none)'}")

    summary_path = args.out / "ragas_summary.md"
    summary_path.write_text(summary_markdown(scores, len(selected), judge.judge_model,
                                             settings.effective_embedding_model, correlation, len(ok)),
                            encoding="utf-8")
    print(f"Wrote {summary_path}")
    _log_mlflow(args.out, scores, judge.judge_model)


def _log_mlflow(out: Path, scores: list[dict], judge_model: str) -> None:
    try:
        import mlflow
    except ImportError:
        print("[mlflow] not installed, skipping")
        return
    ok = [s for s in scores if s["faithfulness"] is not None and not math.isnan(s["faithfulness"])]
    answer_rel = [s["answer_relevancy"] for s in ok if s["answer_relevancy"] is not None]
    factual = [s["factual_correctness"] for s in ok if s["factual_correctness"] is not None]
    mlflow.set_experiment(EXPERIMENT)
    with mlflow.start_run(run_name=f"ragas-{datetime.now():%Y%m%d-%H%M%S}"):
        mlflow.log_params({"judge_model": judge_model, "judge_temperature": JUDGE_TEMPERATURE,
                           "reasoning_effort": REASONING_EFFORT, "factual_mode": FACTUAL_MODE,
                           "tpm_budget": TPM_BUDGET, "concurrency": CONCURRENCY})
        mlflow.log_metrics({
            "faithfulness_mean": mean([s["faithfulness"] for s in ok]) if ok else float("nan"),
            "answer_relevancy_mean": mean(answer_rel) if answer_rel else float("nan"),
            "factual_correctness_mean": mean(factual) if factual else float("nan"),
            "scored": float(len(ok)), "errors": float(len(scores) - len(ok)),
        })
        mlflow.log_artifact(str(out / "ragas_summary.md"))
        mlflow.log_artifact(str(out / "ragas_scores.jsonl"))


if __name__ == "__main__":
    main()
