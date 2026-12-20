function nameFor(items, id, label, nameField = "name") {
  const item = items.find((entry) => entry.id === id);
  return item?.[nameField] ? `${item[nameField]} (ID ${id})` : `${label} (ID ${id})`;
}

export function describeMagicLinkShares(link, { songs = [], scores = [], collections = [], groups = [], instruments = [] } = {}) {
  const result = [];
  for (const id of link.song_ids ?? []) {
    result.push({ type: "Ganzes Stück", name: nameFor(songs, id, "Stück"), filters: [] });
  }
  for (const id of link.score_ids ?? []) {
    const score = scores.find((entry) => entry.id === id);
    const name = score
      ? `${score.song_name || `Stück ${score.song_id}`} – ${score.instrument_name || `Instrument ${score.instrument_id}`} (ID ${id})`
      : `Stimme (ID ${id})`;
    result.push({ type: "Einzelstimme", name, filters: [] });
  }
  for (const share of link.collections ?? []) {
    const filters = share.all_instruments
      ? ["Alle Instrumente"]
      : [
          ...(share.group_ids ?? []).map((id) => `Gruppe: ${nameFor(groups, id, "Gruppe")}`),
          ...(share.instrument_ids ?? []).map((id) => `Instrument: ${nameFor(instruments, id, "Instrument", "instrument_name")}`),
        ];
    result.push({
      type: "Sammlung",
      name: nameFor(collections, share.collection_id, "Sammlung"),
      filters,
    });
  }
  return result;
}
