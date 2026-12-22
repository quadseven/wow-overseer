// Shazzrah's Gate re-taunt (#2107). Shazzrah blinks to a raider and switches
// his threat to them; the main tank must taunt him back within 3 seconds.
// under_test.inc holds the fork's RaidMcStrategy::InitTriggers and, once patched,
// PlayerbotAI::CastTankTaunt. With HAVE_MC_SCRIPTS the patch's MCScripts.cpp (the
// Gate listener, the "mc shazzrah gate" trigger and the "mc shazzrah retake"
// action) is compiled too. Each 100 ms tick runs the actions of every active
// strategy trigger the harness knows. Prints the delay in ms from each Gate to
// the tank's taunt on Shazzrah, or -1 when no taunt lands.
#include <cstdio>

#include "standins.h"
#include "under_test.inc"
#ifdef HAVE_MC_SCRIPTS
#include "MCScripts.cpp"
#endif

namespace
{
constexpr uint32 MAP_MOLTEN_CORE = 409;
constexpr uint32 ENTRY_SHAZZRAH = 12264;
constexpr uint32 GATE_SPELL_ID = 23139;
constexpr uint32 TICK_MS = 100;

struct Pull
{
    Group group;
    Player tank;
    Player mage;
    Creature shazzrah;
    PlayerbotAI ai;
    AiObjectContext context;
    std::vector<TriggerNode*> nodes;
    std::vector<std::unique_ptr<Trigger>> triggers;
    std::vector<std::unique_ptr<Action>> actions;

    Pull()
    {
        group.guid = {ObjectGuid::Group, 1};
        tank.guid = {ObjectGuid::Player, 1};
        tank.role = Role::Tank;
        tank.cls = CLASS_WARRIOR;
        mage.guid = {ObjectGuid::Player, 2};
        mage.cls = CLASS_MAGE;
        shazzrah.guid = {ObjectGuid::Creature, 1};
        shazzrah.entry = ENTRY_SHAZZRAH;
        for (Unit* unit : {static_cast<Unit*>(&tank), static_cast<Unit*>(&mage), static_cast<Unit*>(&shazzrah)})
        {
            unit->mapId = MAP_MOLTEN_CORE;
            unit->instanceId = 7;
            unit->inCombat = true;
            g_world[unit->guid] = unit;
        }
        group.Add(&tank, 0);
        group.Add(&mage, 0);
        group.mainTank = tank.guid;
        shazzrah.victim = &tank;

        ai.bot = &tank;
        ai.aiObjectContext = &context;
        ai.strategies.insert("moltencore");
        tank.ai = &ai;

        RaidMcStrategy strategy;
        strategy.InitTriggers(nodes);
#ifdef HAVE_MC_SCRIPTS
        triggers.emplace_back(new McShazzrahGateTrigger(&ai));
        actions.emplace_back(new McShazzrahRetakeAction(&ai));
#endif
    }

    ~Pull()
    {
        for (TriggerNode* node : nodes)
            delete node;
        g_spellScripts.clear();
    }

    // The nested Gate spell, cast by the raider Shazzrah picked onto Shazzrah;
    // the outer spell then hands Shazzrah's threat to that raider.
    void Gate(Player& selected)
    {
        Spell spell;
        spell.m_targets.unitTarget = &shazzrah;
        SpellInfo gate;
        gate.Id = GATE_SPELL_ID;
        for (AllSpellScript* script : g_spellScripts)
            script->OnSpellCast(&spell, &selected, &gate, false);
        shazzrah.victim = &selected;
    }

    void Tick()
    {
        for (TriggerNode* node : nodes)
            for (std::unique_ptr<Trigger>& trigger : triggers)
                if (trigger->getName() == node->name && trigger->IsActive())
                    for (NextAction const& next : node->actions)
                        for (std::unique_ptr<Action>& action : actions)
                            if (action->getName() == next.name)
                                action->Execute(Event());
    }

    // Runs from the Gate for `span` ms; the delay to the first taunt on Shazzrah.
    long TauntDelay(uint32 span)
    {
        uint32 const gateAt = g_now;
        std::size_t const before = ai.casts.size();
        for (uint32 end = g_now + span; g_now < end;)
        {
            g_now += TICK_MS;
            Tick();
        }
        for (std::size_t i = before; i < ai.casts.size(); ++i)
            if (ai.casts[i].spell == "taunt" && ai.casts[i].target == &shazzrah)
                return static_cast<long>(ai.casts[i].at - gateAt);
        return -1;
    }
};

void Run(char const* key, uint32 tauntReadyAfter, bool mainTank)
{
    g_now = 10000;
    Pull pull;
#ifdef HAVE_MC_SCRIPTS
    AddSC_MoltenCoreBotScripts();
#endif
    if (!mainTank)
        pull.group.mainTank = ObjectGuid::Empty;
    pull.ai.readyAt["taunt"] = g_now + tauntReadyAfter;
    pull.Gate(pull.mage);
    std::printf("%s=%ld\n", key, pull.TauntDelay(6000));
}
}  // namespace

int main()
{
    Run("gate", 0, true);
    Run("taunt_ready_at_2500", 2500, true);
    Run("taunt_ready_at_3500", 3500, true);
    Run("not_main_tank", 0, false);

    // Each Gate: a second one 30 seconds into the same pull.
    g_now = 10000;
    Pull pull;
#ifdef HAVE_MC_SCRIPTS
    AddSC_MoltenCoreBotScripts();
#endif
    pull.Gate(pull.mage);
    std::printf("first_gate=%ld\n", pull.TauntDelay(30000));
    pull.Gate(pull.mage);
    std::printf("second_gate=%ld\n", pull.TauntDelay(6000));
    return 0;
}
