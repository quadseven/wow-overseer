// Lucifron's Dominate Mind (#2107): a raider charmed by a Flamewaker Protector
// turns hostile and PvP-flagged. under_test.inc holds the fork's
// AttackersValue::IsPossibleTarget (the candidate check behind the damage, tank
// and taunt target values) and PartyMemberToHeal::Check (the heal candidate
// check), pinned or patched. Prints key=1|0 per question.
#include <cstdio>

#include "standins.h"
#include "under_test.inc"

namespace
{
constexpr uint32 MOLTEN_CORE_MAP = 409;
constexpr uint32 NPC_FLAMEWAKER_PROTECTOR = 12119;

void Befriend(Unit& a, Unit& b)
{
    a.friendlyTo.insert(&b);
    b.friendlyTo.insert(&a);
}

void Print(char const* key, bool value) { std::printf("%s=%d\n", key, value ? 1 : 0); }
}  // namespace

int main()
{
    Group raid;
    raid.guid = {ObjectGuid::Group, 1};

    Player tank;
    tank.guid = {ObjectGuid::Player, 1};
    tank.role = Role::Tank;
    Player healer;
    healer.guid = {ObjectGuid::Player, 2};
    healer.role = Role::Healer;
    Player raider;
    raider.guid = {ObjectGuid::Player, 3};
    Player horde;
    horde.guid = {ObjectGuid::Player, 4};
    horde.team = TEAM_HORDE;

    AiObjectContext tankContext;
    PlayerbotAI tankAI;
    tankAI.bot = &tank;
    tankAI.aiObjectContext = &tankContext;
    tank.ai = &tankAI;

    for (Player* player : {&tank, &healer, &raider, &horde})
    {
        player->mapId = MOLTEN_CORE_MAP;
        player->inCombat = true;
        g_world[player->guid] = player;
    }
    raid.Add(&tank, 0);
    raid.Add(&healer, 0);
    raid.Add(&raider, 0);
    raid.mainTank = tank.guid;
    Befriend(tank, healer);
    Befriend(tank, raider);
    Befriend(healer, raider);

    Creature protector;
    protector.guid = {ObjectGuid::Creature, 1};
    protector.entry = NPC_FLAMEWAKER_PROTECTOR;
    protector.mapId = MOLTEN_CORE_MAP;
    protector.inCombat = true;
    protector.victim = &tank;
    protector.tappedBy.insert(&tank);

    PartyMemberToHeal heal(&healer);

    // Before the charm: a teammate, healed and never attacked.
    Print("before_attack", AttackersValue::IsPossibleTarget(&raider, &tank));
    Print("before_heal", heal.Check(&raider));

    // Dominate Mind: the charm swaps the faction and flags the raider for PvP.
    raider.charmed = true;
    raider.pvp = true;
    raider.friendlyTo.clear();
    tank.friendlyTo.erase(&raider);
    healer.friendlyTo.erase(&raider);
    Print("charmed_attack_by_tank", AttackersValue::IsPossibleTarget(&raider, &tank));
    Print("charmed_heal", heal.Check(&raider));

    // Controls the rule must leave alone.
    Print("protector_attack", AttackersValue::IsPossibleTarget(&protector, &tank));
    horde.pvp = true;
    horde.charmed = true;
    Print("charmed_enemy_attack", AttackersValue::IsPossibleTarget(&horde, &tank));

    // The charm breaks: a teammate again.
    raider.charmed = false;
    raider.pvp = false;
    Befriend(tank, raider);
    Befriend(healer, raider);
    Print("after_attack", AttackersValue::IsPossibleTarget(&raider, &tank));
    Print("after_heal", heal.Check(&raider));
    return 0;
}
