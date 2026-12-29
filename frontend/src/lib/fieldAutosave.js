export function createFieldAutosave(save) {
  const records = new Map();

  function register(key, value) {
    const record = records.get(key);
    if (!record) {
      records.set(key, { saved: { ...value }, pending: Promise.resolve(), pendingCount: 0 });
    } else if (record.pendingCount === 0) {
      record.saved = { ...value };
    }
  }

  function getRecord(key) {
    const record = records.get(key);
    if (!record) throw new Error("Der Eintrag ist nicht mehr verfügbar.");
    return record;
  }

  function saveField(key, field, value) {
    const record = getRecord(key);
    record.pendingCount += 1;
    const operation = record.pending.catch(() => {}).then(async () => {
      if (Object.is(record.saved[field], value)) {
        return { changed: false, saved: { ...record.saved } };
      }
      const saved = await save(key, { ...record.saved, [field]: value });
      record.saved = { ...saved };
      return { changed: true, saved: { ...record.saved } };
    });
    record.pending = operation.finally(() => { record.pendingCount -= 1; });
    return record.pending;
  }

  function updateSaved(key, changes) {
    const record = getRecord(key);
    record.saved = { ...record.saved, ...changes };
  }

  function wait(key) {
    return getRecord(key).pending;
  }

  function remove(key) {
    records.delete(key);
  }

  return { register, saveField, updateSaved, wait, remove };
}
