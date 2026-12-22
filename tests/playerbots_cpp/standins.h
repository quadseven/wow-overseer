// Stand-ins for the game core and the playerbots engine, just wide enough to
// compile the pinned mod-playerbots functions the Molten Core strategy tests
// run (tests/playerbots_pin.py extracts them). Each stand-in keeps the name and
// signature the pinned code calls; its state is a plain field a scenario sets.
// None of the behavior under test lives here: it comes from the fork's code.
#ifndef PLAYERBOTS_STANDINS_H
#define PLAYERBOTS_STANDINS_H

#include <cctype>
#include <cstdarg>
#include <cstdint>
#include <cstdlib>
#include <functional>
#include <list>
#include <map>
#include <memory>
#include <set>
#include <string>
#include <vector>

using uint8 = std::uint8_t;
using int32 = std::int32_t;
using uint32 = std::uint32_t;
using uint64 = std::uint64_t;

// The test clock, in milliseconds, for getMSTime().
inline uint32 g_now = 0;
inline uint32 getMSTime() { return g_now; }
inline uint32 getMSTimeDiff(uint32 oldTime, uint32 newTime) { return newTime - oldTime; }

enum BotState
{
    BOT_STATE_COMBAT = 0,
    BOT_STATE_NON_COMBAT = 1,
};
enum TeamId
{
    TEAM_ALLIANCE = 0,
    TEAM_HORDE = 1,
};
enum Classes
{
    CLASS_WARRIOR = 1,
    CLASS_PALADIN = 2,
    CLASS_MAGE = 8,
    CLASS_DRUID = 11,
    CLASS_DEATH_KNIGHT = 6,
};
enum DispelType
{
    DISPEL_MAGIC = 1,
    DISPEL_CURSE = 2,
};
constexpr uint32 UNIT_FIELD_FLAGS = 0;
constexpr uint32 UNIT_FLAG_NON_ATTACKABLE = 0x2;
constexpr uint32 UNIT_FLAG_NON_ATTACKABLE_2 = 0x80;
constexpr uint32 UNIT_FLAG_IMMUNE_TO_PC = 0x100;
constexpr uint32 UNIT_FLAG_NOT_SELECTABLE = 0x2000000;
constexpr uint32 SPELL_SCHOOL_MASK_NORMAL = 0x1;
constexpr uint32 SPELL_SCHOOL_MASK_MAGIC = 0x7E;
constexpr uint32 CREATURE_TYPE_CRITTER = 8;
constexpr float ACTION_RAID = 90.0f;

struct ObjectGuid
{
    enum Kind : uint8
    {
        None,
        Player,
        Pet,
        Creature,
        Group,
    };
    Kind kind = None;
    uint64 counter = 0;

    bool IsEmpty() const { return kind == None; }
    bool IsPlayer() const { return kind == Player; }
    bool IsPet() const { return kind == Pet; }
    bool operator==(ObjectGuid const& other) const { return kind == other.kind && counter == other.counter; }
    bool operator!=(ObjectGuid const& other) const { return !(*this == other); }
    bool operator<(ObjectGuid const& other) const
    {
        return kind != other.kind ? kind < other.kind : counter < other.counter;
    }
    static ObjectGuid const Empty;
};
inline ObjectGuid const ObjectGuid::Empty{};
using GuidList = std::list<ObjectGuid>;

struct SpellInfo
{
    uint32 Id = 0;
    uint32 Dispel = 0;
    char const* SpellName[16] = {};
    bool positive = false;

    bool IsPositive() const { return positive; }
};

struct Aura
{
    SpellInfo const* info = nullptr;
    int32 duration = 0;

    bool IsPassive() const { return false; }
    bool IsRemoved() const { return false; }
    int32 GetDuration() const { return duration; }
    SpellInfo const* GetSpellInfo() const { return info; }
};

struct AuraApplication
{
    Aura* base = nullptr;

    Aura* GetBase() const { return base; }
};

class Unit;
class Player;
class Creature;
class PlayerbotAI;

struct ThreatMgr
{
    std::map<Unit const*, float> threat;

    float GetThreat(Unit const* unit) const
    {
        auto found = threat.find(unit);
        return found == threat.end() ? 0.0f : found->second;
    }
};

struct CharmInfo
{
    void SetIsCommandAttack(bool) {}
};

class Unit
{
public:
    using VisibleAuraMap = std::map<uint8, AuraApplication*>;
    using ControlSet = std::set<Unit*>;

    virtual ~Unit() = default;

    ObjectGuid guid;
    uint32 entry = 0;
    uint32 mapId = 0;
    uint32 instanceId = 0;
    uint32 zoneId = 0;
    uint32 areaId = 0;
    bool alive = true;
    bool visible = true;
    bool inWorld = true;
    bool inCombat = false;
    bool pvp = false;
    bool ffaPvp = false;
    bool charmed = false;
    uint32 unitFlags = 0;
    uint32 creatureType = 0;
    float x = 0.0f;
    std::set<Unit const*> friendlyTo;
    Unit* victim = nullptr;
    Player* owner = nullptr;
    VisibleAuraMap visibleAuras;
    ThreatMgr threatMgr;
    ControlSet m_Controlled;

    ObjectGuid GetGUID() const { return guid; }
    uint32 GetEntry() const { return entry; }
    uint32 GetMapId() const { return mapId; }
    uint32 GetInstanceId() const { return instanceId; }
    uint32 GetZoneId() const { return zoneId; }
    uint32 GetAreaId() const { return areaId; }
    bool IsAlive() const { return alive; }
    bool isDead() const { return !alive; }
    bool IsVisible() const { return visible; }
    bool IsInWorld() const { return inWorld; }
    bool IsInCombat() const { return inCombat; }
    bool IsPvP() const { return pvp; }
    bool IsFFAPvP() const { return ffaPvp; }
    bool IsCharmed() const { return charmed; }
    bool HasSpiritOfRedemptionAura() const { return false; }
    bool HasFlag(uint32, uint32 flags) const { return unitFlags & flags; }
    bool HasUnitFlag(uint32 flag) const { return unitFlags & flag; }
    bool IsImmunedToDamage(uint32) const { return false; }
    bool IsFriendlyTo(Unit const* other) const { return friendlyTo.count(other) != 0; }
    uint32 GetCreatureType() const { return creatureType; }
    bool IsPlayer() const { return guid.IsPlayer(); }
    Unit* GetVictim() const { return victim; }
    ThreatMgr& GetThreatMgr() { return threatMgr; }
    VisibleAuraMap const* GetVisibleAuras() const { return &visibleAuras; }
    float GetPositionX() const { return x; }
    float GetPositionY() const { return 0.0f; }
    float GetPositionZ() const { return 0.0f; }
    virtual Player* ToPlayer() { return nullptr; }
    virtual Creature* ToCreature() { return nullptr; }
    virtual Player* GetCharmerOrOwnerPlayerOrPlayerItself() { return owner; }
};

class Creature : public Unit
{
public:
    bool evading = false;
    bool lootRecipient = false;
    std::set<Unit const*> tappedBy;

    Creature* ToCreature() override { return this; }
    bool IsInEvadeMode() const { return evading; }
    bool hasLootRecipient() const { return lootRecipient; }
    bool isTappedBy(Unit const* unit) const { return tappedBy.count(unit) != 0; }
    bool IsInCombatWith(Unit const* unit) const { return victim == unit; }
    void AttackStop() { victim = nullptr; }
    CharmInfo* GetCharmInfo() { return nullptr; }
};

class Pet : public Creature
{
};

struct DuelInfo
{
    Player* Opponent = nullptr;
};

class Group;

class GroupReference
{
public:
    Player* source = nullptr;
    uint8 subGroup = 0;
    GroupReference* following = nullptr;

    Player* GetSource() const { return source; }
    uint8 getSubGroup() const { return subGroup; }
    GroupReference* next() const { return following; }
};

class Group
{
public:
    ObjectGuid guid;
    ObjectGuid mainTank;
    std::list<GroupReference> members;

    ObjectGuid GetGUID() const { return guid; }
    GroupReference* GetFirstMember() { return members.empty() ? nullptr : &members.front(); }
    void Add(Player* player, uint8 subGroup);
};

enum class Role
{
    Dps,
    Healer,
    Tank,
};

class Player : public Unit
{
public:
    uint8 cls = CLASS_WARRIOR;
    TeamId team = TEAM_ALLIANCE;
    Role role = Role::Dps;
    Group* group = nullptr;
    uint8 subGroup = 0;
    PlayerbotAI* ai = nullptr;
    DuelInfo* duel = nullptr;
    Pet* pet = nullptr;

    Player* ToPlayer() override { return this; }
    Player* GetCharmerOrOwnerPlayerOrPlayerItself() override { return this; }
    uint8 getClass() const { return cls; }
    // A charm swaps the faction, not the original team.
    TeamId GetTeamId(bool /*original*/ = false) const { return team; }
    Group* GetGroup() const { return group; }
    uint8 GetSubGroup() const { return subGroup; }
    Pet* GetPet() const { return pet; }
    bool IsGameMaster() const { return false; }
    bool CanSeeOrDetect(Unit const*) const { return true; }
    float GetDistance(Unit const* other) const { return other->x > x ? other->x - x : x - other->x; }
    float GetDistance2d(Unit const* other) const { return GetDistance(other); }
    bool IsWithinLOS(float, float, float) const { return true; }
    bool IsWithinLOSInMap(Unit const*) const { return true; }
};

inline void Group::Add(Player* player, uint8 subGroup)
{
    GroupReference ref;
    ref.source = player;
    ref.subGroup = subGroup;
    members.push_back(ref);
    GroupReference* previous = nullptr;
    for (GroupReference& each : members)
    {
        if (previous)
            previous->following = &each;
        previous = &each;
    }
    player->group = this;
    player->subGroup = subGroup;
}

// Every unit a scenario creates, for ObjectAccessor and PlayerbotAI::GetPlayer.
inline std::map<ObjectGuid, Unit*> g_world;

namespace ObjectAccessor
{
inline Unit* GetUnit(Unit const&, ObjectGuid guid)
{
    auto found = g_world.find(guid);
    return found == g_world.end() ? nullptr : found->second;
}
inline Player* GetPlayer(Unit const& near, ObjectGuid guid)
{
    Unit* unit = GetUnit(near, guid);
    return unit ? unit->ToPlayer() : nullptr;
}
}  // namespace ObjectAccessor

struct PlayerbotAIConfig
{
    float HealDistance = 38.5f;
    float SpellDistance = 28.5f;
    float SightDistance = 100.0f;
    uint32 DispelAuraDuration = 0;

    bool IsPvpProhibited(uint32, uint32) const { return false; }
};
inline PlayerbotAIConfig sPlayerbotAIConfig;

class UntypedValue
{
public:
    virtual ~UntypedValue() = default;
};

template <class T>
class Value : public UntypedValue
{
public:
    virtual T Get() = 0;
    virtual void Set(T value) = 0;
};

template <class T>
class ManualSetValue : public Value<T>
{
public:
    T value{};

    T Get() override { return value; }
    void Set(T next) override { value = next; }
};

// Values are made on first use: by factory when it knows the name, otherwise
// as a ManualSetValue. Calculated values recompute on every Get().
class AiObjectContext
{
public:
    std::map<std::string, std::unique_ptr<UntypedValue>> values;
    std::function<UntypedValue*(std::string const& name, std::string const& qualifier)> factory;

    template <class T>
    Value<T>* GetValue(std::string const& name, std::string const& qualifier = "")
    {
        std::unique_ptr<UntypedValue>& slot = values[name + "::" + qualifier];
        if (!slot)
        {
            UntypedValue* made = factory ? factory(name, qualifier) : nullptr;
            slot.reset(made ? made : new ManualSetValue<T>());
        }
        return dynamic_cast<Value<T>*>(slot.get());
    }

    template <class T>
    Value<T>* GetValue(std::string const& name, uint32 qualifier)
    {
        return GetValue<T>(name, std::to_string(qualifier));
    }
};

struct CastRecord
{
    std::string spell;
    Unit* target;
    uint32 at;
};

class PlayerbotAI
{
public:
    Player* bot = nullptr;
    Player* master = nullptr;
    AiObjectContext* aiObjectContext = nullptr;
    std::set<std::string> strategies;
    std::vector<std::string> dispel_whitelist;
    // Taunts: spell name to the time it is ready again.
    std::map<std::string, uint32> readyAt;
    std::vector<CastRecord> casts;

    Player* GetBot() { return bot; }
    Player* GetMaster() { return master; }
    AiObjectContext* GetAiObjectContext() { return aiObjectContext; }
    bool HasStrategy(std::string const& name, BotState) const { return strategies.count(name) != 0; }
    void ResetActionDuration() {}
    bool IsValidUnit(Unit const* unit) const { return unit != nullptr; }
    bool IsValidPlayer(Player const* player) const { return player != nullptr; }
    Player* GetPlayer(ObjectGuid guid) { return ObjectAccessor::GetPlayer(*bot, guid); }

    static bool IsHeal(Player* player) { return player->role == Role::Healer; }
    static bool IsTank(Player* player) { return player->role == Role::Tank; }
    static ObjectGuid GetMainTankGuid(Group* group) { return group->mainTank; }
    static bool IsMainTank(Player* player)
    {
        return player->GetGroup() && player->GetGroup()->mainTank == player->GetGUID();
    }

    bool CanCastSpell(std::string const& name, Unit* target)
    {
        auto ready = readyAt.find(name);
        return target && (ready == readyAt.end() || ready->second <= g_now);
    }

    // A taunt makes the caster the target's victim and starts its cooldown.
    bool CastSpell(std::string const& name, Unit* target)
    {
        casts.push_back({name, target, g_now});
        target->victim = bot;
        readyAt[name] = g_now + 8000;
        return true;
    }

    // Defined by the pinned or patched PlayerbotAI.cpp the test compiles.
    bool HasAuraToDispel(Unit* player, uint32 dispelType);
    bool HasAuraToDispel(Unit* player, uint32 dispelType, uint32 requiredSpellId);
    bool canDispel(SpellInfo const* spellInfo, uint32 dispelType);
    bool CastTankTaunt(Unit* target);
};

#define GET_PLAYERBOT_AI(player) ((player) ? (player)->ai : nullptr)

class PlayerbotAIAware
{
public:
    explicit PlayerbotAIAware(PlayerbotAI* botAI) : botAI(botAI) {}

protected:
    PlayerbotAI* botAI;
};

class FindPlayerPredicate
{
public:
    virtual ~FindPlayerPredicate() = default;
    virtual bool Check(Unit* unit) = 0;
};

class Event
{
};

class Trigger
{
public:
    Trigger(PlayerbotAI* botAI, std::string const name)
        : botAI(botAI), bot(botAI->GetBot()), context(botAI->GetAiObjectContext()), name(name)
    {
    }
    virtual ~Trigger() = default;
    virtual bool IsActive() = 0;
    virtual Value<Unit*>* GetTargetValue() { return nullptr; }
    Unit* GetTarget() { return GetTargetValue()->Get(); }
    std::string const& getName() const { return name; }

protected:
    PlayerbotAI* botAI;
    Player* bot;
    AiObjectContext* context;
    std::string name;
};

class Action
{
public:
    Action(PlayerbotAI* botAI, std::string const name) : botAI(botAI), name(name) {}
    virtual ~Action() = default;
    virtual bool Execute(Event event) = 0;
    std::string const& getName() const { return name; }

protected:
    PlayerbotAI* botAI;
    std::string name;
};

struct NextAction
{
    std::string name;
    float relevance;

    NextAction(std::string const name, float relevance) : name(name), relevance(relevance) {}
};

struct TriggerNode
{
    std::string name;
    std::vector<NextAction> actions;

    TriggerNode(std::string const name, std::vector<NextAction> actions) : name(name), actions(actions) {}
};

class RaidMcStrategy
{
public:
    void InitTriggers(std::vector<TriggerNode*>& triggers);
};

class AttackersValue
{
public:
    static bool IsPossibleTarget(Unit* attacker, Player* bot, float range = sPlayerbotAIConfig.SightDistance);
};

class PartyMemberValue : public Value<Unit*>, public PlayerbotAIAware
{
public:
    explicit PartyMemberValue(PlayerbotAI* botAI) : PlayerbotAIAware(botAI), bot(botAI->GetBot()) {}

    Unit* Get() override { return Calculate(); }
    void Set(Unit*) override {}
    virtual Unit* Calculate() = 0;

protected:
    Player* GetMaster() { return botAI->GetMaster(); }
    Unit* FindPartyMember(std::vector<Player*>* party, FindPlayerPredicate& predicate);
    Unit* FindPartyMember(FindPlayerPredicate& predicate, bool ignoreOutOfGroup = false);
    virtual bool Check(Unit* player);

    Player* bot;
};

class PartyMemberToDispel : public PartyMemberValue
{
public:
    PartyMemberToDispel(PlayerbotAI* botAI, std::string const qualifier)
        : PartyMemberValue(botAI), qualifier(qualifier)
    {
    }
    Unit* Calculate() override;

protected:
    std::string qualifier;
};

class PartyMemberToHeal
{
public:
    explicit PartyMemberToHeal(Player* bot) : bot(bot) {}
    bool Check(Unit* player);

private:
    Player* bot;
};

class NeedCureTrigger : public Trigger
{
public:
    NeedCureTrigger(PlayerbotAI* botAI, std::string const spell, uint32 dispelType)
        : Trigger(botAI, spell), dispelType(dispelType)
    {
    }

protected:
    uint32 dispelType;
};

class PartyMemberNeedCureTrigger : public NeedCureTrigger
{
public:
    PartyMemberNeedCureTrigger(PlayerbotAI* botAI, std::string const spell, uint32 dispelType)
        : NeedCureTrigger(botAI, spell, dispelType)
    {
    }
    Value<Unit*>* GetTargetValue() override;
    bool IsActive() override;
};

struct SpellCastTargets
{
    Unit* unitTarget = nullptr;

    Unit* GetUnitTarget() const { return unitTarget; }
};

class Spell
{
public:
    SpellCastTargets m_targets;
};

class AllSpellScript;
inline std::vector<AllSpellScript*> g_spellScripts;

class AllSpellScript
{
public:
    explicit AllSpellScript(char const*) { g_spellScripts.push_back(this); }
    virtual ~AllSpellScript() = default;
    virtual void OnSpellCast(Spell*, Unit*, SpellInfo const*, bool) {}
};

#endif
