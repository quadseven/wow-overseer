/*
 * This file is part of the mod-playerbots module for AzerothCore. See AUTHORS file for Copyright
 * information; released under GNU GPL v2 license, redistribute/modify under version 2 of the License,
 * or (at your option) any later version.
 */

#ifndef PLAYERBOTS_MCTRIGGERS_H
#define PLAYERBOTS_MCTRIGGERS_H

#include "PlayerbotAI.h"
#include "Playerbots.h"
#include "RagnarosSpacing.h"
#include "RagnarosSubmerge.h"
#include "Trigger.h"

class McLivingBombDebuffTrigger : public Trigger
{
public:
    McLivingBombDebuffTrigger(PlayerbotAI* botAI) : Trigger(botAI, "mc living bomb debuff") {}
    bool IsActive() override;
};

class McBaronGeddonInfernoTrigger : public Trigger
{
public:
    McBaronGeddonInfernoTrigger(PlayerbotAI* botAI) : Trigger(botAI, "mc baron geddon inferno") {}
    bool IsActive() override;
};

class McShazzrahRangedTrigger : public Trigger
{
public:
    McShazzrahRangedTrigger(PlayerbotAI* botAI) : Trigger(botAI, "mc shazzrah ranged") {}
    bool IsActive() override;
};

class McGarrAssistTankTrigger : public Trigger
{
public:
    McGarrAssistTankTrigger(PlayerbotAI* botAI) : Trigger(botAI, "mc garr is assist tank") {}
    bool IsActive() override;
};

class McGolemaggMarkBossTrigger : public Trigger
{
public:
    McGolemaggMarkBossTrigger(PlayerbotAI* botAI) : Trigger(botAI, "mc golemagg mark boss") {}
    bool IsActive() override;
};

class McGolemaggIsMainTankTrigger : public Trigger
{
public:
    McGolemaggIsMainTankTrigger(PlayerbotAI* botAI) : Trigger(botAI, "mc golemagg is main tank") {}
    bool IsActive() override;
};

class McGolemaggIsAssistTankTrigger : public Trigger
{
public:
    McGolemaggIsAssistTankTrigger(PlayerbotAI* botAI) : Trigger(botAI, "mc golemagg is assist tank") {}
    bool IsActive() override;
};

class McGolemaggIsHealerTrigger : public Trigger
{
public:
    McGolemaggIsHealerTrigger(PlayerbotAI* botAI) : Trigger(botAI, "mc golemagg is healer") {}
    bool IsActive() override;
};

class McCoreHoundMarkTrigger : public Trigger
{
public:
    McCoreHoundMarkTrigger(PlayerbotAI* botAI) : Trigger(botAI, "mc core hound mark") {}
    bool IsActive() override;
};

// Standing/swimming in magma (knocked into a lava pool by Ragnaros' Wrath or an Eruption)
class McInLavaTrigger : public Trigger
{
public:
    McInLavaTrigger(PlayerbotAI* botAI) : Trigger(botAI, "mc in lava") {}
    bool IsActive() override;
};

// A tank thrown out of Ragnaros' melee range who can close the gap with Charge, Intercept or Feral Charge
class McRagnarosTankReturnTrigger : public Trigger
{
public:
    McRagnarosTankReturnTrigger(PlayerbotAI* botAI) : Trigger(botAI, "mc ragnaros tank return") {}
    bool IsActive() override;
};

// A tank in Ragnaros' melee range while his victim is outside it
class McRagnarosTankTakeOverTrigger : public Trigger
{
public:
    McRagnarosTankTakeOverTrigger(PlayerbotAI* botAI) : Trigger(botAI, "mc ragnaros tank take over") {}
    bool IsActive() override;
};

// A ranged bot or a healer on a Lava Burst vent, in Ragnaros' melee reach, out of range or crowded by a raider
class McRagnarosRangedSpacingTrigger : public Trigger
{
public:
    McRagnarosRangedSpacingTrigger(PlayerbotAI* botAI)
        : Trigger(botAI, "mc ragnaros ranged spacing", MoltenCoreHelpers::RAGNAROS_SPACING_CHECK_MS) {}
    bool IsActive() override;
};

// A tank while the Sons of Flame are up
class McRagnarosSonsPickupTrigger : public Trigger
{
public:
    McRagnarosSonsPickupTrigger(PlayerbotAI* botAI) : Trigger(botAI, "mc ragnaros sons pickup") {}
    bool IsActive() override;
};

// A healer off the ramp, or a healer or ranged mana user near a Son of Flame, while Ragnaros is submerged
class McRagnarosSubmergeSpacingTrigger : public Trigger
{
public:
    McRagnarosSubmergeSpacingTrigger(PlayerbotAI* botAI)
        : Trigger(botAI, "mc ragnaros submerge spacing", MoltenCoreHelpers::RAGNAROS_SUBMERGE_CHECK_MS) {}
    bool IsActive() override;
};

// The main tank holding Ragnaros in melee
class McRagnarosWallSpotTrigger : public Trigger
{
public:
    McRagnarosWallSpotTrigger(PlayerbotAI* botAI) : Trigger(botAI, "mc ragnaros wall spot") {}
    bool IsActive() override;
};

class McGolemaggMagmaSplashTrigger : public Trigger
{
public:
    McGolemaggMagmaSplashTrigger(PlayerbotAI* botAI) : Trigger(botAI, "mc golemagg magma splash") {}
    bool IsActive() override;
};

#endif
