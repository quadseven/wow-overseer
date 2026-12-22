// Gehennas' Curse ahead of other raid curses (#2107). under_test.inc holds the
// fork's party cure trigger (PartyMemberNeedCureTrigger, CureTriggers.cpp), the
// "party member to dispel" value it reads (PartyMemberToDispel.cpp), the party
// walk behind it (PartyMemberValue::FindPartyMember and Check) and
// PlayerbotAI::HasAuraToDispel, pinned or patched. Prints the decurse target the
// trigger picks in each case, or none when the trigger is not active.
#include <cstdio>

#include "standins.h"
#include "under_test.inc"

namespace
{
constexpr uint32 MOLTEN_CORE_MAP = 409;

SpellInfo LucifronsCurse()
{
    SpellInfo info;
    info.Id = 19703;
    info.Dispel = DISPEL_CURSE;
    info.SpellName[0] = "Lucifron's Curse";
    return info;
}

SpellInfo GehennasCurse()
{
    SpellInfo info;
    info.Id = 19716;
    info.Dispel = DISPEL_CURSE;
    info.SpellName[0] = "Gehennas' Curse";
    return info;
}

struct Raid
{
    SpellInfo lucifron = LucifronsCurse();
    SpellInfo gehennas = GehennasCurse();
    Aura lucifronAura{&lucifron, 0};
    Aura gehennasAura{&gehennas, 0};
    AuraApplication lucifronApplied{&lucifronAura};
    AuraApplication gehennasApplied{&gehennasAura};

    Group group;
    Player mage;
    Player healer;
    Player tank;
    PlayerbotAI ai;
    AiObjectContext context;

    Raid()
    {
        mage.guid = {ObjectGuid::Player, 1};
        mage.cls = CLASS_MAGE;
        healer.guid = {ObjectGuid::Player, 2};
        healer.role = Role::Healer;
        tank.guid = {ObjectGuid::Player, 3};
        tank.role = Role::Tank;
        for (Player* player : {&mage, &healer, &tank})
        {
            player->mapId = MOLTEN_CORE_MAP;
            g_world[player->guid] = player;
            for (Player* other : {&mage, &healer, &tank})
                if (other != player)
                    player->friendlyTo.insert(other);
        }
        group.Add(&mage, 0);
        group.Add(&healer, 0);
        group.Add(&tank, 0);

        ai.bot = &mage;
        ai.aiObjectContext = &context;
        mage.ai = &ai;
        context.factory = [this](std::string const& name, std::string const& qualifier) -> UntypedValue*
        {
            if (name == "party member to dispel")
                return new PartyMemberToDispel(&ai, qualifier);
            return nullptr;
        };

        // The healer, walked first, carries Lucifron's Curse; the tank carries
        // Gehennas' Curse.
        healer.visibleAuras[0] = &lucifronApplied;
        tank.visibleAuras[0] = &gehennasApplied;
    }

    void Map(uint32 map)
    {
        for (Player* player : {&mage, &healer, &tank})
            player->mapId = map;
    }

    char const* Pick()
    {
        PartyMemberNeedCureTrigger trigger(&ai, "party member remove curse", DISPEL_CURSE);
        if (!trigger.IsActive())
            return "none";
        Unit* target = trigger.GetTarget();
        return target == &tank ? "tank" : target == &healer ? "healer" : target == &mage ? "mage" : "other";
    }
};
}  // namespace

int main()
{
    {
        Raid raid;
        std::printf("in_molten_core=%s\n", raid.Pick());
    }
    {
        Raid raid;
        raid.Map(0);
        std::printf("outside_molten_core=%s\n", raid.Pick());
    }
    {
        Raid raid;
        raid.tank.visibleAuras.clear();
        std::printf("no_gehennas_curse=%s\n", raid.Pick());
    }
    {
        Raid raid;
        raid.tank.alive = false;
        std::printf("gehennas_cursed_dead=%s\n", raid.Pick());
    }
    {
        Raid raid;
        raid.healer.visibleAuras.clear();
        raid.tank.visibleAuras.clear();
        std::printf("no_curse=%s\n", raid.Pick());
    }
    return 0;
}
