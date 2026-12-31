"""Select governing sections for a task, even before a file is chosen."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .change_bindings import BindingRegistry, ChangeBindingsError, resolve_change_bindings
from .change_bindings.registry import parse_bindings_yaml
from .index_policy import load_index_policy
from .markdown_search import fold_text
from .obligations.errors import CompletionCheckError
from .obligations.paths import validate_paths_allowed
from .spec_extraction import visible_lines
from .workspace_manifest import intent_compounds, load_workspace_manifest
from .workspace_paths import normalize_path


def digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def allowed_paths(policy, paths):
    try:
        normalized = validate_paths_allowed(paths, policy)
        for name in normalized:
            if {part.casefold() for part in Path(name).parts} & {".git", ".contractmesh"}:
                raise ValueError("Internal paths are outside intent review")
        return normalized
    except CompletionCheckError as exc:
        raise ValueError(f"{exc.message} {exc.path}") from exc


def indexed_scope(manifest, paths, symbols):
    """Resolve the same code symbols for preflight and a submitted plan."""
    wanted = {normalize_path(p) for p in paths}
    if not wanted:
        return [], list(symbols)
    docs = [d for d in manifest.get("documents", [])
            if normalize_path(str(d.get("path") or "")) in wanted]
    resolved = list(symbols)
    for doc in docs:
        if doc.get("kind") == "code_anchor":
            symbol = str(doc.get("symbol") or "").strip()
            if symbol and symbol not in resolved:
                resolved.append(symbol)
    return docs, resolved


def checked_file(policy, rel: str) -> Path:
    name, = allowed_paths(policy, [rel])
    path = policy.workspace.resolve() / name
    if path.resolve() != path or path.is_symlink():
        raise ValueError(f"Refusing symlink: {rel}")
    return path


def read_bytes(path: Path) -> bytes:
    if not path.is_file() or path.stat().st_size > 1_000_000:
        raise ValueError(f"Expected a regular file up to 1 MB: {path.name}")
    data = path.read_bytes()
    if b"\0" in data:
        raise ValueError(f"Expected text: {path.name}")
    return data


def words(text: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", fold_text(text)))


def matches(text: str, phrase: str) -> bool:
    return f" {words(phrase)} " in f" {words(text)} "


# Restrict short forms to noun phrases. "Logo que possível" describes
# timing, so neither a bare prefix nor a global synonym is appropriate.
_LOGO_NOUN = re.compile(
    r"\b(?:o|a|um|uma|seu|sua|novo|nova|nosso|nossa) logo\b"
    r"(?! (?:que possivel|apos|depois|antes|mais|cedo|em seguida|de manha)\b)"
    r"|\blogo(?= (?:da|do) (?:empresa|cliente|marca|portal|site|produto)\b)"
)
_LOGO_ADVERB = re.compile(
    r"\blogo (?:que|apos|depois|antes|mais|cedo|em seguida|de manha|a tarde|a noite)\b"
    r"|\b\w+(?:ar|er|ir|mos) logo (?:o|a|os|as|um|uma)\b"
    r"|\b(?:faca|faz|envie|envia|resolva|resolve|corrija|corrige)\b.* logo$"
)


def temporal_logo(text: str) -> bool:
    normalized = words(text)
    return bool(_LOGO_ADVERB.search(normalized) and not _LOGO_NOUN.search(normalized))


def _compound_boundaries(task: str, compounds: tuple[tuple[str, ...], ...]) -> set[int]:
    """Word offsets inside a configured name cannot start or end a selector."""
    blocked: set[int] = set()
    if not compounds:
        return blocked
    offset = 0
    # A comma, sentence break or newline between two names keeps them separate.
    for run in re.split(r"[^\w \t-]+", fold_text(task)):
        tokens = tuple(re.findall(r"[^\W_]+", run))
        for name in compounds:
            size = len(name)
            for start in range(len(tokens) - size + 1):
                if tokens[start:start + size] == name:
                    blocked.update(range(offset + start + 1, offset + start + size))
        offset += len(tokens)
    return blocked


def _task_contains(text: str, phrase: str, blocked: set[int]) -> bool:
    if phrase not in text:
        return False
    if not blocked:
        return True
    # An independent occurrence elsewhere in the request still counts.
    tokens, target = text.split(), phrase.split()
    size = len(target)
    return any(start not in blocked and start + size not in blocked
               and tokens[start:start + size] == target
               for start in range(len(tokens) - size + 1))


def task_matches(task: str, phrases: list[str], *, compounds: tuple[tuple[str, ...], ...] = ()):
    """Use the same vocabulary for discovery and review, never for lead terms."""
    normalized = f" {words(task)} "
    blocked = _compound_boundaries(task, compounds)
    # The alias replaces one word, so its word boundaries stay unchanged.
    expanded = _LOGO_NOUN.sub(lambda match: match[0].removesuffix("logo") + "logotipo", normalized)
    for phrase in phrases:
        alternatives = [f" {words(alt)} " for alt in phrase.split("|")]
        if any(_task_contains(normalized, alt, blocked) for alt in alternatives):
            yield {"task_phrase": phrase}
        elif expanded != normalized and any(_task_contains(expanded, alt, blocked) for alt in alternatives):
            yield {"task_phrase": phrase, "task_alias": "logo", "matched_term": "logotipo"}


def _phrases(data, field):
    values = data.get(field, [])
    if not isinstance(values, list) or any(
        not isinstance(v, str) or not all(words(x) for x in v.split("|")) for v in values
    ):
        raise ValueError(f"Expected a list of phrases for {field}")
    return values


def _section(text, key):
    rows = list(visible_lines(text))
    hits = [i for i, (_, line) in enumerate(rows)
            if re.match(r"^##\s+" + re.escape(key) + r"(?:[.]?\s|$)", line)]
    if len(hits) != 1:
        raise ValueError(f"Expected one level-two heading for intent section {key}")
    start = hits[0]
    stop = next((i for i in range(start + 1, len(rows))
                 if re.match(r"^#{1,2}\s", rows[i][1])), len(rows))
    excerpt = "\n".join(line for _, line in rows[start + 1:stop])
    if not excerpt or len(excerpt) > 4000:
        raise ValueError(f"Intent section {key} needs 1–4000 characters of visible prose")
    return rows[start][0], excerpt


def _source(policy, doc, local):
    data = read_bytes(checked_file(policy, doc["path"]))
    if digest(data) != local.get(doc["id"], {}).get("content_hash"):
        raise ValueError(f"Stale decision: {doc['path']}. Run contractmesh sync.")
    return data


def load_decision(policy, manifest, local, cid):
    docs = [d for d in manifest["documents"] if d.get("external_id") == cid]
    if len(docs) != 1 or docs[0]["kind"] != "contract" or docs[0].get("status") != "confirmed" or (
            docs[0].get("trust_level") != "confirmed"):
        raise ValueError(f"Expected one explicitly confirmed indexed contract: {cid}")
    doc = docs[0]
    data = _source(policy, doc, local)
    binding_path = Path(doc["path"]).with_suffix(".bindings.yml").as_posix()
    sidecar = read_bytes(checked_file(policy, binding_path))
    raw = parse_bindings_yaml(sidecar.decode())
    if not isinstance(raw.get("sections"), dict) or not all(
            isinstance(v, dict) for v in raw["sections"].values()):
        raise ValueError(f"Malformed intent sections for {cid}")
    reg = BindingRegistry.from_dict(raw)
    contract, = reg.contracts
    if (contract.contract_id != cid or contract.trust_level != "confirmed" or not contract.sections
            or contract.repo and contract.repo != doc["repo"]):
        raise ValueError(f"Invalid intent binding for {cid}")
    adrs = []
    for adr in manifest["documents"]:
        if (adr.get("kind") == "adr" and cid in (adr.get("related_contracts") or [])
                and adr.get("status") == "accepted" and adr.get("trust_level") == "accepted"):
            _source(policy, adr, local)
            adrs.append(adr)
    version = digest(data + b"\0" + sidecar)
    return doc, data.decode(), reg, raw["sections"], version, adrs


def index_task_phrases(policy, docs, local_docs, ids):
    """Cache section vocabulary for search only. Review always reloads the binding."""
    if not ids:
        return
    local = {doc["id"]: doc for doc in local_docs}
    for cid in ids:
        try:
            doc, text, _, sections, _, _ = load_decision(policy, {"documents": docs}, local, cid)
            phrases = {}
            for key, spec in sections.items():
                applies = spec.get("applies_to", {})
                if isinstance(applies, dict) and applies.get("tasks"):
                    _section(text, key)
                    phrases[key] = _phrases(applies, "tasks")
            if phrases:
                local[doc["id"]]["task_phrases"] = phrases
        except (ValueError, OSError):
            # A bad sidecar must still be diagnosed by check/preflight. Do not
            # make it a prerequisite for ordinary document indexing.
            continue


def intent_context(workspace, manifest, local, *, task="", category="", paths=(), symbols=()):
    from .decisions import decision_history

    config = load_workspace_manifest(workspace)
    if len(task) > 20000 or len(category) > 200:
        raise ValueError("Expected a task up to 20000 and a category up to 200 characters")
    ids = config["preflight"].get("intent_contracts", [])
    compounds = intent_compounds(config)
    if not isinstance(ids, list) or not all(ids) or len(ids) != len(set(ids)):
        raise ValueError("preflight.intent_contracts must list unique contract IDs")
    policy = load_index_policy(workspace, config)
    paths = allowed_paths(policy, paths)
    rules, decisions, versions = [], {}, {}
    for cid in ids:
        doc, text, registry, config_sections, version, adrs = load_decision(policy, manifest, local, cid)
        versions[cid] = [version, [local[a["id"]]["content_hash"] for a in adrs]]
        try:
            bindings = resolve_change_bindings(registry=registry, paths_changed=paths,
                                               symbols_changed=symbols, policy=policy).bindings
        except ChangeBindingsError as exc:
            raise ValueError(exc.message) from exc
        for section in registry.contracts[0].sections:
            key = section.id
            spec = config_sections[key]
            applies = spec.get("applies_to", {})
            if (not isinstance(applies, dict) or set(spec) - {"title", "applies_to", "always", "lead_terms"}
                    or set(applies) - {"paths", "symbols", "tasks", "categories"}
                    or type(spec.get("always", False)) is not bool):
                raise ValueError(f"Invalid intent settings for {cid}#{key}")
            line, excerpt = _section(text, key)
            lead_terms = _phrases(spec, "lead_terms")
            tasks = _phrases(applies, "tasks")
            categories = _phrases(applies, "categories")
            if not (spec.get("always") or tasks or categories or section.applies_to.paths
                    or section.applies_to.symbols):
                raise ValueError(f"Missing intent scope for {cid}#{key}")
            reasons = [b.evidence for b in bindings if b.section == key]
            reasons.extend(task_matches(task, tasks, compounds=compounds))
            reasons.extend({"category": name} for name in categories if any(words(alt) == words(category) for alt in name.split("|")))
            if not reasons and not spec.get("always"):
                continue
            rules.append({"id": f"{cid}#{key}", "contract_id": cid, "path": doc["path"],
                          "line": line, "rule": excerpt, "lead_terms": lead_terms,
                          "target_paths": list(section.applies_to.paths),
                          "matches": reasons or [{"always": True}],
                          "required_review": bool(reasons)})
        history = decision_history(policy, doc, version, adrs, local)
        if any(rule["contract_id"] == cid for rule in rules):
            decisions[cid] = {"version": version, "owner": doc.get("owner", {}),
                              "adrs": [{"id": a.get("external_id"), "path": a["path"],
                                        "digest": local[a["id"]]["content_hash"]} for a in adrs],
                              "history": history}
    context = {"rules": rules, "decisions": decisions, "versions": versions}
    if compounds:
        context["scope_digest"] = digest("\n".join(" ".join(name) for name in compounds).encode())
    return context
