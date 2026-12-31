"""Exercise the installed wheel via its CLI and MCP stdio, outside the checkout."""

from __future__ import annotations

import asyncio
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

CLI = Path(sys.executable).with_name("contractmesh")
WORKSPACE = Path("basic").resolve()
SPEC = "specs/001-batch/spec.md"
SERVICE = "src/main/java/BatchService.java"
TEST = "src/test/java/BatchServiceTest.java"
RECEIPT_RULE = "Keep the return date on loan receipts."


def cli(*args: str, stdin: str | None = None, exit_code: int = 0) -> str:
    result = subprocess.run(
        [str(CLI), *args], cwd=WORKSPACE, text=True, input=stdin,
        stdout=subprocess.PIPE, timeout=60,
    )
    if result.returncode != exit_code:
        raise RuntimeError(f"Expected exit {exit_code} from {args}, got {result.returncode}")
    return result.stdout


def git(*args: str) -> str:
    return subprocess.check_output(
        ["git", "-c", "user.name=Example", "-c", "user.email=ci@example.invalid",
         "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
        cwd=WORKSPACE, text=True, timeout=30,
    ).strip()


def write(path: str, text: str) -> None:
    target = WORKSPACE / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def commit() -> str:
    git("add", "--", "contractmesh.yml", ".contractmeshignore", "docs", "src", "tests", "specs")
    git("commit", "-qm", "Update example")
    return git("rev-parse", "HEAD")


def check_upgrade() -> None:
    def snapshot(root: Path):
        index = root / ".contractmesh/index/search-index.local.json"
        data = json.loads(index.read_bytes())
        docs = {doc["id"]: root / doc["chunk_path"] for doc in data["documents"]}
        chunks = set()
        for key, path in docs.items():
            rows = [json.loads(line) for line in path.read_bytes().splitlines()]
            assert rows and all(row["doc_id"] == key for row in rows), "Incorrect chunk mapping"
            chunks.update(row["chunk_id"] for row in rows)
        return docs, chunks

    before, old_chunks = snapshot(Path("before-upgrade"))
    after, new_chunks = snapshot(WORKSPACE)
    assert before and before.keys() <= after.keys(), "Upgrade lost indexed documents"
    assert old_chunks <= new_chunks, "Upgrade lost public chunk IDs"
    assert not any("ignored.py" in key for key in after), "Custom ignore rule lost"
    for key, path in after.items():
        assert path.stem == hashlib.sha256(key.encode()).hexdigest(), "Old chunk path after upgrade"
    print("Upgrade preserved the workspace and public IDs and refreshed the index")


def check_clients() -> StdioServerParameters:
    clients = ("cursor", "claude-code", "claude-desktop")
    if sys.version_info >= (3, 11):
        import tomllib
        clients += ("codex",)
    entries = {}
    for name in clients:
        raw = subprocess.check_output(
            [str(CLI), "--workspace", "basic", "mcp", "config", "--client", name],
            text=True, timeout=30,
        )
        if name == "codex":
            entry = tomllib.loads(raw)["mcp_servers"]["contractmesh"]
        else:
            entry = json.loads(raw)["mcpServers"]["contractmesh"]
        if entry["command"] != str(CLI) or entry["args"] != ["--workspace", str(WORKSPACE), "mcp"]:
            raise RuntimeError(f"Invalid {name} configuration")
        entries[name] = entry
    return StdioServerParameters(**entries["cursor"])


async def call(client, tool, **args):
    result = await client.call_tool(tool, args)
    if result.isError:
        raise RuntimeError(f"MCP call failed: {tool}")
    payload = json.loads(result.content[0].text)
    if "error" in payload:
        raise RuntimeError(f"MCP tool returned an error: {tool}")
    return payload


async def check_basic(client):
    # Check the metadata clients actually receive, including shared parameter types.
    tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    for name in (
        "evolution_trace", "branch_context", "orient_workspace", "related_tests",
        "suggest_tests_for_diff", "list_drift", "list_gaps", "pr_impact",
        "bootstrap_review", "get_doc_chunks",
    ):
        tool = tools[name]
        assert tool.description and tool.description.strip(), name
        for param, field in tool.inputSchema["properties"].items():
            assert field.get("description", "").strip(), f"{name}.{param}"

    status = await call(client, "index_status", deep=True)
    assert status["manifest_exists"] and not status["recommend_rebuild"]
    assert status["missing_chunks_count"] == status["chunk_path_collisions"] == 0
    assert status["invalid_chunk_files_count"] == 0
    result = await call(client, "preflight_change", symbol="ExampleService.greet")
    assert "APP-CONTRACT-001" in result["card"]["text"]
    diagnostics = await call(client, "symbol_diagnostics")
    assert diagnostics["symbol_review"]["pending"] == 0
    print("Installed MCP server passed preflight and symbol diagnostics")
    return tools


async def check_draft(client):
    review = json.loads(cli("bootstrap", "--agent", "--git-history", "20"))
    assert review == await call(client, "bootstrap_review", history_limit=20)
    item = next(item for item in review["groups"] if item["path"] == SERVICE)
    assert item["git_history"]["commits"] == [git("rev-parse", "HEAD")]
    group = item["id"]
    args = ("bootstrap", "--draft", group, "--git-history", "20")
    context = json.loads(cli(*args))
    options = {"group_id": group, "history_limit": 20}
    assert context == await call(client, "bootstrap_draft", **options)
    assert [s["path"] for s in context["sources_consulted"]] == [SERVICE, TEST]
    proposal = {
        **context["proposal_template"], "title": "Batch size",
        "rules": [{"text": "Reject batches above 40 items.", "citations": ["S1:4", "S2:3"]}],
    }
    preview = json.loads(cli(*args, "--proposal", "-", stdin=json.dumps(proposal)))
    assert preview == await call(client, "bootstrap_draft", **options, proposal=proposal)
    assert "status: draft" in preview["markdown"] and "S2:3" in preview["markdown"]
    assert not preview["rules_without_test_citations"]
    assert preview["verification"]["status"] == "insufficient_evidence"
    proposal["rules"] = [{"text": "Never reject size above 40.", "citations": ["S1:2", "S1:4", "S1:5"]}]
    negative = json.loads(cli(*args, "--proposal", "-", stdin=json.dumps(proposal)))
    assert negative == await call(client, "bootstrap_draft", **options, proposal=proposal)
    assert negative["verification"]["status"] == "contradicted"
    assert negative["verification"]["rules"][0]["reason"] == "negated_guard"
    proposal["rules"] = [{"text": "Reject size above 41.", "citations": ["S1:2"]}]
    incomplete = json.loads(cli(*args, "--proposal", "-", stdin=json.dumps(proposal)))
    assert incomplete == await call(client, "bootstrap_draft", **options, proposal=proposal)
    check, = incomplete["verification"]["rules"]
    assert check["status"] == "insufficient_evidence" and not check["evidence"]
    assert check["citation_suggestion"]["missing_citations"] == ["S1:4", "S1:5"]
    assert check["citation_suggestion"]["status_if_cited"] == "contradicted"
    proposal["rules"] = [{"text": "Reject size above 41.", "citations": ["S1:2", "S1:4", "S1:5"]}]
    brief = json.loads(cli(*args, "--proposal", "-", "--verify", stdin=json.dumps(proposal)))
    assert brief == await call(client, "bootstrap_verify", **options, proposal=proposal)
    review = {"snapshot": brief["snapshot"], "findings": [
        {"rule": 1, "verdict": "contradicted", "citations": ["S1:2", "S1:4", "S1:5"],
         "explanation": "The guard uses 40 as its boundary."},
    ]}
    Path("proposal.json").write_text(json.dumps(proposal), encoding="utf-8")
    checked = json.loads(cli(*args, "--proposal", str(Path("proposal.json").resolve()),
                             "--verify", "--review", "-", stdin=json.dumps(review)))
    assert checked == await call(client, "bootstrap_verify", **options, proposal=proposal, review=review)
    assert checked["verification"]["status"] == "contradicted" and checked["trust_level"] == "draft"
    assert not checked["reviewer_findings"][0]["disagreement"]
    assert not list((WORKSPACE / ".contractmesh/generated/bootstrap-drafts").glob("*.md"))
    print("Installed CLI and MCP agree on ranked evidence and the cited draft")


async def check_changes(client):
    config = (WORKSPACE / "contractmesh.yml").read_text(encoding="utf-8")
    write("contractmesh.yml", config.replace(
        "  include:", "  spec_driven:\n    - spec-kit\n  include:\n    - specs/**"))
    service = """public class BatchService {
    static final int MAX_SIZE = 40;
    public void check(int size) {
        if (size > MAX_SIZE) {
            throw new IllegalArgumentException();
        }
    }
}
"""
    write(SERVICE, service.replace("= 40", "= 30"))
    write(TEST, """class BatchServiceTest {
    @Test void rejectsLargeBatch() {
        assertThrows(IllegalArgumentException.class, () -> new BatchService().check(41));
    }
}
""")
    git("init", "-q", "--template=", "-b", "main")
    (WORKSPACE / "specs").mkdir()
    commit()
    write(SERVICE, service)
    commit()
    cli("sync")
    await check_draft(client)

    rule = "docs/contracts/example-contract.md"
    contract = (WORKSPACE / rule).read_text(encoding="utf-8")
    contract = contract.replace("status: draft", "status: confirmed").replace(
        "related_anchors:", "related_anchors:\n  - BatchService")
    write(rule, contract + "\n## Batches\n| `items` | Maximum 40 (`MAX_SIZE`) |\n")
    base = commit()
    pr = ("pr", "check", "--base", base, "--json")
    write(SERVICE, service.replace("MAX_SIZE", "BATCH_LIMIT").replace("= 40", "= 80"))
    commit()
    renamed = json.loads(cli(*pr, "--fail-on-conflict"))
    assert renamed["status"] == "review" and renamed["coverage"]["status"] == "not_assessed"
    assert renamed["potential_conflicts"] == renamed["comparisons"] == 0
    inferred, = renamed["inferred_renames"]
    assert inferred["potential_conflict"] and inferred["trust_level"] == "inferred"
    assert inferred["uses"] == [{"baseline_line": 4, "line": 4}]
    review = await call(client, "review_pull_request", base=base)
    assert review["inferred_renames"] == [inferred]
    for size in (40, 80):
        write(SPEC, f"FR-001: Allow {size} items in `BatchService`.\nAPP-CONTRACT-001\n")
        write(SERVICE, service.replace("= 40", f"= {size}"))
        commit()
        cli("sync")
        spec = json.loads(cli("spec", "validate", SPEC, "--json"))
        assert spec == await call(client, "validate_change_spec", path=SPEC)
        assert spec["conflict_check"]["comparisons"] > 0
        if size == 40:
            assert not spec["potential_conflicts"]
            passed = json.loads(cli(*pr, "--fail-on-conflict"))
            assert passed["status"] == "passed" and passed["coverage"]["status"] == "assessed"
        else:
            assert spec["potential_conflicts"][0]["limit"] == 40
            assert json.loads(cli(*pr))["status"] == "review"
            blocked = json.loads(cli(*pr, "--fail-on-conflict", exit_code=1))
            assert blocked["status"] == "blocked" and blocked["potential_conflicts"] == 2
            assert blocked["code_limits"][0]["name"] == "MAX_SIZE"

    promotion = json.loads(cli("spec", "suggest-promotions", SPEC, "--base", base, "--json"))
    assert promotion == await call(client, "suggest_spec_promotions", path=SPEC, base=base)
    assert promotion["status"] == "needs_reconciliation" and not promotion["suggestions"]
    write(SPEC, "FR-001: Allow 40 items in `BatchService`.\nAPP-CONTRACT-001\n")
    write(SERVICE, service.replace("= 40", "= 40 + 40"))
    commit()
    blocked = json.loads(cli(*pr, "--fail-on-conflict", exit_code=1))
    assert blocked["status"] == "blocked" and blocked["coverage"]["status"] == "assessed"
    assert blocked["potential_conflicts"] == 1 and blocked["code_limits"][0]["value"] == 80
    summed = await call(client, "review_pull_request", base=base)
    assert summed["status"] == "review" and summed["code_limits"] == blocked["code_limits"]
    write(SERVICE, service.replace("= 40", "= 40 * 2"))
    commit()
    product = json.loads(cli(*pr, "--fail-on-conflict", exit_code=1))
    assert product["code_limits"] == blocked["code_limits"]
    assert (await call(client, "review_pull_request", base=base))["code_limits"] == product["code_limits"]
    write(SERVICE, service.replace("= 40", "= 40 * factor()"))
    commit()
    partial = json.loads(cli(*pr, "--fail-on-conflict"))
    assert partial["status"] == "review" and partial["coverage"]["status"] == "partial"
    assert any(g["reason"] == "unsupported_expression"
               for p in partial["coverage"]["paths"] if p["path"] == SERVICE for g in p["gaps"])
    brief = json.loads(cli(*pr, "--agent"))
    assert brief == await call(client, "review_pull_request", base=base)
    packet = brief["semantic_review"]
    change = next(c for c in packet["changes"] if "40 * factor()" in c["text"])
    decision = next(d for d in packet["decisions"]
                    if d["id"] in change["decision_ids"] and "Maximum 40" in d["text"])
    feedback = {"snapshot": packet["snapshot"], "assessments": [{
        "change_id": change["id"], "decision_id": decision["id"], "applicability": "applicable",
        "change_operation": "Compute the batch limit using a dynamic factor.",
        "decision_scope": "The batch size has a maximum of 40.",
        "explanation": "The multiplier changes the same batch size constrained by this decision.",
    }], "findings": [{
        "change_id": change["id"], "decision_id": decision["id"],
        "verdict": "potential_conflict", "explanation": "A factor above one could exceed the batch limit.",
    }]}
    advised = json.loads(cli(*pr, "--agent-review", "-", stdin=json.dumps(feedback)))
    assert advised == await call(client, "review_pull_request", base=base, feedback=feedback)
    assert advised["semantic_review"]["assessment_counts"]["applicable"] == 1
    assert advised["status"] == "review" and advised["coverage"] == brief["coverage"]
    deterministic = {k: v for k, v in advised["coverage"].items() if k != "agent_omissions"}
    assert deterministic == partial["coverage"]
    reviews = [{"number": number, "merged": True, "comments": [
        {"id": number, "reviewer": "alex", "body": "Always cap the batch size.", "path": SERVICE},
    ]} for number in (5, 6)]
    learned = json.loads(cli("pr", "learn", "--from-json", "-", "--reviewer", "alex", stdin=json.dumps(reviews)))
    assert learned == await call(client, "learn_from_pr_reviews", pulls=reviews, reviewers=["alex"])
    assert learned["suggestions"][0]["pr_count"] == 2
    write(rule, contract + "\n## Recovery\n" + "Background. " * 50
          + "`RETRY_BATCH` requires approval.\n")
    destination = commit()
    write(SERVICE, service.replace("if (size", "dispatch(Action.RETRY_BATCH);\n        if (size"))
    commit()
    direct = json.loads(cli("pr", "check", "--base", destination, "--agent"))
    assert direct == await call(client, "review_pull_request", base=destination)
    packet = direct["semantic_review"]
    suggestion, = [p for p in packet["direct_suggestions"] if p["reason"] == "constant"]
    quote = next(q for q in packet["decisions"] if q["id"] == suggestion["decision_id"])
    assert "RETRY_BATCH" in quote["text"] and quote["column"] > 400 and quote["truncated"]
    print("Installed package passed spec, PR and post-merge checks")


def prepare_intent():
    # For upgrades this runs under the previous release, before its final sync.
    config = (WORKSPACE / "contractmesh.yml").read_text(encoding="utf-8")
    write("contractmesh.yml", config + """
preflight:
  intent_contracts:
    - APP-CONTRACT-001
  intent_compounds:
    - Atlas Cloud
""")
    path = "docs/contracts/example-contract.md"
    contract = (WORKSPACE / path).read_text(encoding="utf-8")
    write(path, contract.replace("status: draft", "status: confirmed")
          + f"\n## 1. Receipts\n\n{RECEIPT_RULE}\n\n## 2. Login\n\nCheck the interactive login flow.\n")
    write("docs/contracts/example-contract.bindings.yml", """id: APP-CONTRACT-001
trust_level: confirmed
sections:
  "1":
    applies_to:
      tasks:
        - loan receipt
  "2":
    applies_to:
      tasks:
        - login Atlas|login com Atlas
      categories:
        - interactive-login
""")
    write("src/main/java/AtlasController.java", """import io.swagger.v3.oas.annotations.tags.Tag;
@Tag(name = "Autenticação Atlas")
public class AtlasController {}
""")
    # The competing document wins on keywords alone. Only the Java label
    # supplies the complete phrase for the partial contract.
    for key, name, body in (
        ("002", "access", "Atlas uses `AtlasController` for interactive access."),
        ("003", "mail", "Autenticação por Atlas para notificações."),
    ):
        write(f"docs/contracts/{name}.md", f"""---
id: APP-CONTRACT-{key}
title: {name}
status: partial
owner:
  team: app-team
  service: app
---
# {name}

{body}
""")


async def installed_intent(client, task, *args, **scope):
    result = await call(client, "preflight_change", task=task, **scope)
    assert result == json.loads(cli("intent", "--task", task, *args)), task
    return result["details"]["intent"]


async def check_retrieval(client):
    access, mail = "docs/contracts/access.md", "docs/contracts/mail.md"
    for task in ("autenticação Atlas", "Atlas autenticacao", "autenticação com Atlas"):
        intent = await installed_intent(client, task)
        assert [row["path"] for row in intent["suggestions"][:2]] == [access, mail], task
        first = intent["suggestions"][0]
        assert first["trust_level"] == "partial" and not intent["rules"], task
        chunk = await call(client, "get_chunk", chunk_id=first["chunk_id"])
        assert "AtlasController" in first["snippet"] and first["snippet"] in chunk["text"], task
    # Negation must not earn the two-word label bonus.
    negative = await installed_intent(client, "autenticação sem Atlas")
    assert [row["path"] for row in negative["suggestions"][:2]] == [mail, access]

    compound = "login com Atlas Cloud"
    for task, required in (("login Atlas", True), (compound, False),
                           ("LOGIN ATLAS-CLOUD", False), (compound + " e login Atlas", True)):
        intent = await installed_intent(client, task)
        ids = [rule["id"] for rule in intent["rules"] if rule["required_review"]]
        assert ids == (["APP-CONTRACT-001#2"] if required else []), task
        assert ("plan_review" in intent) == required, task
    explicit = await installed_intent(client, compound, "--category", "interactive-login",
                                      category="interactive-login")
    rule, = explicit["rules"]
    assert rule["required_review"] and rule["matches"] == [{"category": "interactive-login"}]
    print("Installed CLI and MCP agree on label variants, cited evidence and compound names")


async def check_intent(client):
    task = "Restyle a loan receipt"
    intent = await installed_intent(client, task)
    plan = "Move the return date to the top of the receipt."
    review = {
        "preflight": intent["plan_review"]["preflight"], "plan": plan,
        "assessments": [{
            "rule_id": "APP-CONTRACT-001#1", "rule_quote": RECEIPT_RULE, "target_quote": plan,
            "verdict": "aligned", "explanation": "The date remains on the receipt.",
        }],
    }
    packet = await call(client, "review_intent", task=task, plan_review=review)
    assert packet == json.loads(cli("intent", "--task", task, "--plan-review", "-",
                                    "--fail-on-review", stdin=json.dumps(review)))
    assert packet["status"] == "agent_aligned"
    write("README.md", "Loan receipts show the return date at the top.\n")
    cli("sync")
    result = await call(client, "completion_check", paths_changed=["README.md"],
                        task=task, baseline=packet["baseline"])
    assert result["intent_review"]["status"] == "pending" and not result["can_mark_done"]
    preview = json.loads(cli("decision", "--contract", "APP-CONTRACT-001", "--approver", "example",
                             "--date", "2026-01-02", "--reason", "Test preview",
                             "--reference", "https://example.org/browse/DEMO-12"))
    assert not preview["written"] and not (WORKSPACE / preview["path"]).exists()
    print("Installed package passed task, plan review, completion and decision preview checks")


async def check_discovery(params, default_tools):
    legacy = "docs_drift_check"
    assert legacy in default_tools and "documentation_impact" in default_tools
    compact = StdioServerParameters(
        command=params.command, args=params.args,
        env={**(params.env or {}), "CONTRACTMESH_HIDE_DEPRECATED": "1"},
    )
    async with stdio_client(compact) as streams, ClientSession(*streams) as client:
        await client.initialize()
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        assert set(tools) == set(default_tools) - {legacy}
        for name, tool in tools.items():
            assert tool.inputSchema == default_tools[name].inputSchema, name
            assert tool.outputSchema == default_tools[name].outputSchema, name
        # A client with a cached tool name must still receive the original wrapper.
        old = await call(client, legacy)
        assert old["deprecated"] and old["replacement"] == "documentation_impact"
        assert old["documentation_impact"] == await call(client, "documentation_impact")


async def smoke():
    if sys.argv[1] == "upgrade":
        check_upgrade()
    params = check_clients()
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        tools = await check_basic(client)
        if sys.argv[1] == "wheel":
            await check_changes(client)
            prepare_intent()
            cli("sync")
            cli("check")
        await check_retrieval(client)
        await check_intent(client)
    await check_discovery(params, tools)


if __name__ == "__main__":
    if (Path(sys.prefix).resolve() != Path("venv").resolve()
            or sys.argv[1:] not in (["wheel"], ["upgrade"], ["prepare"])):
        sys.exit("Run via scripts/test-installed-distribution.sh in a fresh workspace")
    if sys.argv[1] == "prepare":
        prepare_intent()
    else:
        asyncio.run(asyncio.wait_for(smoke(), timeout=120))
