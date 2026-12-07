"""Exercise the bridge watch tick with a refused command row."""

import ast
import asyncio
import functools
import logging
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import director

ROOT = Path(__file__).resolve().parents[1]


@functools.lru_cache
def tick():
    tree = ast.parse((ROOT / "bridge.py").read_text())
    cls = next(
        n
        for n in tree.body
        if isinstance(n, ast.ClassDef)
        and any(
            isinstance(x, ast.AsyncFunctionDef) and x.name == "_watch_once"
            for x in n.body
        )
    )
    method = next(
        n
        for n in cls.body
        if isinstance(n, ast.AsyncFunctionDef) and n.name == "_watch_once"
    )
    method.decorator_list = []
    code = compile(
        ast.Module(body=[method], type_ignores=[]), str(ROOT / "bridge.py"), "exec"
    )
    return code


class RefusedAttach(unittest.IsolatedAsyncioTestCase):
    async def test_active_family_and_run_rotate_on_watch_tick_clock(self):
        for order in ("family cave", "run 1"):
            with self.subTest(order=order):
                memory = director.Memory(
                    spec=order,
                    target="Tanky",
                    booted_at=90,
                    was_present=True,
                    view_held=True,
                    attached=director.View("Tanky", (389, 3), 100),
                    moves=[90 + i for i in range(director.APPEAR_BUDGET[0])],
                )
                row = {"spec": order, "set_by": "test", "ttl": 100}
                spots = [
                    director.Spot(n, 389, 3, 0, 0, 0, False, 0)
                    for n in (director.WATCHER_NAME, "Tanky", "Heal")
                ]
                world = {
                    "spots": spots,
                    "runs": [
                        director.Run(
                            1,
                            "Bonkers",
                            "ragefire",
                            "Tanky",
                            ("Tanky", "Heal"),
                            "inside",
                            1,
                        )
                    ],
                    "seats": [],
                    "heads": {"cave": "Tanky"},
                    "families": {"cave": ("Tanky", "Heal")},
                }
                commands = []

                def insert(lines, source, commands=commands):
                    commands.extend(lines)
                    return [len(commands)]

                env = {
                    "director": director,
                    "asyncio": asyncio,
                    "time": time,
                    "log": logging.getLogger(__name__),
                    "_read_watch": lambda row=row: row,
                    "_fetch_watch_world": lambda world=world: world,
                    "_fetch_command_rows": lambda ids: [
                        {"id": ids[0], "status": "done"}
                    ],
                    "_insert_watcher_lines": insert,
                    "_note_watch": lambda *args: None,
                }
                exec(tick(), env)

                async def direct(fn, *args):
                    return fn(*args)

                with (
                    patch("asyncio.to_thread", side_effect=direct),
                    patch.object(director, "ATTACH_MODE", True),
                    patch("time.time", return_value=100),
                ):
                    await env["_watch_once"](object(), memory)
                self.assertEqual(commands, [], order)
                with (
                    patch("asyncio.to_thread", side_effect=direct),
                    patch.object(director, "ATTACH_MODE", True),
                    patch("time.time", return_value=100 + director.SPECTATE_DWELL - 1),
                ):
                    await env["_watch_once"](object(), memory)
                self.assertNotIn("watch Heal", commands, order)
                commands.clear()
                with (
                    patch("asyncio.to_thread", side_effect=direct),
                    patch.object(director, "ATTACH_MODE", True),
                    patch("time.time", return_value=100 + director.SPECTATE_DWELL + 1),
                ):
                    await env["_watch_once"](object(), memory)
                self.assertEqual(commands, ["watch Heal"], order)
                with (
                    patch("asyncio.to_thread", side_effect=direct),
                    patch.object(director, "ATTACH_MODE", True),
                    patch(
                        "time.time", return_value=100 + 2 * director.SPECTATE_DWELL + 2
                    ),
                ):
                    await env["_watch_once"](object(), memory)
                self.assertEqual(commands, ["watch Heal", "watch Tanky"], order)

    async def test_off_order_reaches_release_after_a_refusal(self):
        memory = director.Memory(spec="character Tanky", target="Tanky", view_held=True)
        called = []

        class Bridge:
            async def _watch_rest(self, state):
                called.append(state)

        env = {
            "director": director,
            "asyncio": asyncio,
            "_read_watch": lambda: {"spec": "off", "ttl": 100},
        }
        exec(tick(), env)

        async def direct(fn, *args):
            return fn(*args)

        with patch("asyncio.to_thread", side_effect=direct):
            await env["_watch_once"](Bridge(), memory)
        self.assertEqual(called, [memory])
        self.assertEqual(
            director.retreat(
                director.Spot(director.WATCHER_NAME, 0, 0, 0, 0, 0, False, 0),
                now=100,
                attach=True,
                view_held=memory.view_held,
            ).commands,
            ("unwatch",),
        )

    async def test_command_row_refusal_is_rendered_then_advances_each_order_set(self):
        cases = (
            ("character Tanky", "Tanky", None),
            ("family cave", "Tanky", "Heal"),
            ("guild Bonkers", "Tanky", "Heal"),
            ("run 1", "Tanky", "Heal"),
            ("dungeon ragefire", "Tanky", "Heal"),
            ("bg", "Tanky", "Heal"),
            ("raid", "Tanky", "Heal"),
        )
        for order, first, second in cases:
            with self.subTest(order=order):
                memory = director.Memory(
                    spec=order,
                    target=first,
                    sent_ids=[7],
                    sent_at=90,
                    sent_action=director.ATTACH,
                    booted_at=90,
                    was_present=True,
                    attached=director.View(first, (489, 1), 90),
                    view_held=True,
                )
                notes, inserted = [], []
                row = {"spec": order, "set_by": "test", "ttl": 100}
                spots = [
                    director.Spot(n, 489, 1, 0, 0, 0, False, 0)
                    for n in (director.WATCHER_NAME, first, "Heal")
                ]
                run = director.Run(
                    1, "Bonkers", "ragefire", first, (first, "Heal"), "inside", 1
                )
                # Run orders need an instance; crowd orders need their own maps.
                if order.startswith(("guild", "run", "dungeon")):
                    spots = [
                        director.Spot(n, 389, 3, 0, 0, 0, False, 0)
                        for n in (director.WATCHER_NAME, first, "Heal")
                    ]
                if order == "raid":
                    spots = [
                        director.Spot(n, 409, 1, 0, 0, 0, False, 0)
                        for n in (director.WATCHER_NAME, first, "Heal")
                    ]
                world = {
                    "spots": spots,
                    "runs": [run],
                    "seats": [(first, "tank")],
                    "heads": {"cave": first},
                    "families": {"cave": (first, "Heal")},
                }

                def insert(commands, source, inserted=inserted):
                    inserted.extend(commands)
                    return [8]

                def note(spec, target, message, notes=notes):
                    notes.append(
                        {"spec": spec, "target": target, "note": message, "ttl": 100}
                    )

                env = {
                    "director": director,
                    "asyncio": asyncio,
                    "time": time,
                    "log": logging.getLogger(__name__),
                    "_read_watch": lambda row=row: row,
                    "_fetch_watch_world": lambda world=world: world,
                    "_fetch_command_rows": lambda ids: [
                        {"id": 7, "status": "error", "detail": "camera denied"}
                    ],
                    "_insert_watcher_lines": insert,
                    "_note_watch": note,
                }
                exec(tick(), env)

                async def direct(fn, *args):
                    return fn(*args)

                with (
                    patch("asyncio.to_thread", side_effect=direct),
                    patch.object(director, "ATTACH_MODE", True),
                ):
                    await env["_watch_once"](object(), memory)
                    state = director.spectate_state(notes[-1])
                    self.assertEqual(notes[-1]["spec"], order)
                    self.assertEqual(notes[-1]["target"], first)
                    self.assertEqual(state["state"], "refused")
                    self.assertIn("camera denied", state["reason"])
                    await env["_watch_once"](object(), memory)
                if second:
                    self.assertIn(f"watch {second}", inserted)
                else:
                    self.assertNotIn(f"watch {first}", inserted)


if __name__ == "__main__":
    unittest.main()
