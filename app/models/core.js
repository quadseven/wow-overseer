// When a raider is ready for Molten Core, said once for every page: level 60,
// the class quests done, the Attunement to the Core done, and the fire
// resistance measured. Null is a number no read gave, and never counts.

export const CORE_LEVEL = 60;

export function coreReady({ level, class_quests: quests, attuned, fire_resistance: fire }) {
  return level >= CORE_LEVEL && quests === true && attuned === true && fire !== null && fire !== undefined;
}
