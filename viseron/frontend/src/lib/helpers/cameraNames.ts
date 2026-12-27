const SHOWN_NAMES = 8;

/** "Gate", "Gate and Yard", or "Gate, Yard and 3 more" when there are too many. */
export function joinNames(names: string[], shown = names.length): string {
  if (names.length > shown) {
    return `${names.slice(0, shown).join(", ")} and ${names.length - shown} more`;
  }
  if (names.length < 2) {
    return names[0] ?? "";
  }
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/**
 * "1 camera (Gate)" or "2 cameras (Gate and Yard)". Warnings always say which
 * cameras they are about.
 */
export function namedCameras(names: string[], shown = SHOWN_NAMES): string {
  const count = names.length === 1 ? "1 camera" : `${names.length} cameras`;
  return `${count} (${joinNames(names, shown)})`;
}
