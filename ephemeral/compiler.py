"""The seed compiler: a decree's `cast` and `arrange` become SQL.

Nothing here touches a database. It reads through a `Resolver`, resolves every
anchor and name (zero or several matches is INVALID), and returns a `SeedPlan`
of statements built by `sqlgen.Builder`, so every table and column is checked
against the schema and every statement has one of four fixed shapes against the
world's own character database. Running the plan is `guard.apply_plan`.

The seeded rows follow how the core stores these things; whether the core then
plays the scenario as intended is what the first end-to-end run shows, and a
precondition that fails makes that run INVALID rather than a pass.
"""

import re
from dataclasses import dataclass, field

from . import gamedata, lint
from .sqlgen import FARM_HOLD_NOTE, FARM_HOLD_SCOPE, Builder, NowPlus, SeedError

BACKPACK_SLOTS = range(23, 39)  # INVENTORY_SLOT_ITEM_START .. END
# The grey vendor junk `free_slots` fills with: the stack the bag-floor
# decrees already grant by this name. The seed reads its template row back
# and refuses it unless the world still calls it grey, priced and unlimited,
# so a template change makes a run INVALID rather than seeding a stack a
# vendor will not buy, or a unique the core would not keep twice.
FILLER_ITEM = "Tarnished Silver Necklace"
PLAYER_FLAG_GHOST = 0x10
SEVEN_DAYS = 7 * 24 * 3600
TEN_YEARS = 10 * 365 * 24 * 3600
GRAVEYARD_NEAREST = "nearest"
_QUEST_STATUS = {"incomplete": 3, "complete": 1}
_MAX_RAID = 40
# Cast selectors that resolve to several characters; every other `who` names one.
NAMED_CAST_EXCLUDES = ("family:", "guild:")


@dataclass
class Member:
    cast_index: int
    who: str
    guid: int
    name: str


@dataclass
class SeedPlan:
    statements: list = field(default_factory=list)
    variables: dict = field(default_factory=dict)
    members: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    def render(self):
        out = [f"-- {n}" for n in self.notes]
        out += [s.sql + ";" for s in self.statements]
        return "\n".join(out) + "\n"


class Compiler:
    def __init__(self, decree, resolver, schema, anchors):
        self.decree = decree
        self.r = resolver
        self.b = Builder(schema)
        self.anchors = anchors
        self.plan = SeedPlan()
        self.positions = {}  # guid -> (map, zone, x, y, z, o)
        self.instances = {}  # alias -> (id, map)
        self._group_guid = None
        self._item_guid = None
        self._freed = {}
        self._granted = {}
        self._item_guid_next = 0

    # -- resolution -------------------------------------------------------
    def members_of(self, who, cast_index=None):
        if who.startswith("family:"):
            rows = self.r.family(who.split(":", 1)[1])
            if not rows:
                raise SeedError(f"{who} resolves to no enabled roster member")
            pairs = [(g, n) for g, n, _ in rows]
        elif who.startswith("guild:"):
            pairs = [self._guild_member(who)]
        else:
            rows = self.r.characters(who)
            if len(rows) != 1:
                raise SeedError(
                    f"character {who!r} resolves to {len(rows)} rows, need exactly 1"
                )
            pairs = [tuple(rows[0])]
        return [Member(cast_index, who, g, n) for g, n in pairs]

    def _guild_member(self, who):
        _, guild, role = who.split(":", 2)
        skill = gamedata.SKILLS.get(gamedata.ROLE_SKILLS.get(role, ""))
        if skill is None:
            raise SeedError(
                f"{who}: role {role!r} is not a profession this compiler knows"
            )
        rows = self.r.guild_role(guild, skill)
        if not rows:
            raise SeedError(f"{who} resolves to no guild member with that skill")
        self.plan.notes.append(
            f"{who} resolved to {rows[0][1]} (best skill, then lowest guid)"
        )
        return tuple(rows[0])  # best skill first, then lowest guid: deterministic

    def one(self, rows, what):
        if len(rows) != 1:
            raise SeedError(f"{what} resolves to {len(rows)} rows, need exactly 1")
        return rows[0]

    def place(self, anchor, corpse=None, resolved_with=None):
        """An anchor to (map, zone, x, y, z, o)."""
        kind, val = next(iter(anchor.items()))
        if kind in ("creature", "gameobject"):
            fetch = (
                self.r.creature_spawns
                if kind == "creature"
                else self.r.gameobject_spawns
            )
            s = self.one(fetch(val), f"{kind} {val!r}")
            return (s["map"], s["zone"], s["x"], s["y"], s["z"], s["o"])
        if kind == "areatrigger":
            t = self.r.areatrigger(val)
            if t is None:
                raise SeedError(f"areatrigger {val} not found")
            return (t["map"], 0, t["x"], t["y"], t["z"], t["o"])
        if kind == "graveyard":
            return self._graveyard(val, corpse)
        if kind == "captured":
            return self._captured(val)
        if kind == "with":
            if resolved_with is None or val not in resolved_with:
                raise SeedError(
                    f"with: {val!r} names a cast member with no position of its own"
                )
            return resolved_with[val]
        raise SeedError(f"unknown anchor kind {kind!r}")

    def _captured(self, key):
        if not self.anchors.has(key):
            raise SeedError(f"captured anchor {key!r} is not in anchors.yaml")
        pos = self.anchors.position(key)
        if pos is None:
            raise SeedError(
                f"captured anchor {key!r} is pending: its position was never captured"
            )
        return pos

    def _graveyard(self, val, corpse):
        if val != GRAVEYARD_NEAREST:
            g = self.r.graveyard(val)
            if g is None:
                raise SeedError(f"graveyard {val} not found")
            return (g["map"], 0, g["x"], g["y"], g["z"], 0.0)
        if corpse is None:
            raise SeedError("graveyard: nearest needs a corpse position")
        cmap, _, cx, cy, _, _ = corpse
        yards = self.r.graveyards_on_map(cmap)
        if not yards:
            raise SeedError(f"no graveyard on map {cmap}")
        g = min(yards, key=lambda y: ((y["x"] - cx) ** 2 + (y["y"] - cy) ** 2, y["id"]))
        return (cmap, 0, g["x"], g["y"], g["z"], 0.0)

    # -- compile ----------------------------------------------------------
    def run(self):
        cast = self.decree["cast"]
        by_entry = self._resolve_cast(cast)
        self.plan.members = [m for ms in by_entry for m in ms]
        self._variables(by_entry)
        arrange = [
            next(iter(item.items())) for item in self.decree.get("arrange") or []
        ]
        for kind, spec in arrange:
            if kind == "instance":
                self._instance(spec, by_entry)
        for kind, spec in arrange:
            if kind == "creature":
                self._creature_dead(spec)
            elif kind == "raid_seats":
                self._raid_seats(spec, by_entry)
        self._cast_rows(cast, by_entry)
        # After the cast: a group's kind depends on where its members stand.
        for kind, spec in arrange:
            if kind == "group":
                self._group(spec, by_entry)
        self._roster_logins(cast, by_entry)
        self._farm_holds()
        return self.plan

    def _farm_holds(self):
        """Hold each roster family the decree sends out to farm.

        The template carries the family's own campaign queue. Its pass hearths
        the family to a town for its next dungeon within minutes of the start,
        so no farm trial could stand at a node. The hold stops the queue, the
        town errand and the head's class quest trip, and leaves the farm pass
        running (operatorhold.py). A control older than a word of its scope
        passes over it, so the errand's cause goes as well (_empty_mailboxes).
        """
        cast = self.decree["cast"]
        families = set()
        for act in self.decree.get("act") or []:
            order = act.get("roster") or {}
            who = str(order.get("who", ""))
            by_index = re.fullmatch(r"cast\[(\d+)\]", who)
            if by_index:
                who = cast[int(by_index.group(1))]["who"]
            job = str(order.get("job", "")).split(":", 1)[0]
            if job == "farm" and who.startswith("family:"):
                families.add(who.split(":", 1)[1].lower())
        for family in sorted(families):
            self.plan.statements.append(
                self.b.family_hold(family, FARM_HOLD_NOTE, FARM_HOLD_SCOPE)
            )
            self.plan.notes.append(
                f"family {family} is held from its campaign queue, council, activity, "
                "level route, town errand and class quest trip, so nothing but the "
                "farm order moves it"
            )
            self._empty_mailboxes(family)

    def _empty_mailboxes(self, family):
        """Delete the letters of one family, with the items in them.

        A letter that holds bought gear sends the whole family to a mailbox, on
        another continent, and the farm order never runs (#2466). That goes for
        the control as well, which then fails for the errand and not for what
        its ticket names. The world's own copy only, as in _free_backpack."""
        rows = [
            row for guid, _, _ in self.r.family(family) for row in self.r.mail(guid)
        ]
        letters = sorted({mail for mail, _ in rows})
        if not letters:
            return
        items = sorted({item for _, item in rows if item is not None})
        if items:
            self.plan.statements.append(
                self.b.delete("mail_items", {"item_guid": items})
            )
            self.plan.statements.append(self.b.delete("item_instance", {"guid": items}))
        self.plan.statements.append(self.b.delete("mail", {"id": letters}))
        self.plan.notes.append(
            f"family {family} starts with empty mailboxes: {len(letters)} letter(s) "
            f"and {len(items)} item(s) deleted"
        )

    def _roster_logins(self, cast, by_entry):
        """Put each named cast member who is off the roster on it, so it logs in.

        A proving world runs no random bots and its template takes the guild
        members out of the random-bot accounts, so a quester or a raid seat is
        logged in by nothing: only the module's headless roster logs anybody in,
        and it reads enabled `overseer_roster` rows. Submit names the same
        characters in `Overseer.HeadlessRoster` (`submit.named_cast`).
        """
        for entry, members in zip(cast, by_entry, strict=True):
            if entry["who"].startswith(NAMED_CAST_EXCLUDES):
                continue
            for m in members:
                enabled = self.r.roster_enabled(m.name)
                off_roster = entry.get("off_roster") is True
                if off_roster and enabled is not None:
                    raise SeedError(
                        f"{m.name} is on the roster in the template, so off_roster cannot hold"
                    )
                if off_roster:
                    self.plan.notes.append(
                        f"{m.name} is taken off the roster again once the cast is online, "
                        "before the first act: live it is on none"
                    )
                if enabled is None:
                    self.plan.statements.append(self.b.roster_login(m.name))
                    self.plan.notes.append(
                        f"{m.name} is not on the roster: added as a family of one so it logs in"
                    )
                    self.plan.statements.append(self.b.login_hold(m.name))
                    self.plan.notes.append(
                        f"{m.name} is held from the family passes (campaign queue, council, "
                        "activity, level route): live it is in no family"
                    )
                elif not enabled:
                    raise SeedError(
                        f"{m.name} has a disabled roster row, so the world never logs it in"
                    )

    def _resolve_cast(self, cast):
        by_entry = [self.members_of(entry["who"], i) for i, entry in enumerate(cast)]
        # A character named on its own overrides the same character inside a
        # family or guild entry: the specific entry beats the general one.
        general = ("family:", "guild:")
        named = {
            ms[0].name
            for ms, e in zip(by_entry, cast, strict=True)
            if not e["who"].startswith(general)
        }
        for i, entry in enumerate(cast):
            if entry["who"].startswith(general):
                by_entry[i] = [m for m in by_entry[i] if m.name not in named]
                if not by_entry[i]:
                    raise SeedError(
                        f"{entry['who']} has no member left once the named characters are taken out"
                    )
        seen = set()
        for m in (m for ms in by_entry for m in ms):
            if m.guid in seen:
                raise SeedError(f"{m.name} appears twice in the cast")
            seen.add(m.guid)
        return by_entry

    def _cast_rows(self, cast, by_entry):
        # Positions first (a `with` anchor reads another member's), then rows.
        resolved = {}
        scattered = {}
        for i, entry in enumerate(cast):
            s = entry["set"]
            if "at_each" in s:
                points = [self.place(anchor) for anchor in s["at_each"]]
                members = by_entry[i]
                if len(points) != len(members):
                    raise SeedError(
                        f"{len(points)} anchors for {len(members)} family members"
                    )
                locations = [(p[0], p[2], p[3], p[4]) for p in points]
                if len(set(locations)) != len(locations):
                    raise SeedError(
                        "at_each anchors must resolve to distinct positions"
                    )
                scattered[i] = points
            elif "at" in s and "with" not in s["at"]:
                corpse = self.place(s["corpse_at"]) if "corpse_at" in s else None
                resolved[entry["who"]] = self.place(s["at"], corpse)
        for i, entry in enumerate(cast):
            s = entry["set"]
            corpse = self.place(s["corpse_at"]) if "corpse_at" in s else None
            at = None
            if "at" in s:
                at = resolved.get(entry["who"]) or self.place(s["at"], corpse, resolved)
            home = (
                self.place(s["homebind"], None, resolved) if "homebind" in s else None
            )
            member_positions = scattered.get(i)
            if member_positions is None:
                member_positions = [at] * len(by_entry[i])
            for m, member_at in zip(by_entry[i], member_positions, strict=True):
                self._member(m, s, member_at, corpse, home)

    def _variables(self, by_entry):
        v = self.plan.variables
        v["cast"] = ", ".join(str(m.guid) for m in self.plan.members)
        for i, ms in enumerate(by_entry):
            v[f"cast{i}"] = ms[0].guid
        for m in self.plan.members:
            v[m.name] = m.guid
        for name, sid in gamedata.SKILLS.items():
            v[f"skill_{name.lower().replace(' ', '_')}"] = sid
        first = self.decree["cast"][0]["set"]
        info = self.r.character(by_entry[0][0].guid) or {}
        v["money_start"] = first.get("money", info.get("money", 0))
        for _name, spec in (first.get("skills") or {}).items():
            value = spec["value"] if isinstance(spec, dict) else spec
            mx = spec.get("max", value) if isinstance(spec, dict) else spec
            v.setdefault("seed_skill_value", value)
            v.setdefault("seed_skill_max", mx)

    def _instance(self, spec, by_entry):
        if spec["as"] in self.instances:
            raise SeedError(f"instance alias {spec['as']!r} is used twice")
        mp = gamedata.INSTANCE_MAPS[spec["map"]]
        iid = (
            max(self.r.max_instance_id(), *(i for i, _ in self.instances.values()), 0)
            + 1
        )
        self.instances[spec["as"]] = (iid, mp)
        self.plan.variables[spec["as"]] = iid
        self.plan.statements.append(
            self.b.insert(
                "instance",
                {"id": iid, "map": mp, "resettime": NowPlus(SEVEN_DAYS), "difficulty": 0,
                 "completedEncounters": 0, "data": ""},
            )
        )  # fmt: skip
        bound = [
            m
            for i, e in enumerate(self.decree["cast"])
            if e["who"] == spec.get("bind")
            for m in by_entry[i]
        ]
        for m in bound:
            self.plan.statements.append(
                self.b.insert(
                    "character_instance",
                    {"guid": m.guid, "instance": iid, "permanent": 1, "extended": 0},
                    replace=True,
                )
            )

    def _group(self, spec, by_entry):
        selectors = spec["members"]
        if isinstance(selectors, str):
            selectors = [selectors]
        members = [
            m
            for i, e in enumerate(self.decree["cast"])
            if e["who"] in selectors
            for m in by_entry[i]
        ]
        leader = [m for m in members if m.name == spec["leader"]]
        if len(leader) != 1:
            raise SeedError(
                f"group leader {spec['leader']!r} is not one of the members"
            )
        if len(members) > _MAX_RAID:
            raise SeedError("a group holds at most 40")
        # The plan is applied only once it is whole, so the database names the
        # same highest number for every group: read it once and count on.
        if self._group_guid is None:
            self._group_guid = self.r.max_group_guid()
        self._group_guid += 1
        gid = self._group_guid
        guids = [m.guid for m in members]
        # The core sends a character who logs in inside a raid without a raid
        # group back out, so a small group there is written as a raid too.
        in_raid = any(
            self.positions[guid][0] in gamedata.RAID_MAPS
            for guid in guids
            if guid in self.positions
        )
        s = self.plan.statements
        s.append(self.b.delete("group_member", {"memberGuid": guids}))
        s.append(
            self.b.insert(
                "groups",
                {"guid": gid, "leaderGuid": leader[0].guid, "lootMethod": 3, "looterGuid": 0, "lootThreshold": 2,
                 **{f"icon{n}": 0 for n in range(1, 9)}, "groupType": 2 if in_raid or len(members) > 5 else 0,
                 "difficulty": 0, "raidDifficulty": 0, "masterLooterGuid": 0},
            )
        )  # fmt: skip
        for n, m in enumerate(members):
            s.append(
                self.b.insert(
                    "group_member",
                    {
                        "guid": gid,
                        "memberGuid": m.guid,
                        "memberFlags": 0,
                        "subgroup": n // 5,
                        "roles": 0,
                    },
                )
            )
        self.plan.variables["group"] = gid

    def _raid_seats(self, spec, by_entry):
        members = {
            entry["who"]: resolved
            for entry, resolved in zip(self.decree["cast"], by_entry, strict=True)
        }
        seats = [
            (member.name, seat)
            for seat in spec["seats"]
            for member in members[seat["who"]]
        ]
        if not 1 <= len(seats) <= _MAX_RAID:
            raise SeedError(f"a raid lineup needs 1 to {_MAX_RAID} seats")
        if len({name for name, _ in seats}) != len(seats):
            raise SeedError("a character appears twice in the raid lineup")
        table = "overseer_raid_seat"
        scope = {"family": spec["family"], "keyword": spec["keyword"]}
        self.plan.statements.append(self.b.delete(table, scope))
        for index, (name, seat) in enumerate(seats):
            row = {**scope, "name": name, "subgroup": index // 5, "role": seat["role"]}
            # The module marks the lineup's off tanks from this word.
            if "duty" in seat:
                row["duty"] = seat["duty"]
            self.plan.statements.append(self.b.insert(table, row))

    def _creature_dead(self, spec):
        if spec["in"] not in self.instances:
            raise SeedError(
                f"creature {spec['name']!r}: instance alias {spec['in']!r} was not arranged"
            )
        iid, mp = self.instances[spec["in"]]
        spawns = [s for s in self.r.creature_spawns(spec["name"]) if s["map"] == mp]
        s = self.one(spawns, f"creature {spec['name']!r} in map {mp}")
        self.plan.statements.append(
            self.b.insert(
                "creature_respawn",
                {
                    "guid": s["guid"],
                    "respawnTime": NowPlus(TEN_YEARS),
                    "mapId": mp,
                    "instanceId": iid,
                },
                replace=True,
            )
        )

    def _instance_for(self, mp):
        ids = [iid for iid, m in self.instances.values() if m == mp]
        if len(ids) > 1:
            raise SeedError(
                f"several arranged instances of map {mp}; a position cannot pick one"
            )
        if ids:
            return ids[0]
        if mp in gamedata.INSTANCE_MAPS.values():
            raise SeedError(
                f"position is inside instance map {mp} but the decree arranges no instance of it"
            )
        return 0

    def _member(self, m, s, at, corpse, home):
        if at is not None:
            self.positions[m.guid] = at
        cols = self._character_columns(m, s, at)
        if cols:
            self.plan.statements.append(
                self.b.update("characters", cols, {"guid": m.guid})
            )
        if s.get("alive") is False and corpse is not None:
            self._corpse(m, corpse)
        self._skills_and_spells(m, s)
        self._free_backpack(m, s.get("free_backpack_slots"))
        self._items(m, s.get("items") or [])
        self._fill_to_free_slots(m, s.get("free_slots"))
        for quest, state in (s.get("quests") or {}).items():
            self._quest(m, quest, state)
        if home is not None:
            hmap, hzone, hx, hy, hz, _ = home
            row = {
                "guid": m.guid,
                "mapId": hmap,
                "zoneId": hzone,
                "posX": hx,
                "posY": hy,
                "posZ": hz,
            }
            self.plan.statements.append(
                self.b.insert("character_homebind", row, replace=True)
            )

    def _character_columns(self, m, s, at):
        cols = {}
        if "level" in s:
            cols.update(level=s["level"], xp=0)
        if "money" in s:
            cols["money"] = s["money"]
        if at is not None:
            mp, zone, x, y, z, o = at
            cols.update(
                map=mp, instance_id=self._instance_for(mp), position_x=x, position_y=y, position_z=z,
                orientation=o, taxi_path="", transguid=0,
            )  # fmt: skip
            if zone:
                cols["zone"] = zone
        cols.update(self._life_columns(m, s))
        return cols

    def _life_columns(self, m, s):
        flags = (self.r.character(m.guid) or {}).get("player_flags", 0)
        if s.get("alive") is False:
            return {"health": 0, "playerFlags": flags | PLAYER_FLAG_GHOST}
        if s.get("alive") is True or "health_pct" in s:
            maxhealth = self.r.maxhealth(m.guid)
            if maxhealth <= 0:
                raise SeedError(
                    f"{m.name} has no character_stats row, so health cannot be set"
                )
            health = max(1, maxhealth * s.get("health_pct", 100) // 100)
            return {
                "health": health,
                "playerFlags": flags & ~PLAYER_FLAG_GHOST,
                "death_expire_time": 0,
            }
        return {}

    def _corpse(self, m, corpse):
        cmap, _, cx, cy, cz, co = corpse
        st = self.plan.statements
        st.append(self.b.delete("corpse", {"guid": m.guid}))
        row = {
            "guid": m.guid, "posX": cx, "posY": cy, "posZ": cz, "orientation": co, "mapId": cmap,
            "phaseMask": 1, "displayId": 0, "itemCache": "", "bytes1": 0, "bytes2": 0, "guildId": 0,
            "flags": 0, "dynFlags": 0, "time": NowPlus(0), "corpseType": 1,
            "instanceId": self._instance_for(cmap),
        }  # fmt: skip
        st.append(self.b.insert("corpse", row))

    def _skills_and_spells(self, m, s):
        st = self.plan.statements
        b = self.b
        for name, spec in (s.get("skills") or {}).items():
            value = spec["value"] if isinstance(spec, dict) else spec
            mx = spec.get("max", value) if isinstance(spec, dict) else spec
            row = {
                "guid": m.guid,
                "skill": gamedata.SKILLS[name],
                "value": value,
                "max": mx,
            }
            st.append(b.insert("character_skills", row, replace=True))
        for spell in s.get("spells_add") or []:
            st.append(
                b.insert(
                    "character_spell",
                    {"guid": m.guid, "spell": spell, "specMask": 255},
                    replace=True,
                )
            )
        for spell in s.get("spells_remove") or []:
            st.append(b.delete("character_spell", {"guid": m.guid, "spell": spell}))

    def _free_backpack(self, m, want):
        """Delete items from the highest used backpack slots until `want` slots are free.

        The throwaway world's family carries full backpacks, so a grant (a reagent, a
        key) has no slot. The removed items are the ones in the world's own copy only.
        """
        if not want:
            return
        held = sorted(self.r.backpack_items(m.guid))
        room = len(BACKPACK_SLOTS) - len(held)
        for slot, item in reversed(held):
            if room >= want:
                break
            self.plan.statements.append(
                self.b.delete(
                    "character_inventory", {"guid": m.guid, "bag": 0, "slot": slot}
                )
            )
            self.plan.statements.append(self.b.delete("item_instance", {"guid": item}))
            self._freed.setdefault(m.guid, set()).add(slot)
            room += 1

    def _grant(self, m, row, count, bag, slot):
        """One new item stack in one inventory slot of the world's own copy."""
        if self._item_guid is None:
            self._item_guid = self.r.max_item_guid()
        self._item_guid += 1
        ig = self._item_guid
        self.plan.statements.append(
            self.b.insert(
                "item_instance",
                {"guid": ig, "itemEntry": row["entry"], "owner_guid": m.guid, "creatorGuid": 0, "giftCreatorGuid": 0,
                 "count": count, "duration": 0, "charges": "0 0 0 0 0 ", "flags": 0, "enchantments": "0 " * 36,
                 "randomPropertyId": 0, "durability": row["max_durability"], "playedTime": 0},
            )
        )  # fmt: skip
        self.plan.statements.append(
            self.b.insert(
                "character_inventory",
                {"guid": m.guid, "bag": bag, "slot": slot, "item": ig},
            )
        )

    def _items(self, m, items):
        if not items:
            return
        used = set(self.r.used_backpack_slots(m.guid)) - self._freed.get(m.guid, set())
        free = [slot for slot in BACKPACK_SLOTS if slot not in used]
        for it in items:
            rows = self.r.items(it["name"])
            row = self.one(rows, f"item {it['name']!r}")
            left = it.get("count", 1)
            stack = max(1, row["stackable"])
            while left > 0:
                if not free:
                    raise SeedError(
                        f"{m.name} has no free backpack slot for {it['name']!r}"
                    )
                n = min(left, stack)
                left -= n
                slot = free.pop(0)
                self._grant(m, row, n, 0, slot)
                self._granted.setdefault(m.guid, set()).add(slot)

    def _free_general_slots(self, m):
        """[(bag, slot)] empty, backpack first, then the worn general bags.

        The backpack read is the one `_items` uses, less the slots this seed
        freed and plus the ones its grants just took, so `free_slots` counts
        the state the world starts in rather than the copy it was read from.
        A worn bag's contents are slots 0..ContainerSlots-1 (vclient draws
        them at that index); a used slot outside that run, or a bag of no
        size, is a state this seed will not guess at.
        """
        used = set(self.r.used_backpack_slots(m.guid)) - self._freed.get(m.guid, set())
        used |= self._granted.get(m.guid, set())
        empty = [(0, slot) for slot in BACKPACK_SLOTS if slot not in used]
        for bag, size, taken in self.r.worn_general_bags(m.guid):
            if size <= 0 or not taken <= set(range(size)):
                raise SeedError(
                    f"{m.name} wears a general bag of {size} slots holding "
                    f"slots {sorted(taken)}, so its room cannot be read"
                )
            empty += [(bag, slot) for slot in range(size) if slot not in taken]
        return empty

    def _fill_to_free_slots(self, m, want):
        """Fill the general bags with grey vendor junk down to `want` free slots.

        The bag floor cannot be forced by freeing backpack slots: the copy a
        run seeds drifts with play, so a decree that assumes full bags starts
        INVALID. This runs after `free_backpack_slots` and `items`, so a
        named grant keeps the slot it was given and only the room left over
        is filled, one one-count stack per slot. It only ever fills: a count
        above the room the character has is refused, never reached by
        deleting what the copy carries.
        """
        if want is None:
            return
        empty = self._free_general_slots(m)
        if want > len(empty):
            raise SeedError(
                f"{m.name} has {len(empty)} free general slots after its grants, "
                f"so free_slots {want} cannot be reached by filling"
            )
        if want == len(empty):
            return
        row = self.one(self.r.items(FILLER_ITEM), f"item {FILLER_ITEM!r}")
        if (
            row.get("quality") != 0
            or (row.get("sell_price") or 0) <= 0
            or row.get("max_count")
        ):
            raise SeedError(
                f"{FILLER_ITEM!r} is not grey, vendor-priced and unlimited in "
                "this world, so it cannot fill a bag floor"
            )
        for bag, slot in empty[: len(empty) - want]:
            self._grant(m, row, 1, bag, slot)

    def _quest_id(self, quest):
        if isinstance(quest, int):
            return quest
        if str(quest).isdigit():  # a quoted number is an id, not a title
            return int(quest)
        return self.one(self.r.quests(str(quest)), f"quest {quest!r}")

    def _quest(self, m, quest, state):
        qid = self._quest_id(quest)
        key = {"guid": m.guid, "quest": qid}
        st = self.plan.statements
        # Clear both places a quest can live, so the requested state is the only one.
        st.append(self.b.delete("character_queststatus", key))
        st.append(self.b.delete("character_queststatus_rewarded", key))
        if state == "rewarded":
            st.append(
                self.b.insert(
                    "character_queststatus_rewarded", {**key, "active": 1}, replace=True
                )
            )
        else:
            row = {**key, "status": _QUEST_STATUS[state], "explored": 0, "timer": 0}
            st.append(self.b.insert("character_queststatus", row, replace=True))


def compile_seed(decree, resolver, schema, anchors):
    """Compile a decree dict into a SeedPlan. Raises SeedError (verdict INVALID).

    The decree is linted first, so a decree that lint refuses never seeds.
    """
    findings = [
        f for f in lint.lint_document(decree, anchors, schema) if f.level == "error"
    ]
    if findings:
        raise SeedError("decree does not lint: " + "; ".join(str(f) for f in findings))
    return Compiler(decree, resolver, schema, anchors).run()
