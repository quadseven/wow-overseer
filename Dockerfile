# wow-overseer bridge: Discord <-> overseer_command / overseer_snapshot.
#
# Extracted 2026-09-18 from quadseven/infra (production/docker/wow-overseer/
# + production/scripts/wow-overseer/), history preserved via `git filter-repo`.
# infra built this image itself, inside its own cluster, via a k8s buildkit
# Job whose context arrived split across three ConfigMaps (a 1MiB-per-object
# limit that does not exist here) - hence the old Dockerfile COPYing from a
# synthetic `_shared/` directory. This build is a plain `docker build .`
# against this repo's own tree (build.yml, GitHub-hosted runner), so that
# indirection is gone.
#
# Runtime modules and data are copied explicitly. tests/test_image_closure.py
# checks the transitive imports of bridge.py and map_server.py against this
# list, then imports every shipped module and opens every shipped data file.
# Tests, module sources and patches stay outside the image; the scheduled
# watcher and its dependency are copied separately below.
FROM python:3.12-slim

RUN pip install --no-cache-dir discord.py==2.4.0 PyMySQL==1.1.1

# The frame decoder a new clip's poster is cut with (clipcutter.write_poster).
# Without it every upload still lands, with no poster; with it the shelf card
# shows the moment instead of a bare Play button.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY core.py bridge.py voice.py transform.py world_data.py \
     map_core.py map_server.py events.py \
     panel.py family.py families.py goals.py individual.py protect.py fanout.py chat.py \
     kin.py keep.py cast.py bonds.py council.py family_value.py persona.py \
     bonkers.py retire.py crosshold.py retrygate.py boatqueue.py strayfollow.py memberloop.py guildgather.py lowrung.py\
     quests.py overhear.py questbook.py questuntaken.py seatquests.py questcatalogue.py questworld.py questledger.py questtickets.py similar_issues.py corpstickets.py \
     questshare.py bankerloop.py questers.py travel.py stream.py frames.py clientstate.py \
     professions.py craft.py craft_supply.py alchbrew.py auction.py gearup.py weaponskill.py jobs.py jobwalks.py trainjob.py \
     craft_rhythm.py \
     skillgoal.py gatheraim.py gatherband.py farmassign.py farmjob.py \
     flightlearn.py \
     followhold.py restartnotice.py \
     learnaim.py reagentplan.py recipebook.py recipemanual.py \
     craftpleas.py materials.py \
     gear.py gearorigin.py itemsource.py handover.py whiteweapon.py \
     armory.py wayout.py wealth.py questlog.py modelviewer.py \
     relay.py digest.py \
     achievements.py recap.py agenda.py eye.py decree.py talkorder.py priorities.py operatorhold.py meter.py zone_danger.py \
     dungeonplan.py dungeonpath.py raidgoals.py raidcraft.py raidprep.py raidlineup.py mcencounters.py raidgear.py raidfloor.py raidroles.py raidteams.py tankaudit.py teamsync.py attunestep.py flightseat.py raidready.py roadtoragnaros.py raidrun.py spirerun.py raidsupply.py readcache.py readtimeout.py passwatch.py \
     dungeonprogression.py dungeonquests.py hydraxian.py \
     guildcraft.py guildcover.py tradespec.py tradeturn.py guildbank.py guildshare.py guildroute.py orders.py strategyhold.py strategymend.py guildpost.py guildwork.py workorders.py workorderstore.py guildfund.py classtrain.py healerrespec.py classcasts.py racespells.py taughtspells.py purse.py vendorsale.py bankbags.py natural.py guildcorps.py guildjobs.py familytools.py freeorders.py seatbags.py guildtrades.py guineapig.py guildlevel.py classkept.py classquest.py steps.py classask.py classparty.py classuse.py classhunt.py guildrun.py guildfacts.py guildpug.py guildranks.py familyseat.py familyclass.py headtrip.py classwindow.py familycarry.py seatmeter.py guildsocial.py guildsaid.py deathask.py deathparty.py crafters.py recruit.py interview.py clipledger.py clipcutter.py clipserve.py eventclips.py \
     bag_pressure.py lootpolicy.py bag_upgrade.py bag_economy.py bag_market.py guildbags.py disposition.py bagfate.py tidy.py \
     lockbox.py clearance.py \
     item_plan.py itemplan.py itemplan_shadow.py itemplan_data.py itemplan_reads.py itemplan_vendor.py itemplan_disenchant.py itemplan_route.py enchantfor.py fireoutfit.py firegift.py \
     jev.py jev_items.py jev_choices.py jev_recovery.py jev_activity.py jev_keep.py jev_openai.py jevview.py \
     lootcouncil.py statweights.py \
     bank.py bankportal.py bankpolicy.py boundgear.py cardsale.py guildledger.py setswap.py bankforecast.py housedemand.py \
     mailrun.py mountbuy.py holdings.py hunterpet.py \
     realm.py realmread.py basepath.py appbuild.py deployinfo.py fixproof.py fixpass.py passrecord.py realmmaint.py watchwall.py nowstatus.py realmnav.py classic.py \
     needs.py partystatus.py partyvoice.py lootcard.py lootstory.py epicjourney.py towntrip.py \
     townerrand.py deathcells.py profloop.py holdclock.py production.py townslot.py claims.py tradechoice.py \
     hearthcast.py hearthcast_data.py strandhearth.py raidhearth.py \
     enroll.py \
     tabard.py crossing.py \
     vendor_stall.py \
     campaignqueue.py dungeonpace.py dungeonstall.py errandgate.py standin.py speakgate.py \
     campaignhandoff.py campaignplan.py dungeonladder.py director.py levelroute.py \
     preraid.py preraidcatalog.py fireplan.py recipehunt.py flasktrip.py craftpug.py raidferry.py raidmuster.py raidnext.py seatlift.py stonegather.py gearscore.py gearupgrades.py pvpgear.py equipscore.py \
     runtimeline.py runreport.py runstory.py places.py commandwords.py orderrecord.py \
     vclient.py guildgear.py gearfetch.py gearrouting.py guildreach.py gearroutingexec.py gearroutingread.py gearroomwait.py \
     situation.py standstill.py deathhold.py deathavoid.py deathloop.py mcorder.py restsupply.py classreagents.py vision.py llmmode.py llmpool.py jev_movement.py jev_family_intent.py jev_outcomes.py leadcmd.py strategybook.py rebind.py \
     realmroller.py realmroller_world.py realmroller_plan.py realmroller_act.py \
     zones.json entrances.json shapes.json \
     talents.json items.json icons.json bagicons.json spells.json bagspells.json viewerdisplays.json \
     craftbook.json taxinodes.json itemextendedcost.json spellreagents.json triggers.json \
     index.html /app/

# The operations app (index.html above loads it): its modules and styles, and
# the /api/v2 and /api/v3 endpoints. Whole directories, so a new view or
# endpoint is a new file and not a new line here.
COPY app /app/app
COPY apiv2 /app/apiv2
COPY apiv3 /app/apiv3

# The fix probes, a file per fix (fixprobes/__init__.py). The bridge and the site
# list this directory at their start, and one without it does not start.
COPY fixprobes /app/fixprobes

# The scheduled metric collector is another runtime entry point.
# AI-REVIEW 2026-11-01 [codex/in-process/release-sequence] METRIC-IMAGE-891
# (standard-ai-review-provenance, PR #1765): scheduled jobs use this image;
# omitting the CLI or its dependency prevents every snapshot from starting.
COPY tools/metric_watcher.py tools/realm_state_audit.py tools/log_watcher.py /app/tools/

# It stays VENDORED. map_server._jquery_file says why - the page reaches no
# third host for it - and moving it to a CDN to save the same bytes would have
# traded that away. Same file, same served path, same origin.
COPY jquery.min.js /app/

# The Home Screen files: the manifest and the icons tools/gen_app_icons.py
# draws from the site's mark. Served by map_server beside the page.
COPY manifest.webmanifest apple-touch-icon.png icon-192.png icon-512.png /app/

# gearscore.py reads its curated lists and weights from data/bis/.
COPY data /app/data

# The build's own commit and time, so the bridge can say what it runs
# (deployinfo.py). Unset on a local build, which reads "unknown".
ARG OVERSEER_COMMIT=unknown
ARG OVERSEER_BUILT=unknown
ENV OVERSEER_COMMIT=$OVERSEER_COMMIT OVERSEER_BUILT=$OVERSEER_BUILT

USER 10000
CMD ["python", "-u", "bridge.py"]
