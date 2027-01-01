"""Build, patch and run C++ strategy tests against the pinned mod-playerbots fork.

The C++ tests under tests/playerbots_cpp/ compile real functions from the
pinned fork (UPSTREAM-PINS.env AC_MODULE_SHA), with or without a test copy
from patches/mod-playerbots/ applied, against small stand-ins for the game
core. A test run on the pin alone shows the behavior the patch is for is
missing; the same run on the patched tree shows the patch delivers it.

CI has no checkout of the fork, so the pinned source the tests need is
vendored in tests/fixtures/playerbots-pin/. MANIFEST maps each vendored file
to the line ranges it holds (None for the whole file). With PLAYERBOTS_SRC
set to a checkout of the pin, `python3 tests/playerbots_pin.py refresh`
rewrites the fixture, and test_mc_strategy_triggers.py checks it byte for
byte.
"""

import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/playerbots-pin"
CPP = ROOT / "tests/playerbots_cpp"
SERIES = ROOT / "patches/mod-playerbots"

# PlayerbotAI.cpp is about 7,000 lines. Only the regions the patches touch and
# the tests compile are vendored: HasAnyAuraOf to the CanCastSpell overload
# (the 0055 CastTankTaunt hunk), and HasAuraToDispel through canDispel (0054).
MANIFEST = {
    "src/Ai/Base/Value/AttackersValue.cpp": None,
    "src/Ai/Base/Value/PartyMemberToHeal.cpp": None,
    "src/Ai/Base/Value/PartyMemberToDispel.cpp": None,
    "src/Ai/Base/Value/PartyMemberValue.cpp": None,
    "src/Ai/Base/Trigger/CureTriggers.cpp": None,
    "src/Ai/Raid/MC/MCStrategy.cpp": None,
    "src/Ai/Raid/MC/MCTriggers.h": None,
    "src/Ai/Raid/MC/MCActions.h": None,
    "src/Bot/PlayerbotAI.cpp": [(3356, 3384), (4436, 4522)],
    # The guild chat series (0027 to 0030, #1642).
    "src/Util/BroadcastHelper.cpp": None,
    "src/Util/BroadcastHelper.h": None,
    "src/Bot/Cmd/ChatHelper.cpp": [(1, 30), (636, 665)],
    "src/PlayerbotAIConfig.cpp": [(310, 335)],
    "src/PlayerbotAIConfig.h": [(195, 215)],
    "src/Ai/Base/Actions/SayAction.cpp": [(1, 30), (245, 316)],
    "conf/playerbots.conf.dist": [(2620, 2660)],
}
EXCERPT_GAP = "// (pinned lines {start}-{end} are not vendored)\n"


class NoCompiler(Exception):
    """No C++ compiler: set CXX or install c++."""


def pinned_module_sha():
    text = (ROOT / "UPSTREAM-PINS.env").read_text(encoding="utf-8")
    return re.search(r"^AC_MODULE_SHA=([0-9a-f]{40})$", text, re.M).group(1)


def excerpt(text, ranges):
    """The vendored form of one pinned file: whole, or its ranges joined by gap lines."""
    if ranges is None:
        return text
    lines = text.splitlines(keepends=True)
    out = []
    previous_end = 0
    for start, end in ranges:
        if start > previous_end + 1:
            out.append(EXCERPT_GAP.format(start=previous_end + 1, end=start - 1))
        out.extend(lines[start - 1 : end])
        previous_end = end
    if previous_end < len(lines):
        out.append(EXCERPT_GAP.format(start=previous_end + 1, end=len(lines)))
    return "".join(out)


def pinned_text(source, path):
    """One file of the pinned commit in the checkout at source."""
    return subprocess.run(
        ["git", "-C", str(source), "show", pinned_module_sha() + ":" + path],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def refresh(source):
    for path, ranges in MANIFEST.items():
        target = FIXTURE / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(excerpt(pinned_text(source, path), ranges), encoding="utf-8")


def patch_path(prefix):
    (match,) = SERIES.glob(prefix + "-*.patch")
    return match


def pinned_tree(destination, patches=()):
    """Copy the fixture to destination and apply each (prefix, files) patch.

    files limits a patch to the paths the fixture holds: 0055 also edits files
    that earlier realm patches change first, and the tests do not compile them.
    """
    shutil.copytree(FIXTURE, destination, dirs_exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=destination, check=True)
    for prefix, files in patches:
        includes = [f"--include={path}" for path in files]
        done = subprocess.run(
            ["git", "apply", *includes, str(patch_path(prefix))],
            cwd=destination,
            capture_output=True,
            text=True,
        )
        if done.returncode != 0:
            raise AssertionError(f"patch {prefix} does not apply: {done.stderr}")
    return pathlib.Path(destination)


def function(source, signature):
    """The definition that starts at signature, through its closing brace.

    Raises LookupError when the source has no such definition. The pinned
    functions the tests compile hold no braces in strings or comments.
    """
    start = source.find(signature)
    if start < 0:
        raise LookupError(signature)
    line_start = source.rfind("\n", 0, start) + 1
    depth = 0
    for index in range(source.index("{", start), len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[line_start : index + 1] + "\n"
    raise AssertionError("unbalanced braces after " + signature)


def functions(source, signature):
    """Every definition starting with signature (overloads), in file order."""
    out = []
    offset = 0
    while (found := source.find(signature, offset)) >= 0:
        body = function(source[found:], signature)
        out.append(body)
        offset = found + len(body)
    if not out:
        raise LookupError(signature)
    return "".join(out)


def class_block(source, name):
    """A class declaration `class <name> ... };` from a header."""
    match = re.search(r"^class " + re.escape(name) + r"\b.*?^};\n", source, re.M | re.S)
    if not match:
        raise LookupError(name)
    return match.group(0)


def compiler():
    found = os.environ.get("CXX") or shutil.which("c++") or shutil.which("g++")
    if not found:
        raise NoCompiler("set CXX or install a C++ compiler")
    return found.split()


def compile_and_run(harness, units, defines=()):
    """Compile harness with the generated units, run it, return its key=value output.

    units maps a header name the harness includes to the C++ text written there.
    """
    with tempfile.TemporaryDirectory() as tmp:
        build = pathlib.Path(tmp)
        for name, text in units.items():
            (build / name).write_text(text, encoding="utf-8")
        binary = build / "harness"
        command = [
            *compiler(),
            "-std=c++17",
            "-Wall",
            *[f"-D{define}" for define in defines],
            "-I",
            str(build),
            "-I",
            str(CPP),
            "-o",
            str(binary),
            str(CPP / harness),
        ]
        built = subprocess.run(command, capture_output=True, text=True, timeout=240)
        if built.returncode != 0:
            raise AssertionError(f"{harness} does not compile:\n{built.stderr}")
        ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=30)
        if ran.returncode != 0:
            raise AssertionError(f"{harness} exited {ran.returncode}:\n{ran.stderr}")
    result = {}
    for line in ran.stdout.splitlines():
        key, _, value = line.partition("=")
        result[key] = value
    return result


if __name__ == "__main__":
    if sys.argv[1:] != ["refresh"] or not os.environ.get("PLAYERBOTS_SRC"):
        sys.exit(
            "usage: PLAYERBOTS_SRC=<fork checkout> python3 tests/playerbots_pin.py refresh"
        )
    refresh(os.environ["PLAYERBOTS_SRC"])
