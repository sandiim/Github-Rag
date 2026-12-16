"""Run a small local regression probe on two already indexed public repositories."""

import argparse
import json
import time
from pathlib import Path
from urllib.parse import quote

import httpx

COMMITS = {
    "markupsafe": "4e111271b1494995708a9e878a10829b5e10c7ba",
    "itsdangerous": "672971d66a2ef9f85151e53283113f33d642dabd",
}
CASES = [
    ("inventory", "markupsafe", "Could you list the files?"),
    ("purpose", "markupsafe", "What is the purpose of the MarkupSafe repository?"),
    ("function", "markupsafe", "Explain the escape function in src/markupsafe/__init__.py."),
    ("follow-up", "markupsafe", "How does it handle objects that define __html__?"),
    ("class", "itsdangerous", "Explain the purpose of the TimestampSigner class."),
    ("comparison", "markupsafe", "Compare escape and escape_silent. How do they handle None?"),
    ("dependencies", "markupsafe", "What are the runtime dependencies declared in pyproject.toml?"),
    ("unknown", "itsdangerous", "What Kubernetes deployment manifests are included in this repository?"),
    ("repeat", "markupsafe", "Explain the escape function in src/markupsafe/__init__.py."),
]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="http://127.0.0.1:8000")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case", action="append", choices=[case[0] for case in CASES])
    args = parser.parse_args()
    with httpx.Client(base_url=args.base, timeout=350) as client:
        repositories = client.get("/repositories").raise_for_status().json()
        ready = {repo["name"]: repo["id"] for repo in repositories if repo["status"] == "ready"}
        if not COMMITS.keys() <= ready.keys():
            parser.error("Index both public fixture repositories before running the probe.")
        with args.output.open("w", encoding="utf-8") as output:
            for label, repository, question in CASES:
                if args.case and label not in args.case:
                    continue
                started = time.perf_counter()
                with client.stream(
                    "POST", f"/repositories/{ready[repository]}/agent/stream", json={"question": question},
                ) as response:
                    response.raise_for_status()
                    rows = [json.loads(line) for line in response.iter_lines() if line]
                report = rows[-1].get("execution") or {}
                if report and report.get("commit_sha") != COMMITS[repository]:
                    raise RuntimeError(f"Unexpected indexed commit for {repository}")
                events = [row["event"] for row in rows if row["type"] == "execution"]
                citations = rows[-1].get("citations", [])
                for citation in citations:
                    path, start, end = citation["path"], citation["start_line"], citation["end_line"]
                    owner = "pallets"
                    sha = COMMITS[repository]
                    expected_url = (
                        f"https://github.com/{owner}/{repository}/blob/{sha}/{quote(path, safe='/')}#L{start}-L{end}"
                    )
                    source = client.get(
                        f"/repositories/{ready[repository]}/source",
                        params={"path": path, "commit_sha": sha},
                    ).raise_for_status().json()
                    if citation["url"] != expected_url or not 1 <= start <= end <= len(source["content"].splitlines()):
                        raise RuntimeError(f"Invalid citation in {label}: {citation}")
                trace = {
                    "case": label, "repository": repository, "question": question,
                    "seconds": round(time.perf_counter() - started, 3),
                    "mode": report.get("actual_mode", "error"), "fallback": report.get("fallback_reason"),
                    "planners": sum(e["event"] == "agent_plan_start" for e in events),
                    "retries": sum(e["event"] == "agent_planner_correction" for e in events),
                    "tools": [e.get("tool") for e in events if e["event"] == "agent_tool_execution"
                              and e.get("status") == "running"],
                    "recovery": [e.get("tool") for e in events if e["event"] == "agent_host_recovery"],
                    "citations": citations, "text": rows[-1].get("text"),
                    "events": events,
                }
                output.write(json.dumps(trace, ensure_ascii=True) + "\n")
                output.flush()
                print({key: value for key, value in trace.items() if key not in ("events", "text")}, flush=True)


if __name__ == "__main__":
    main()
