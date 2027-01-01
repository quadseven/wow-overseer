// The guild chat series (patches 0027 to 0030, #1642), compiled and run.
//
// under_test.inc holds the definitions test_broadcast_realism_patch.py takes
// from the fork's BroadcastHelper.cpp, ChatHelper.cpp and SayAction.cpp, with
// or without the patches, and BroadcastHelper.h is the fork's own header. The
// game core and the bot engine are the stand-ins below: each is only as wide
// as the code under test needs, and none of the behavior under test is here.
#include <algorithm>
#include <cctype>
#include <cstdint>
#include <cstdio>
#include <ctime>
#include <functional>
#include <list>
#include <map>
#include <mutex>
#include <sstream>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

using uint8 = std::uint8_t;
using int8 = std::int8_t;
using int32 = std::int32_t;
using uint16 = std::uint16_t;
using uint32 = std::uint32_t;
using uint64 = std::uint64_t;
using ObjectGuid = uint64;

// The debug lines a refused broadcast writes, counted.
static int g_debug_lines = 0;
#define LOG_DEBUG(...) (++g_debug_lines)

#include "BroadcastHelper.h"

// The clock the cooldown reads, in seconds.
static time_t g_time = 1000000;
static time_t test_time(time_t*) { return g_time; }
#define time(x) test_time(x)

// Every roll takes its lowest value: each chance passes, each pick is the first.
static uint32 urand(uint32 low, uint32) { return low; }

enum ReputationRank
{
    REP_HATED = 0,
    REP_HOSTILE = 1,
    REP_UNFRIENDLY = 2,
    REP_NEUTRAL = 3,
    REP_FRIENDLY = 4,
    REP_HONORED = 5,
    REP_REVERED = 6,
    REP_EXALTED = 7,
};
enum
{
    FACTION_FLAG_VISIBLE = 0x01
};
struct FactionEntry
{
    uint32 ID;
    char const* name[1];
};
struct FactionState
{
    uint32 ID;
    uint32 Flags;
    ReputationRank rank;
};
struct FactionStore
{
    std::map<uint32, FactionEntry> entries;
    FactionEntry const* LookupEntry(uint32 id) const
    {
        auto const found = entries.find(id);
        return found == entries.end() ? nullptr : &found->second;
    }
} sFactionStore;

class ReputationMgr
{
public:
    std::map<uint32, FactionState> states;
    std::map<uint32, FactionState> const& GetStateList() const { return states; }
    ReputationRank GetRank(FactionEntry const* entry) const
    {
        for (auto const& itr : states)
            if (itr.second.ID == entry->ID)
                return itr.second.rank;
        return REP_NEUTRAL;
    }
};

// The speaker carries no quest and no item: the toxic link lines need neither.
struct ItemTemplate
{
};
struct Quest
{
};
struct Item
{
    ItemTemplate const* GetTemplate() const { return nullptr; }
};
struct ObjectMgr
{
    Quest const* GetQuestTemplate(uint32) const { return nullptr; }
} g_objectMgr;
#define sObjectMgr (&g_objectMgr)
enum QuestStatus
{
    QUEST_STATUS_NONE = 0,
    QUEST_STATUS_INCOMPLETE = 3,
};
static uint16 const MAX_QUEST_LOG_SIZE = 25;

class Player
{
public:
    uint32 guildId = 0;
    ObjectGuid guid = 1;
    std::string name = "Speaker";
    ReputationMgr reputation;
    uint32 GetQuestSlotQuestId(uint16) const { return 0; }
    QuestStatus GetQuestStatus(uint32) const { return QUEST_STATUS_NONE; }
    uint32 GetGuildId() const { return guildId; }
    ObjectGuid GetGUID() const { return guid; }
    ReputationMgr& GetReputationMgr() { return reputation; }
    std::string GetName() const { return name; }
    uint8 getClass() const { return 2; }
    uint8 getRace() const { return 1; }
    uint32 GetLevel() const { return 70; }
};

class Group
{
public:
    bool raid = false;
    bool isRaidGroup() const { return raid; }
};

struct AreaTableEntry
{
};

class AiFactory
{
public:
    static int8 GetPlayerSpecTab(Player*) { return 0; }
    static std::map<uint8, uint32> GetPlayerSpecTabs(Player*)
    {
        return {{0, 31}, {1, 10}, {2, 0}};
    }
};

class ChatHelper
{
public:
    static std::map<uint8, std::string> classes;
    static std::map<uint8, std::map<uint8, std::string>> specs;
    static std::string const FormatClass(Player* player, int8 spec);
    static std::string const FormatClass(uint8) { return "paladin"; }
    static std::string FormatRace(uint8) { return "human"; }
    static std::string FormatItem(ItemTemplate const*) { return "item"; }
    static std::string FormatQuest(Quest const*) { return "quest"; }
};
std::map<uint8, std::string> ChatHelper::classes = {{2, "paladin"}};
std::map<uint8, std::map<uint8, std::string>> ChatHelper::specs = {{2, {{0, "holy"}}}};

struct Sent
{
    std::string channel;
    std::string text;
};
static std::vector<Sent> g_sent;

enum ChatChannelId
{
    GENERAL = 1,
    TRADE = 2,
    LOCAL_DEFENSE = 22,
    WORLD_DEFENSE = 23,
    GUILD_RECRUITMENT = 25,
    LOOKING_FOR_GROUP = 26,
};

class PlayerbotAI
{
public:
    Player* bot = nullptr;
    bool mayGuildChat = true;
    ChatHelper chatHelper;
    // Runs inside SayToGuild, before the line is out: a second caller for the
    // same speaker that arrives while the first is still sending.
    std::function<void()> whileSending;

    Player* GetBot() { return bot; }
    std::vector<Item*> GetInventoryAndEquippedItems() { return {}; }
    ChatHelper* GetChatHelper() { return &chatHelper; }
    AreaTableEntry const* GetCurrentArea() { return nullptr; }
    AreaTableEntry const* GetCurrentZone() { return nullptr; }
    static std::string GetLocalizedAreaName(AreaTableEntry const*) { return "area"; }
    bool SayToGuild(std::string const& message)
    {
        if (whileSending)
        {
            auto const hook = std::move(whileSending);
            whileSending = nullptr;
            hook();
        }
        if (!mayGuildChat || !bot->GetGuildId())
            return false;
        g_sent.push_back({"guild", message});
        return true;
    }
    bool SayToWorld(std::string const& message)
    {
        g_sent.push_back({"world", message});
        return true;
    }
    bool SayToChannel(std::string const& message, ChatChannelId)
    {
        g_sent.push_back({"channel", message});
        return true;
    }
};

struct Config
{
    bool EnableBroadcasts = true;
    std::string ToxicLinksPrefix = "gnomer";
    uint32 BroadcastGuildCooldownSeconds = 300;
    uint32 BroadcastChanceMaxValue = 30000;
    uint32 BroadcastToGuildGlobalChance = 30000;
    uint32 BroadcastToWorldGlobalChance = 30000;
    uint32 BroadcastToGeneralGlobalChance = 30000;
    uint32 BroadcastToTradeGlobalChance = 30000;
    uint32 BroadcastToLFGGlobalChance = 30000;
    uint32 BroadcastToLocalDefenseGlobalChance = 30000;
    uint32 BroadcastToWorldDefenseGlobalChance = 30000;
    uint32 BroadcastToGuildRecruitmentGlobalChance = 30000;
    uint32 BroadcastChanceGuildManagement = 30000;
    uint32 BroadcastChanceSuggestGrindReputation = 30000;
    uint32 BroadcastChanceSuggestSomething = 30000;
    uint32 BroadcastChanceSuggestSomethingToxic = 30000;
    uint32 BroadcastChanceSuggestToxicLinks = 30000;
} sPlayerbotAIConfig;

// The row each text name resolves to. A name with no row reads as itself
// followed by the faction and standing placeholders, so a scenario sees them.
static std::map<std::string, std::string> g_rows;
class PlayerbotTextMgr
{
public:
    static PlayerbotTextMgr& instance()
    {
        static PlayerbotTextMgr mgr;
        return mgr;
    }
    std::string GetBotText(std::string const& name, std::map<std::string, std::string> placeholders = {})
    {
        auto const row = g_rows.find(name);
        std::string text = row != g_rows.end() ? row->second : name + " %faction %rep_level";
        for (auto const& pair : placeholders)
        {
            size_t at = 0;
            while ((at = text.find(pair.first, at)) != std::string::npos)
            {
                text.replace(at, pair.first.size(), pair.second);
                at += pair.second.size();
            }
        }
        return text;
    }
};

#include "under_test.inc"

static std::string channels()
{
    std::string out;
    for (auto const& sent : g_sent)
        out += (out.empty() ? "" : ",") + sent.channel;
    return out.empty() ? "none" : out;
}

static void report(char const* key, std::string const& value) { printf("%s=%s\n", key, value.c_str()); }
static void report(char const* key, bool value) { report(key, std::string(value ? "1" : "0")); }

// What a reputation suggestion says, or "none", for a speaker with these rows.
static std::string suggestion(std::vector<FactionState> const& rows, std::vector<std::string> const& allowed)
{
    Player player;
    for (auto const& row : rows)
        player.reputation.states[row.ID] = row;
    PlayerbotAI ai;
    ai.bot = &player;
    g_sent.clear();
    BroadcastHelper::BroadcastSuggestGrindReputation(&ai, {"honored", "revered", "exalted"}, allowed, &player);
    return g_sent.empty() ? "none" : g_sent.front().text;
}

static void reputation()
{
    sFactionStore.entries = {{1, {1, {"Argent Dawn"}}}, {2, {2, {"Cenarion Circle"}}}, {3, {3, {"Booty Bay"}}}};
    std::vector<std::string> const allowed = {"Argent Dawn", "Cenarion Circle"};
    uint32 const seen = FACTION_FLAG_VISIBLE;
    report("rep_no_rows", suggestion({}, allowed));
    report("rep_all_exalted", suggestion({{1, seen, REP_EXALTED}, {2, seen, REP_EXALTED}}, allowed));
    report("rep_unseen", suggestion({{1, 0, REP_HONORED}}, allowed));
    report("rep_not_allowed", suggestion({{3, seen, REP_HONORED}}, allowed));
    report("rep_unknown_id", suggestion({{9, seen, REP_HONORED}}, allowed));
    report("rep_honored", suggestion({{1, seen, REP_EXALTED}, {2, seen, REP_HONORED}}, allowed));
    report("rep_hostile", suggestion({{1, seen, REP_HOSTILE}}, allowed));
}

typedef bool (*Suggest)(PlayerbotAI*, Player*);

// The channels a suggest broadcaster reaches with this row.
static std::string say_row(Suggest suggest, char const* name, std::string const& row, uint32 guildId)
{
    static ObjectGuid next = 100;
    Player player;
    player.guildId = guildId;
    player.guid = ++next;
    PlayerbotAI ai;
    ai.bot = &player;
    g_rows = {{name, row}};
    g_sent.clear();
    suggest(&ai, &player);
    g_rows.clear();
    return channels();
}

static void premises()
{
    Suggest const plain = &BroadcastHelper::BroadcastSuggestSomething;
    char const* const rows[] = {
        "%my_role is looking for guild.",
        "%my_role wants to join a good guild.",
        "any guilds willing to carry %my_role?",
        "any leveling guilds out there?",
    };
    char const* const keys[] = {"guilded_741", "guilded_743", "guilded_801", "guilded_816"};
    for (int i = 0; i < 4; ++i)
        report(keys[i], say_row(plain, "suggest_something", rows[i], 7));
    report("unguilded_741", say_row(plain, "suggest_something", rows[0], 0));
    report("guilded_other_row", say_row(plain, "suggest_something", "anyone up for a dungeon?", 7));
    report("guilded_capitals", say_row(plain, "suggest_something", "Any Leveling Guilds Out There?", 7));
    report("guilded_toxic", say_row(&BroadcastHelper::BroadcastSuggestSomethingToxic, "suggest_something_toxic", rows[0], 7));
    report("guilded_links", say_row(&BroadcastHelper::BroadcastSuggestToxicLinks, "suggest_toxic_links", rows[0], 7));
}

static void spec()
{
    Player player;
    report("spec", ChatHelper::FormatClass(&player, 0));
}

// One speaker in a guild, and the guild lines it lands.
struct Speaker
{
    Player player;
    PlayerbotAI ai;
    Speaker(ObjectGuid guid)
    {
        player.guid = guid;
        player.guildId = 7;
        ai.bot = &player;
    }
    bool guild()
    {
        return BroadcastHelper::BroadcastToChannelWithGlobalChance(&ai, "line", {{BroadcastHelper::TO_GUILD, 100}});
    }
};

static std::string guild_lines()
{
    return std::to_string(std::count_if(g_sent.begin(), g_sent.end(), [](Sent const& s) { return s.channel == "guild"; }));
}

static void cooldown()
{
    Speaker one(1), two(2);
    g_sent.clear();
    report("first", one.guild());
    g_time += 299;
    report("inside_window", one.guild());
    report("other_speaker", two.guild());
    g_time += 1;
    report("window_over", one.guild());

    Speaker held(3);
    held.guild();
    g_sent.clear();
    BroadcastHelper::BroadcastToChannelWithGlobalChance(
        &held.ai, "line", {{BroadcastHelper::TO_GUILD, 100}, {BroadcastHelper::TO_WORLD, 100}});
    report("held_line_goes_on", channels());

    Speaker mute(4);
    mute.ai.mayGuildChat = false;
    report("refused_send", mute.guild());
    mute.ai.mayGuildChat = true;
    report("after_refused_send", mute.guild());

    Speaker silent(7);
    silent.ai.mayGuildChat = false;
    g_debug_lines = 0;
    silent.guild();
    silent.guild();
    report("refusals_logged", std::to_string(g_debug_lines));
    silent.ai.mayGuildChat = true;
    silent.guild();
    g_time += 300;
    silent.ai.mayGuildChat = false;
    silent.guild();
    report("refusals_logged_after_a_sent_line", std::to_string(g_debug_lines));

    Speaker twice(5);
    g_sent.clear();
    twice.ai.whileSending = [&twice] { twice.guild(); };
    twice.guild();
    report("second_caller_mid_send", guild_lines());

    sPlayerbotAIConfig.BroadcastGuildCooldownSeconds = 0;
    Speaker open(6);
    g_sent.clear();
    open.guild();
    open.guild();
    report("window_zero", guild_lines());
    sPlayerbotAIConfig.BroadcastGuildCooldownSeconds = 300;
}

// Every other broadcast that reaches guild chat shares the speaker's window.
static void other_guild_broadcasts()
{
    Player other;
    other.name = "Member";

    Speaker promoter(20);
    g_sent.clear();
    BroadcastHelper::BroadcastGuildMemberPromotion(&promoter.ai, &promoter.player, &other);
    BroadcastHelper::BroadcastGuildMemberDemotion(&promoter.ai, &promoter.player, &other);
    report("promotion_then_demotion", guild_lines());

    Group group;
    for (bool raid : {false, true})
    {
        group.raid = raid;
        Speaker inviter(raid ? 22 : 21);
        g_sent.clear();
        inviter.guild();
        BroadcastHelper::BroadcastGuildGroupOrRaidInvite(&inviter.ai, &inviter.player, &other, &group);
        report(raid ? "line_then_raid_invite" : "line_then_group_invite", guild_lines());
    }

    Speaker replier(23);
    g_sent.clear();
    replier.guild();
    toxic_links_guild_reply(&replier.ai, &replier.player);
    report("line_then_toxic_reply", guild_lines());
}

// The cooldown map over a long run: many speakers come and go.
static void speakers(ObjectGuid from, int count)
{
    for (int i = 0; i < count; ++i)
        Speaker(from + i).guild();
}

static void cooldown_map()
{
    g_time += 1000;
    speakers(10000, 2000);
    g_time += 300;
    speakers(20000, 1);
    report("kept_after_all_passed", std::to_string(kept_speakers()));

    // Older windows pass while younger ones still run.
    g_time += 1000;
    speakers(30000, 600);
    g_time += 200;
    speakers(40000, 600);
    g_time += 100;
    speakers(50000, 1);
    report("kept_with_some_running", std::to_string(kept_speakers()));
    report("oldest_running_still_held", Speaker(40000).guild());
    report("newest_running_still_held", Speaker(40599).guild());

    // More running windows than the limit: every one of them stays.
    g_time += 1000;
    speakers(60000, 1500);
    report("kept_all_running", std::to_string(kept_speakers()));
    report("first_of_the_crowd_still_held", Speaker(60000).guild());

    sPlayerbotAIConfig.BroadcastGuildCooldownSeconds = 0;
    speakers(70000, 1);
    report("kept_with_window_zero", std::to_string(kept_speakers()));
    sPlayerbotAIConfig.BroadcastGuildCooldownSeconds = 300;
}

int main()
{
    reputation();
    premises();
    spec();
    cooldown();
    other_guild_broadcasts();
    cooldown_map();
    return 0;
}
