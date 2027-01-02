"""Conservative write targets for common Codex shell edits. Never run input."""
from __future__ import annotations

import ast
import re
import shlex
from pathlib import Path


def _literal(node, names):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return names.get(node.id)
    if isinstance(node, ast.Call) and len(node.args) == 1:
        fn = node.func
        if (isinstance(fn, ast.Name) and fn.id == "Path" or
                isinstance(fn, ast.Attribute) and fn.attr == "Path"):
            return _literal(node.args[0], names)
    return None


def _python(source):
    """Resolve simple Path assignments and literal open modes without importing scripts."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        if re.search(r"\.write_(text|bytes)\s*\(", source):
            raise ValueError("Unparsed Python write")
        return
    names = {}
    for statement in tree.body:
        if isinstance(statement, ast.Assign):
            for target in statement.targets:
                if isinstance(target, ast.Name):
                    names[target.id] = _literal(statement.value, names)
        for call in ast.walk(statement):
            if not isinstance(call, ast.Call):
                continue
            fn = call.func
            if isinstance(fn, ast.Attribute) and fn.attr in ("write_bytes", "write_text", "touch", "unlink"):
                yield _literal(fn.value, names)
            elif (isinstance(fn, ast.Name) and fn.id == "open" or
                  isinstance(fn, ast.Attribute) and fn.attr == "open"):
                method = isinstance(fn, ast.Attribute)
                index = 0 if method else 1
                mode = next((kw.value for kw in call.keywords if kw.arg == "mode"),
                            call.args[index] if len(call.args) > index else None)
                if mode is not None and any(c in (_literal(mode, names) or "") for c in "wax+"):
                    target = fn.value if method else call.args[0] if call.args else None
                    yield _literal(target, names)


# Keep quotes until after recognizing operators. shlex.split alone turns
# both a search for '>' and a real output redirection into the same token.
_TOKEN = re.compile(
    r"""(?:[^\\'"\s;&|<>]|\\.|'[^']*'|"(?:[^"\\]|\\.)*")+"""
    r"""|&>>|&>|&&|\|\||<<<|<<|>>|>\||>&|<&|[;&|<>]"""
)


def _tokens(line):
    tokens = []
    pos = 0
    while pos < len(line):
        if line[pos].isspace():
            pos += 1
            continue
        if line[pos] == "#":
            break
        match = _TOKEN.match(line, pos)
        if not match:
            raise ValueError("Incomplete shell word")
        tokens.append(match.group())
        pos = match.end()
    return tokens


def _word(token):
    return shlex.split(token)[0] if token else ""


def _commands(command):
    """Split command lists, keeping quoted arguments and here-document bodies separate."""
    lines = iter(command.split("\n"))
    for line in lines:
        while line.endswith("\\"):
            line = line[:-1] + next(lines, "")
        # Quoted sed programs and Python -c scripts may span several lines.
        for _ in range(64):
            try:
                tokens = _tokens(line)
                break
            except ValueError:
                more = next(lines, None)
                if more is None:
                    raise
                line += "\n" + more
        else:
            raise ValueError("Long multiline command")
        if not tokens:
            continue
        body = None
        argv = []
        stream = iter(tokens)
        for token in stream:
            if token in (";", "&&", "||", "|", "&"):
                if argv:
                    yield argv, body, None
                argv, body = [], None
            elif token == "<<":
                delimiter = _word(next(stream, ""))
                payload = []
                for row in lines:
                    if row == delimiter:
                        break
                    payload.append(row)
                body = "\n".join(payload)
            elif token in (">", ">>", "&>", "&>>", ">|"):
                if argv and argv[-1].isdigit() and re.search(r"\b" + argv[-1] + r">", line):
                    argv.pop()
                name = _word(next(stream, ""))
                if name != "/dev/null":
                    yield [], None, name
            elif token in ("<&", ">&", "<", "<<<"):
                if argv and argv[-1].isdigit() and token == ">&":
                    argv.pop()
                next(stream, None)
            else:
                argv.append(_word(token))
        if argv:
            yield argv, body, None


def _outputs(argv, body):
    name, args = Path(argv[0]).name, argv[1:]
    if name == "sed" and any(a == "-i" or a.startswith(("-i", "--in-place")) for a in args):
        # BSD sed takes an empty backup suffix, GNU sed accepts -i alone.
        files, script = [], False
        stream = iter(args)
        for arg in stream:
            if arg in ("-e", "-f"):
                next(stream, None)
                script = True
            elif not arg or arg.startswith("-"):
                continue
            elif not script:
                script = True
            else:
                files.append(arg)
        yield from files
    elif name == "perl":
        # Inline substitutions such as perl -pi -e 's/x/y/' file.
        inplace = False
        for index, arg in enumerate(args):
            if re.fullmatch(r"-[pn]*i.*", arg):
                inplace = True
            elif re.fullmatch(r"-[pn]*[eE]", arg):
                if inplace:
                    yield from (a for a in args[index + 2:] if not a.startswith("-"))
                break
            elif not arg.startswith("-"):
                break
    elif name in ("tee", "touch", "rm", "cp", "mv"):
        files = [a for a in args if not a.startswith("-") and a != "/dev/null"]
        yield from files[-1:] if name == "cp" else files
    elif re.fullmatch(r"python(?:3(?:\.\d+)?)?", name):
        if "-c" in args:
            index = args.index("-c") + 1
            if index < len(args):
                yield from _python(args[index])
        elif body is not None and (not args or "-" in args):
            yield from _python(body)


def shell_writes(workspace: Path, cwd: Path, tool_input: dict) -> tuple[str, ...]:
    """Return known workspace-relative targets. Empty means no recognized write."""
    command = tool_input.get("command")
    if not isinstance(command, str) or not command.strip():
        return ()
    if len(command) > 256000:
        raise ValueError("Oversized shell command")
    if re.match(r"^\s*(?:/\S*/)?(?:ba|z)?sh\s+-[lic]*c\s+", command):
        wrapper = shlex.split(command)
        if len(wrapper) == 3:
            command = wrapper[2]
    directory = cwd / (tool_input.get("workdir") or tool_input.get("cwd") or ".")
    paths = set()
    for argv, body, output in _commands(command):
        if argv and argv[0] == "cd":
            if len(argv) != 2:
                raise ValueError("Ambiguous directory")
            directory /= argv[1]
            continue
        for target in [output] if output is not None else _outputs(argv, body):
            if not target or target.strip() != target or "\\" in target:
                raise ValueError("Nonliteral destination")
            path = directory / target
            if ".." in path.parts or any(char in str(path) for char in "$`*?[]~{}"):
                raise ValueError("Dynamic destination")
            paths.add(path.relative_to(workspace).as_posix())
            if len(paths) > 100:
                raise ValueError("Too many destinations")
    return tuple(sorted(paths))
