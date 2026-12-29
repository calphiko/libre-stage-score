import { createFieldAutosave } from "./fieldAutosave.js";

export function normalizeInstrument(instrument) {
  return { ...instrument, notes: instrument.notes ?? "" };
}

export function createInstrumentAutosave(update) {
  return createFieldAutosave(async (id, instrument) => {
    if (!instrument.instrument_name.trim()) {
      throw new Error("Bitte einen Instrumentnamen eingeben.");
    }
    if (!instrument.instrument_tuning.trim()) {
      throw new Error("Bitte eine Stimmung eingeben.");
    }
    const saved = await update(id, {
      instrument_name: instrument.instrument_name.trim(),
      instrument_tuning: instrument.instrument_tuning.trim(),
      notes: instrument.notes.trim() || null,
    });
    return normalizeInstrument(saved);
  });
}
