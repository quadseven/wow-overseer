/*
 * This file is part of the mod-playerbots module for AzerothCore. See AUTHORS file for Copyright
 * information; released under GNU GPL v2 license, redistribute/modify under version 2 of the License,
 * or (at your option) any later version.
 */

#ifndef PLAYERBOTS_MCACTIONS_H
#define PLAYERBOTS_MCACTIONS_H

#include "AttackAction.h"
#include "MovementActions.h"
#include "PlayerbotAI.h"
#include "Playerbots.h"
#include "RagnarosKnockback.h"
#include "RagnarosSons.h"
#include "RagnarosSpacing.h"
#include "RagnarosSubmerge.h"
#include "RagnarosWallSpot.h"

class McMoveFromGroupAction : public MovementAction
{
public:
    McMoveFromGroupAction(PlayerbotAI* botAI, std::string const name = "mc move from group")
        : MovementAction(botAI, name) {}
    bool Execute(Event event) override;
};

class McMoveFromBaronGeddonAction : public MovementAction
{
public:
    McMoveFromBaronGeddonAction(PlayerbotAI* botAI, std::string const name = "mc move from baron geddon")
        : MovementAction(botAI, name) {}
    bool Execute(Event event) override;
};

class McShazzrahMoveAwayAction : public MovementAction
{
public:
    McShazzrahMoveAwayAction(PlayerbotAI* botAI, std::string const name = "mc shazzrah move away")
        : MovementAction(botAI, name) {}
    bool Execute(Event event) override;
};

class McMoveFromLavaAction : public MovementAction
{
public:
    McMoveFromLavaAction(PlayerbotAI* botAI, std::string const name = "mc move from lava")
        : MovementAction(botAI, name) {}
    bool Execute(Event event) override;
};

class McGarrAssistTankAction : public AttackAction
{
public:
    McGarrAssistTankAction(PlayerbotAI* botAI) : AttackAction(botAI, "mc garr assist tank attack firesworn") {}
    bool Execute(Event event) override;

private:
    ObjectGuid heldFiresworn;
};

class McGolemaggBackOffAction : public MovementAction
{
public:
    McGolemaggBackOffAction(PlayerbotAI* botAI, std::string const name = "mc golemagg back off")
        : MovementAction(botAI, name) {}
    bool Execute(Event event) override;
};

class McGolemaggMarkBossAction : public Action
{
public:
    McGolemaggMarkBossAction(PlayerbotAI* botAI, std::string const name = "mc golemagg mark boss")
        : Action(botAI, name) {};
    bool Execute(Event event) override;
};

class McGolemaggTankAction : public AttackAction
{
public:
    McGolemaggTankAction(PlayerbotAI* botAI, std::string const name)
        : AttackAction(botAI, name) {}
protected:
    bool MoveUnitToPosition(Unit* target, Position const& tankPosition, float maxDistance, float stepDistance = 3.0f);
    bool FindCoreRagers(Unit*& coreRager1, Unit*& coreRager2) const;
};

class McGolemaggMainTankAttackGolemaggAction : public McGolemaggTankAction
{
public:
    McGolemaggMainTankAttackGolemaggAction(PlayerbotAI* botAI, std::string const name = "mc golemagg main tank attack golemagg")
        : McGolemaggTankAction(botAI, name) {};
    bool Execute(Event event) override;
};

class McGolemaggAssistTankAttackCoreRagerAction : public McGolemaggTankAction
{
public:
    McGolemaggAssistTankAttackCoreRagerAction(PlayerbotAI* botAI, std::string const name = "mc golemagg assist tank attack core rager")
        : McGolemaggTankAction(botAI, name) {};
    bool Execute(Event event) override;
};

class McGolemaggHealerPositionAction : public MovementAction
{
public:
    McGolemaggHealerPositionAction(PlayerbotAI* botAI, std::string const name = "mc golemagg healer position")
        : MovementAction(botAI, name) {}
    bool Execute(Event event) override;
};

class McCoreHoundMarkAction : public Action
{
public:
    McCoreHoundMarkAction(PlayerbotAI* botAI, std::string const name = "mc core hound mark")
        : Action(botAI, name) {};
    Unit* GetTarget() override;
    bool Execute(Event event) override;
};

// The tank's gap closer back onto Ragnaros after a knockback: Charge, Intercept or Feral Charge.
class McRagnarosTankReturnAction : public Action
{
public:
    McRagnarosTankReturnAction(PlayerbotAI* botAI, std::string const name = "mc ragnaros tank return")
        : Action(botAI, name) {}
    bool isUseful() override;
    bool Execute(Event event) override;

private:
    MoltenCoreHelpers::RagnarosCloser PickCloser(Unit* boss);
};

// A tank in melee range taunts Ragnaros off a victim who was thrown out of it.
class McRagnarosTankTakeOverAction : public Action
{
public:
    McRagnarosTankTakeOverAction(PlayerbotAI* botAI, std::string const name = "mc ragnaros tank take over")
        : Action(botAI, name) {}
    bool isUseful() override;
    bool Execute(Event event) override;

private:
    char const* TauntSpell(Unit* boss);
};

// A ranged bot or a healer steps off a Lava Burst vent, out of Ragnaros' melee reach and away from other raiders.
class McRagnarosRangedSpacingAction : public MovementAction
{
public:
    McRagnarosRangedSpacingAction(PlayerbotAI* botAI, std::string const name = "mc ragnaros ranged spacing")
        : MovementAction(botAI, name) {}
    bool Execute(Event event) override;

    // Fills the limits and the other raiders' spots for a ranged bot or a healer while Ragnaros is up. Returns false
    // for tanks and melee, who are never moved by the spacing, and while he is submerged.
    static bool ReadSpacing(Player* bot, Unit* boss, MoltenCoreHelpers::RagnarosRangedSpacing::Limits& limits,
                            std::vector<MoltenCoreHelpers::RagnarosPoint>& others);
};

// A tank picks up its share of the Sons of Flame while Ragnaros is submerged.
class McRagnarosSonsPickupAction : public AttackAction
{
public:
    McRagnarosSonsPickupAction(PlayerbotAI* botAI, std::string const name = "mc ragnaros sons pickup")
        : AttackAction(botAI, name) {}
    bool isUseful() override;
    bool Execute(Event event) override;

private:
    Unit* PickSon();
};

// While Ragnaros is submerged, a healer falls back to the ramp and a ranged mana user keeps out of the Sons' mana burn.
class McRagnarosSubmergeSpacingAction : public MovementAction
{
public:
    McRagnarosSubmergeSpacingAction(PlayerbotAI* botAI, std::string const name = "mc ragnaros submerge spacing")
        : MovementAction(botAI, name) {}
    bool Execute(Event event) override;

    // Fills the Sons' and the other raiders' spots while Ragnaros is submerged, and whether the bot heads for the
    // ramp. Returns false for tanks, melee and bots without mana, and while he is up.
    static bool ReadSubmerge(PlayerbotAI* botAI, Player* bot, Unit* boss, bool& toRamp,
                             std::vector<MoltenCoreHelpers::RagnarosPoint>& sons,
                             std::vector<MoltenCoreHelpers::RagnarosPoint>& others);
};

// The main tank stands with rock right behind it, so a knockback stops against the rock inside Ragnaros' melee range.
class McRagnarosWallSpotAction : public MovementAction
{
public:
    McRagnarosWallSpotAction(PlayerbotAI* botAI, std::string const name = "mc ragnaros wall spot")
        : MovementAction(botAI, name) {}
    bool isUseful() override;
    bool Execute(Event event) override;

private:
    // Probes the floor around Ragnaros once per encounter; he is rooted, so the answer does not change.
    bool FindSpot(Unit* boss);

    ObjectGuid _bossGuid;
    bool _found = false;
    float _spotX = 0.0f;
    float _spotY = 0.0f;
    float _spotZ = 0.0f;
};

#endif
