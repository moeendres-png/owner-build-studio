// Which of the two OPFS slots holds the store, and atomic migration between slots.
//
// The pointer alternates across two files with a monotonically rising counter. An interrupted
// write spoils at most one file while the other preserves the active slot.

export const DATABASE = "studio.sqlite3";
export const JOURNAL = `${DATABASE}-journal`;
const FIRST = "state.json";
const POINTERS = ["state-1.json", "state-2.json"];
const SLOTS = ["a", "b"];
const pointerFile = (number) => POINTERS[number % 2];

async function existing(folder, name) {
  try { return await (await folder.getFileHandle(name)).getFile(); } catch (error) {
    if (error && error.name === "NotFoundError") return null;
    throw error;
  }
}

function parsed(text) {
  try {
    const value = JSON.parse(text);
    return value && SLOTS.includes(value.slot) && typeof value.database === "string" ? { number: 0, ...value } : null;
  } catch { return null; }
}

/** Return the active slot pointer, or null on a device without a store. */
export async function readPointer(folder) {
  let best = null;
  let spoiled = false;
  for (const name of [FIRST, ...POINTERS]) {
    const file = await existing(folder, name);
    if (!file) continue;
    const found = parsed(await file.text());
    if (!found) spoiled = true;
    else if (!best || found.number > best.number) best = found;
  }
  if (!best && !spoiled) return null;
  const filled = [];
  for (const slot of SLOTS) {
    const file = await existing(folder, `${slot}-${DATABASE}`);
    if (file && file.size) filled.push(slot);
  }
  if (!filled.length) return null;
  if (best && filled.includes(best.slot)) return best;
  if (filled.length > 1) throw new Error("It is unclear which of the two storage slots is current. Nothing was changed.");
  return { number: best ? best.number : 0, slot: filled[0], database: "unknown", recovered: true };
}

export async function writePointer(folder, previous, next) {
  const pointer = { slot: next.slot, database: next.database, number: (previous ? previous.number : 0) + 1 };
  const access = await (await folder.getFileHandle(pointerFile(pointer.number), { create: true })).createSyncAccessHandle();
  try {
    const bytes = new TextEncoder().encode(JSON.stringify(pointer));
    access.truncate(0);
    if (access.write(bytes, { at: 0 }) !== bytes.length) throw new Error("Not enough free space on this device.");
    access.flush();
  } finally { access.close(); }
  try { await folder.removeEntry(FIRST); } catch { /* absent */ }
  return pointer;
}

export async function openSlot(folder, slot) {
  const found = {};
  try {
    for (const name of [DATABASE, JOURNAL]) {
      found[name] = await (await folder.getFileHandle(`${slot}-${name}`, { create: true })).createSyncAccessHandle();
    }
  } catch (error) { closeSlot(found); throw error; }
  return found;
}

export function closeSlot(handles) { for (const access of Object.values(handles)) access.close(); }

/** Atomically switch from previous slot to next slot, rolling back if migration fails. */
export async function moveOver(folder, previous, next, { enter, leave, carry }) {
  let pointer;
  leave();
  try {
    await enter(next.slot);
    await carry();
    pointer = await writePointer(folder, previous, next);
  } catch (error) {
    try {
      leave();
      await folder.removeEntry(pointerFile(previous.number + 1)).catch((missing) => { if (missing.name !== "NotFoundError") throw missing; });
      await enter(previous.slot);
      return { pointer: previous, error };
    } catch (second) { throw Object.assign(second, { fatal: true }); }
  }
  try {
    if (previous.number) await folder.removeEntry(pointerFile(previous.number));
    const old = await openSlot(folder, previous.slot);
    try { for (const access of Object.values(old)) access.truncate(0); } finally { closeSlot(old); }
  } catch (error) { console.warn("studio-web: previous storage slot could not be cleared", error); }
  return { pointer, error: null };
}
