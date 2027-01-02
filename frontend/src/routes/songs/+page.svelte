<script>
  import { goto } from "$app/navigation";
  import { page } from "$app/stores";
  import { onMount, tick } from "svelte";
  import {
    deleteScore,
    createSong,
    deleteSong,
    getCollections,
    getGroups,
    getGroupInstruments,
    getInstruments,
    getSongMetadata,
    getScores,
    getScoreDocumentUrl,
    openScoreInSystemViewer,
    getSongs,
    getUser,
    patchSong,
    previewScorePdfUpload,
    commitScorePdfUpload,
    updateScore,
    updateSong,
    updateSongCollections,
  } from "$lib/api.js";
  import DeleteIcon from "$lib/components/icons/DeleteIcon.svelte";
  import EditIcon from "$lib/components/icons/EditIcon.svelte";
  import OpenFileIcon from "$lib/components/icons/OpenFileIcon.svelte";
  import MagicLinkIcon from "$lib/components/icons/MagicLinkIcon.svelte";
  import SaveIcon from "$lib/components/icons/SaveIcon.svelte";
  import { showToast } from "$lib/toasts.js";
  import DataGrid from "$lib/components/DataGrid.svelte";
  import CollectionsManager from "$lib/components/CollectionsManager.svelte";
  import Tabs from "$lib/components/Tabs.svelte";
  import PdfPageEditor from "$lib/components/PdfPageEditor.svelte";
  import MagicLinkModal from "$lib/components/MagicLinkModal.svelte";
  import NewSongFromPdfModal from "$lib/components/NewSongFromPdfModal.svelte";
  import { createSongColumns, matchesSongFilter } from "$lib/songGrid.js";
  import { createFieldAutosave } from "$lib/fieldAutosave.js";
  import { updateMappingsAfterBlockChange } from "$lib/pdfPagePlan.js";

  let me = null;
  let error = "";
  let ok = "";
  let songs = [];
  let collections = [];
  let availableGroups = [];
  let instruments = [];
  let songMetadata = { ensembles: [], physical_storages: [], kinds: [], difficulty_levels: [], rhythms: [] };
  const EDITOR_MODE_STORAGE_KEY = "editor-mode-view";
  const songTabs = [
    { id: "songs", label: "Stücke" },
    { id: "collections", label: "Sammlungen" },
  ];
  const fixedSongColumns = ["actions"];

  let activePageTab = "songs";
  let songGrid;
  let compactSongActions = false;
  let songActionsMenu = null;
  let songActionsMenuElement;
  let songActionsPosition = { left: 0, top: 0 };
  let visibleSongColumns = {};
  let previousSongsLocation;
  let collectionRefreshQueue = Promise.resolve();
  let editorViewMode = false;
  let songFilter = "";
  let selectedGroupIds = [];
  let groupFilterInitialized = false;
  let editQueue = Promise.resolve();
  let activeSong = null;
  let activeSongScores = [];
  let groupInstrumentIds = {};
  let selectedScoreGroupIds = [];
  let showScorePaths = false;
  let scoreInstrumentSelection = {};
  let scoreNotesSelection = {};
  let editingScoreId = null;
  let editingScoreNotesId = null;
  let scoresModal = null;
  let magicLinkModal = null;
  let showSongModal = false;
  let modalTab = "scores";
  let selectedSongCollectionIds = [];
  let uploadForm = {
    default_new_instrument_tuning: "C",
    notes: "",
    file: null,
  };
  let uploadStep = "select";
  let uploadPreview = null;
  let chapterPreviewImage = null;
  let chapterPreviewDialog;
  let chapterMappings = [];
  let pageRegions = [];
  let pagesConfirmed = false;
  let isDragActive = false;
  let songForm = {
    name: "",
    tune: "",
    composer: "",
    arrangement: "",
    publisher: "",
    length: "",
    notes: "",
    physical_storage_id: "",
    ensemble_id: "",
    kind_of_song_id: "",
    difficulty_level_id: "",
    song_rythm_id: "",
    score_completed: false,
    song_with_solo: false,
  };
  let editingSongId = null;
  let songFormMode = "create";
  let songModal = null;

  $: if (me && $page.url.href !== previousSongsLocation) {
    previousSongsLocation = $page.url.href;
    activePageTab = canManageSongs() && $page.url.searchParams.get("tab") === "collections"
      ? "collections"
      : "songs";
  }

  function navigateToSongTab(tab) {
    const url = new URL($page.url);
    if (tab === "collections") url.searchParams.set("tab", tab);
    else url.searchParams.delete("tab");
    goto(`${url.pathname}${url.search}${url.hash}`, { keepFocus: true, noScroll: true })
      .catch((err) => { error = err.message; });
  }

  function refreshAfterCollectionChange() {
    collectionRefreshQueue = collectionRefreshQueue
      .then(() => refreshSongsAndCollections())
      .catch((err) => { error = `Stücke konnten nicht aktualisiert werden: ${err.message}`; });
  }

  const scoreAutosave = createFieldAutosave(async (id, score) => {
    const saved = await updateScore(id, {
      song_id: score.song_id,
      instrument_id: score.instrument_id,
      storage_path: score.storage_path,
      notes: score.notes || null,
    });
    return { ...saved, notes: saved.notes ?? "" };
  });

  $: if (error) {
    showToast(error, "error");
    error = "";
  }

  $: if (ok) {
    showToast(ok, "ok");
    ok = "";
  }

  async function openScore(event, score) {
    if (import.meta.env.VITE_DESKTOP !== "1") return;
    event.preventDefault();
    try {
      await openScoreInSystemViewer(score.id);
    } catch (openError) {
      error = openError.message;
    }
  }

  function resetSongForm() {
    songForm = {
      name: "",
      tune: "",
      composer: "",
      arrangement: "",
      publisher: "",
      length: "",
      notes: "",
      physical_storage_id: "",
      ensemble_id: "",
      kind_of_song_id: "",
      difficulty_level_id: "",
      song_rythm_id: "",
      score_completed: false,
      song_with_solo: false,
    };
    editingSongId = null;
    songFormMode = "create";
  }

  function closeSongModal() {
    if (songModal?.open) {
      songModal.close();
    }
    showSongModal = false;
    resetSongForm();
  }

  function normalizeCollections(items) {
    return items.map((collection) => ({ ...collection, notes: collection.notes ?? "" }));
  }

  function effectiveSongView() {
    if (me?.user_group === "admin") return "editor";
    if (me?.user_group === "editor") return editorViewMode ? "editor" : "user";
    return "user";
  }

  function syncEditorModeState() {
    if (typeof window === "undefined") return;
    const storedValue = window.localStorage.getItem(EDITOR_MODE_STORAGE_KEY);
    if (me?.user_group === "admin") {
      editorViewMode = true;
      return;
    }
    if (me?.user_group === "editor") {
      editorViewMode = storedValue === "true";
    }
  }

  function persistEditorModeState(nextValue) {
    if (typeof window === "undefined") return;
    const active = Boolean(nextValue);
    window.localStorage.setItem(EDITOR_MODE_STORAGE_KEY, String(active));
  }

  async function loadAll() {
    error = "";
    ok = "";
    try {
      me = await getUser();
      syncEditorModeState();
      const userGroups = me.groups ?? [];
      availableGroups = me.user_group === "admin" ? await getGroups() : userGroups;
      if (!groupFilterInitialized) {
        selectedGroupIds = availableGroups.map((group) => group.id);
        groupFilterInitialized = true;
      } else {
        selectedGroupIds = selectedGroupIds.filter((id) => availableGroups.some((group) => group.id === id));
      }

      const view = effectiveSongView();
      const [loadedSongs, loadedInstruments, loadedCollections, loadedSongMetadata, loadedGroupInstruments] = await Promise.all([
        getSongs(view),
        getInstruments(view),
        getCollections(),
        getSongMetadata(),
        Promise.all(availableGroups.map(async (group) => ({
          groupId: Number(group.id),
          instrumentIds: await getGroupInstruments(Number(group.id)),
        }))),
      ]);

      songs = loadedSongs;
      instruments = loadedInstruments;
      collections = normalizeCollections(loadedCollections);
      songMetadata = loadedSongMetadata;
      groupInstrumentIds = Object.fromEntries(
        loadedGroupInstruments.map(({ groupId, instrumentIds }) => [
          groupId,
          instrumentIds.map((instrument) => Number(instrument.instrument_id)),
        ])
      );
    } catch (err) {
      error = err.message;
      goto("/");
    }
  }

  function normalized(value) {
    return (value ?? "").toString().toLowerCase();
  }

  $: filteredSongs = songs.filter((song) => matchesSongFilter(song, songFilter, selectedGroupIds, editorViewMode));
  $: selectedScoreInstrumentIds = new Set(
    selectedScoreGroupIds.flatMap((groupId) => groupInstrumentIds[groupId] ?? [])
  );
  $: filteredActiveSongScores = selectedScoreGroupIds.length
    ? activeSongScores.filter((score) => selectedScoreInstrumentIds.has(Number(score.instrument_id)))
    : activeSongScores;

  $: songColumns = createSongColumns(songMetadata, collections, canManageSongs(), {
    open: openScoresModal, edit: beginSongEdit, remove: removeSong, share: shareSong, showMenu: openSongActionsMenu,
  }, compactSongActions);

  function closeSongActionsMenu(restoreFocus = false) {
    if (!songActionsMenu) return;
    const button = songActionsMenu.button;
    songActionsMenu = null;
    button.setAttribute("aria-expanded", "false");
    if (restoreFocus && button.isConnected) button.focus();
  }

  async function openSongActionsMenu(song, button) {
    if (songActionsMenu?.button === button) {
      closeSongActionsMenu();
      return;
    }
    closeSongActionsMenu();
    const menu = { song, button };
    songActionsMenu = menu;
    button.setAttribute("aria-expanded", "true");
    await tick();
    if (songActionsMenu !== menu || !button.isConnected) {
      if (songActionsMenu === menu) closeSongActionsMenu();
      return;
    }
    const anchor = button.getBoundingClientRect();
    const panel = songActionsMenuElement.getBoundingClientRect();
    songActionsPosition = {
      left: Math.max(8, Math.min(anchor.left, window.innerWidth - panel.width - 8)),
      top: Math.max(8, Math.min(
        anchor.bottom + 4 + panel.height <= window.innerHeight - 8 ? anchor.bottom + 4 : anchor.top - panel.height - 4,
        window.innerHeight - panel.height - 8,
      )),
    };
    await tick();
    if (songActionsMenu === menu) songActionsMenuElement.querySelector("button")?.focus();
  }

  function runSongAction(action) {
    const song = songActionsMenu.song;
    closeSongActionsMenu();
    action(song);
  }

  function editSongCell(event) {
    if (!canManageSongs()) return;
    const field = event.colDef.field;
    let value = event.newValue;
    if (field.endsWith("_id")) value = value === "" || value == null ? null : Number(value);
    if (typeof value === "string" && !field.endsWith("_id")) {
      value = value.trim();
      if (field !== "name" && value === "") value = null;
    }
    if (field === "name" && !value) {
      error = "Bitte einen Titel für das Stück eingeben.";
      return;
    }
    editQueue = editQueue.then(async () => {
      try {
        if (field === "collections") {
          await updateSongCollections(event.data.id, value.map((collection) => collection.id));
        } else {
          await patchSong(event.data.id, { [field]: value });
        }
        await refreshSongsAndCollections();
      } catch (err) {
        error = err.message;
      }
    });
  }

  function isPdfStoragePath(path) {
    return normalized(path).endsWith(".pdf");
  }

  function canManageSongs() {
    return me?.user_group === "admin" || me?.user_group === "editor";
  }

  function canToggleEditorMode() {
    return me?.user_group === "editor";
  }

  function shareSong(song) {
    if (!canManageSongs()) return;
    magicLinkModal.open({ songIds: [song.id], songLabels: { [song.id]: song.name } });
  }

  function shareScore(score) {
    if (!canManageSongs()) return;
    magicLinkModal.open({
      scoreIds: [score.id],
      scoreLabels: { [score.id]: `${activeSong.name} – ${score.instrument_name}` },
    });
  }

  async function openScoresModal(song) {
    error = "";
    ok = "";
    try {
      activeSong = song;
      modalTab = "scores";
      selectedScoreGroupIds = [];
      selectedSongCollectionIds = (song.collections ?? []).map((collection) => collection.id);
      const scores = await getScores(song.id, effectiveSongView());
      const allowedInstrumentIds = new Set(instruments.map((instrument) => Number(instrument.id)));
      activeSongScores = scores.filter(
        (score) => allowedInstrumentIds.has(Number(score.instrument_id)) && isPdfStoragePath(score.storage_path)
      );
      activeSongScores.forEach((score) => scoreAutosave.register(score.id, { ...score, notes: score.notes ?? "" }));
      scoreInstrumentSelection = Object.fromEntries(
        activeSongScores.map((score) => [score.id, String(score.instrument_id)])
      );
      scoreNotesSelection = Object.fromEntries(
        activeSongScores.map((score) => [score.id, score.notes ?? ""])
      );
      scoresModal.showModal();
    } catch (err) {
      error = err.message;
    }
  }

  function closeScoresModal() {
    if (!canLeaveUploadFlow()) return;
    if (scoresModal?.open) {
      scoresModal.close();
    }
    activeSong = null;
    activeSongScores = [];
    selectedScoreGroupIds = [];
    scoreInstrumentSelection = {};
    scoreNotesSelection = {};
    editingScoreId = null;
    editingScoreNotesId = null;
    selectedSongCollectionIds = [];
    uploadForm = {
      default_new_instrument_tuning: "C",
      notes: "",
      file: null,
    };
    uploadStep = "select";
    uploadPreview = null;
    chapterPreviewImage = null;
    chapterMappings = [];
    isDragActive = false;
  }

  function hasUnfinishedUploadFlow() {
    return modalTab === "upload" && (uploadStep === "mapping" || uploadPreview != null || uploadForm.file != null);
  }

  function canLeaveUploadFlow() {
    if (!hasUnfinishedUploadFlow()) return true;
    return confirm("Der Upload-Flow ist noch nicht abgeschlossen. Beim Verlassen geht dein Fortschritt verloren. Trotzdem fortfahren?");
  }

  function switchModalTab(nextTab) {
    if (nextTab === modalTab) return;
    if (modalTab === "upload" && nextTab !== "upload" && !canLeaveUploadFlow()) return;
    modalTab = nextTab;
  }

  async function refreshActiveSongScores() {
    if (!activeSong) return;
    const scores = await getScores(activeSong.id, effectiveSongView());
    const allowedInstrumentIds = new Set(instruments.map((instrument) => Number(instrument.id)));
    activeSongScores = scores.filter(
      (score) => allowedInstrumentIds.has(Number(score.instrument_id)) && isPdfStoragePath(score.storage_path)
    );
    activeSongScores.forEach((score) => scoreAutosave.register(score.id, { ...score, notes: score.notes ?? "" }));
    scoreInstrumentSelection = Object.fromEntries(
      activeSongScores.map((score) => [score.id, String(score.instrument_id)])
    );
    scoreNotesSelection = Object.fromEntries(
      activeSongScores.map((score) => [score.id, score.notes ?? ""])
    );
    if (editingScoreId != null && !activeSongScores.some((score) => score.id === editingScoreId)) {
      editingScoreId = null;
    }
    if (editingScoreNotesId != null && !activeSongScores.some((score) => score.id === editingScoreNotesId)) {
      editingScoreNotesId = null;
    }
  }

  function canEditScoreAssignments() {
    return canManageSongs();
  }

  async function removeScore(score) {
    error = "";
    ok = "";
    if (!canEditScoreAssignments()) return;
    if (!confirm(`Dieses PDF für "${score.instrument_name}" wirklich löschen?`)) return;
    try {
      await Promise.allSettled([scoreAutosave.wait(score.id)]);
      await deleteScore(score.id);
      scoreAutosave.remove(score.id);
      ok = "PDF gelöscht.";
      if (editingScoreId === score.id) {
        editingScoreId = null;
      }
      await refreshActiveSongScores();
      await refreshSongsAndCollections();
    } catch (err) {
      error = err.message;
    }
  }

  async function beginScoreInstrumentEdit(score) {
    if (!canEditScoreAssignments()) return;
    if (!(score.id in scoreInstrumentSelection)) {
      scoreInstrumentSelection = { ...scoreInstrumentSelection, [score.id]: String(score.instrument_id) };
    }
    editingScoreId = score.id;
    await tick();
    document.getElementById(`score-instrument-${score.id}`)?.focus();
  }

  async function beginScoreNotesEdit(score) {
    if (!canManageSongs()) return;
    if (!(score.id in scoreNotesSelection)) {
      scoreNotesSelection = { ...scoreNotesSelection, [score.id]: score.notes ?? "" };
    }
    editingScoreNotesId = score.id;
    await tick();
    document.getElementById(`score-notes-${score.id}`)?.focus();
  }

  async function saveScoreField(score, field, rawValue) {
    error = "";
    if (!canManageSongs()) return;
    const value = field === "instrument_id" ? Number(rawValue) : rawValue.trim();
    if (field === "instrument_id" && !value) {
      error = "Bitte eine Stimme auswählen.";
      return;
    }
    let result;
    try {
      result = await scoreAutosave.saveField(score.id, field, value);
    } catch (err) {
      error = `Änderung nicht gespeichert: ${err.message} Bitte das Feld erneut verlassen.`;
      return;
    }
    if (result.changed) {
      activeSongScores = activeSongScores.map((item) => item.id === score.id ? { ...item, ...result.saved } : item);
    }
    if (field === "instrument_id" && editingScoreId === score.id &&
        Number(scoreInstrumentSelection[score.id]) === value &&
        document.activeElement?.id !== `score-instrument-${score.id}`) {
      editingScoreId = null;
    }
    if (field === "notes" && editingScoreNotesId === score.id &&
        (scoreNotesSelection[score.id] ?? "").trim() === value &&
        document.activeElement?.id !== `score-notes-${score.id}`) {
      editingScoreNotesId = null;
    }
    if (result.changed && field === "instrument_id") {
      try {
        await refreshSongsAndCollections();
      } catch (err) {
        error = `Stimme gespeichert, Stücke konnten nicht aktualisiert werden: ${err.message}`;
      }
    }
  }

  async function refreshSongsAndCollections() {
    const view = effectiveSongView();
    const [loadedSongs, loadedCollections] = await Promise.all([getSongs(view), getCollections()]);
    songs = loadedSongs;
    collections = normalizeCollections(loadedCollections);
    if (activeSong) {
      activeSong = songs.find((song) => song.id === activeSong.id) ?? activeSong;
      selectedSongCollectionIds = (activeSong.collections ?? []).map((collection) => collection.id);
    }
  }

  function chapterDisplayRange(chapter) {
    return `${chapter.start_page + 1}-${chapter.end_page}`;
  }

  async function openChapterPreview(event, image) {
    event.stopPropagation();
    chapterPreviewImage = image;
    await tick();
    if (chapterPreviewDialog && !chapterPreviewDialog.open) {
      chapterPreviewDialog.showModal();
    }
  }

  function closeChapterPreview(event = null) {
    event?.stopPropagation();
    if (chapterPreviewDialog?.open) {
      chapterPreviewDialog.close();
    }
  }

  function setAllChapterImportSelection(include) {
    chapterMappings = chapterMappings.map((mapping) => ({ ...mapping, include, auto_excluded_by_block: false }));
  }

  function setChapterImportSelection(chapterIndex, include) {
    chapterMappings = chapterMappings.map((mapping) => mapping.chapter_index === chapterIndex
      ? { ...mapping, include, auto_excluded_by_block: false }
      : mapping);
  }

  function handleBlockSelectionChange(chapterIndex, include, regions) {
    chapterMappings = updateMappingsAfterBlockChange(chapterMappings, regions, chapterIndex, include);
  }

  function initializeChapterMappings(preview) {
    chapterMappings = preview.chapters.map((chapter) => {
      const originalChapterTitle = chapter.original_chapter_title ?? chapter.chapter_title ?? `Kapitel ${chapter.chapter_index + 1}`;
      const suggestedInstrumentId = chapter.suggested_instrument_id != null ? String(chapter.suggested_instrument_id) : "";
      const knownInstrumentId = instruments.some((instrument) => String(instrument.id) === suggestedInstrumentId)
        ? suggestedInstrumentId
        : "";

      if (knownInstrumentId) {
        return {
          chapter_index: chapter.chapter_index,
          include: true,
          use_new_instrument: false,
          instrument_id: knownInstrumentId,
          new_instrument_name: originalChapterTitle,
          new_instrument_tuning: chapter.suggested_instrument_tuning ?? uploadForm.default_new_instrument_tuning,
        };
      }
      return {
        chapter_index: chapter.chapter_index,
        include: true,
        use_new_instrument: true,
        instrument_id: instruments.length > 0 ? String(instruments[0].id) : "",
        new_instrument_name: originalChapterTitle,
        new_instrument_tuning: uploadForm.default_new_instrument_tuning,
      };
    });
  }

  async function readPdfForVoiceAssignment() {
    error = "";
    ok = "";
    if (!canManageSongs()) {
      error = "Nur Admins und Editoren dürfen PDFs hochladen.";
      return;
    }
    if (!activeSong) {
      error = "Kein Stück ausgewählt.";
      return;
    }
    if (!uploadForm.file) {
      error = "Bitte eine PDF-Datei auswählen.";
      return;
    }
    if (!isPdfStoragePath(uploadForm.file.name)) {
      error = "Es sind nur PDF-Dateien erlaubt.";
      return;
    }

    try {
      uploadPreview = await previewScorePdfUpload(activeSong.id, uploadForm.file);
      uploadStep = "mapping";
      initializeChapterMappings(uploadPreview);
      ok = "PDF eingelesen. Bitte Stimmenzuordnung prüfen.";
    } catch (err) {
      error = err.message;
    }
  }

  async function uploadPdf() {
    error = "";
    ok = "";
    if (!activeSong || !uploadPreview) {
      error = "Bitte zuerst eine PDF einlesen.";
      return;
    }
    if (!pagesConfirmed) {
      error = "Bitte die Einzelseiten und ihre Zuordnung prüfen und bestätigen.";
      return;
    }
    if (chapterMappings.length === 0) {
      error = "Keine Kapitel zur Zuordnung gefunden.";
      return;
    }

    const selectedMappings = chapterMappings.filter((mapping) => mapping.include);
    if (selectedMappings.length === 0) {
      error = "Bitte mindestens eine Stimme zum Import auswählen.";
      return;
    }

    for (const mapping of selectedMappings) {
      if (!pageRegions.some((region) => region.include !== false && region.chapter_index === mapping.chapter_index)) {
        error = `Kapitel ${mapping.chapter_index + 1} enthält keine Ausgabeseite. Bitte eine Seite wiederherstellen oder das Kapitel abwählen.`;
        return;
      }
      if (mapping.use_new_instrument) {
        if (!mapping.new_instrument_name.trim()) {
          error = "Bitte für alle neuen Stimmen einen Namen angeben.";
          return;
        }
      } else if (!mapping.instrument_id) {
        error = "Bitte für alle Kapitel eine vorhandene Stimme auswählen.";
        return;
      }
    }

    try {
      await commitScorePdfUpload({
        song_id: activeSong.id,
        upload_token: uploadPreview.upload_token,
        notes: uploadForm.notes?.trim() ? uploadForm.notes.trim() : null,
        page_regions: pageRegions,
        mappings: chapterMappings.map((mapping) => ({
          chapter_index: mapping.chapter_index,
          include: Boolean(mapping.include),
          instrument_id: mapping.include ? (mapping.use_new_instrument ? null : Number(mapping.instrument_id)) : null,
          create_instrument_name: mapping.include && mapping.use_new_instrument ? mapping.new_instrument_name.trim() : null,
          create_instrument_tuning:
            mapping.include && mapping.use_new_instrument ? mapping.new_instrument_tuning.trim() || "C" : null,
        })),
      });

      ok = "PDF wurde hochgeladen.";
      uploadForm = { default_new_instrument_tuning: "C", notes: "", file: null };
      uploadStep = "select";
      uploadPreview = null;
      chapterMappings = [];
      instruments = await getInstruments(effectiveSongView());
      modalTab = "scores";
      await refreshActiveSongScores();
      await refreshSongsAndCollections();
    } catch (err) {
      error = err.message;
    }
  }

  async function saveSongCollections() {
    error = "";
    ok = "";
    if (!canManageSongs() || !activeSong) {
      return;
    }
    try {
      await updateSongCollections(activeSong.id, selectedSongCollectionIds);
      ok = "Sammlungen gespeichert.";
      await refreshSongsAndCollections();
    } catch (err) {
      error = err.message;
    }
  }

  async function beginSongCreate() {
    resetSongForm();
    songFormMode = "create";
    showSongModal = true;
    await tick();
    if (songModal && !songModal.open) songModal.showModal();
  }

  async function beginSongEdit(song) {
    editingSongId = song.id;
    songFormMode = "edit";
    songForm = {
      name: song.name ?? "",
      tune: song.tune ?? "",
      composer: song.composer ?? "",
      arrangement: song.arrangement ?? "",
      publisher: song.publisher ?? "",
      length: song.length ?? "",
      notes: song.notes ?? "",
      physical_storage_id: song.physical_storage_id == null ? "" : String(song.physical_storage_id),
      ensemble_id: song.ensemble_id == null ? "" : String(song.ensemble_id),
      kind_of_song_id: song.kind_of_song_id == null ? "" : String(song.kind_of_song_id),
      difficulty_level_id: song.difficulty_level_id == null ? "" : String(song.difficulty_level_id),
      song_rythm_id: song.song_rythm_id == null ? "" : String(song.song_rythm_id),
      score_completed: Boolean(song.score_completed),
      song_with_solo: Boolean(song.song_with_solo),
    };
    showSongModal = true;
    await tick();
    if (songModal && !songModal.open) songModal.showModal();
  }

  async function saveSong() {
    error = "";
    ok = "";
    const payload = {
      name: songForm.name.trim(),
      tune: songForm.tune.trim() || null,
      composer: songForm.composer.trim() || null,
      arrangement: songForm.arrangement.trim() || null,
      publisher: songForm.publisher.trim() || null,
      length: songForm.length ? songForm.length : null,
      notes: songForm.notes.trim() || null,
      physical_storage_id: songForm.physical_storage_id ? Number(songForm.physical_storage_id) : null,
      ensemble_id: songForm.ensemble_id ? Number(songForm.ensemble_id) : null,
      kind_of_song_id: songForm.kind_of_song_id ? Number(songForm.kind_of_song_id) : null,
      difficulty_level_id: songForm.difficulty_level_id ? Number(songForm.difficulty_level_id) : null,
      song_rythm_id: songForm.song_rythm_id ? Number(songForm.song_rythm_id) : null,
      score_completed: Boolean(songForm.score_completed),
      song_with_solo: Boolean(songForm.song_with_solo),
    };

    if (!payload.name) {
      error = "Bitte einen Titel für das Stück eingeben.";
      return;
    }

    try {
      if (songFormMode === "edit" && editingSongId != null) {
        await updateSong(editingSongId, payload);
        ok = "Stück aktualisiert.";
      } else {
        await createSong(payload);
        ok = "Stück angelegt.";
      }
      showSongModal = false;
      closeSongModal();
      await refreshSongsAndCollections();
      if (activeSong) {
        activeSong = songs.find((song) => song.id === activeSong.id) ?? activeSong;
      }
    } catch (err) {
      error = err.message;
    }
  }

  async function removeSong(song) {
    error = "";
    ok = "";
    const confirmed = confirm(
      `Dieses Stück "${song.name}" wirklich löschen?\n\nAchtung: Dabei werden auch alle zugehörigen PDFs aus dem Storage gelöscht.`
    );
    if (!confirmed) {
      return;
    }
    try {
      await deleteSong(song.id);
      ok = "Stück inklusive zugehöriger PDFs gelöscht.";
      if (activeSong?.id === song.id) {
        closeScoresModal();
      }
      await refreshSongsAndCollections();
    } catch (err) {
      error = err.message;
    }
  }

  onMount(() => {
    const compactQuery = window.matchMedia("(max-width: 700px)");
    const updateCompactActions = () => {
      closeSongActionsMenu();
      compactSongActions = compactQuery.matches;
    };
    updateCompactActions();
    compactQuery.addEventListener("change", updateCompactActions);
    const onOutsideInteraction = (event) => {
      if (songActionsMenu && !songActionsMenuElement?.contains(event.target) && !songActionsMenu.button.contains(event.target)) {
        closeSongActionsMenu();
      }
    };
    const onMenuKeydown = (event) => {
      if (event.key === "Escape" && songActionsMenu) {
        event.preventDefault();
        closeSongActionsMenu(true);
      }
    };
    const onScroll = (event) => {
      if (songActionsMenu && !(event.target instanceof Node && songActionsMenuElement?.contains(event.target))) closeSongActionsMenu();
    };
    const onResize = () => closeSongActionsMenu();
    document.addEventListener("pointerdown", onOutsideInteraction);
    document.addEventListener("focusin", onOutsideInteraction);
    document.addEventListener("keydown", onMenuKeydown);
    window.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", onResize);
    loadAll();
    const onSongsChanged = () => {
      loadAll();
    };
    window.addEventListener("songs:changed", onSongsChanged);
    return () => {
      closeSongActionsMenu();
      compactQuery.removeEventListener("change", updateCompactActions);
      document.removeEventListener("pointerdown", onOutsideInteraction);
      document.removeEventListener("focusin", onOutsideInteraction);
      document.removeEventListener("keydown", onMenuKeydown);
      window.removeEventListener("scroll", onScroll, true);
      window.removeEventListener("resize", onResize);
      window.removeEventListener("songs:changed", onSongsChanged);
    };
  });
  function selectUploadFile(file) {
    if (!file) return;
    if (!isPdfStoragePath(file.name)) {
      error = "Es sind nur PDF-Dateien erlaubt.";
      return;
    }
    if (uploadStep === "mapping" && uploadPreview && !confirm("Die aktuelle Stimmenzuordnung geht verloren. Neue PDF trotzdem auswählen?")) {
      return;
    }
    uploadForm.file = file;
    uploadStep = "select";
    uploadPreview = null;
    chapterMappings = [];
    error = "";
  }

  function handleFileInputChange(event) {
    selectUploadFile(event.currentTarget.files?.[0] ?? null);
  }

  function handleDrop(event) {
    event.preventDefault();
    isDragActive = false;
    selectUploadFile(event.dataTransfer?.files?.[0] ?? null);
  }
</script>

<style>
  .songs-toolbar-action {
    min-width: 2.5rem;
    width: 2.5rem;
    height: 2.5rem;
    padding: 0.15rem;
    line-height: 1;
    border: 1px solid var(--color-surface-700);
    border-radius: 4px;
  }

  :global(body:has(.songs-page)) {
    display: flex;
    flex-direction: column;
    min-height: 100dvh;
  }

  :global(main:has(.songs-page)) {
    display: flex;
    flex: 1;
    flex-direction: column;
    width: 100%;
    max-width: none;
  }

  .songs-page {
    display: flex;
    flex: 1;
    flex-direction: column;
    min-width: 0;
  }

  .songs-page[hidden],
  .collections-panel[hidden] {
    display: none;
  }

  .collections-panel {
    flex: 1;
  }

  .collections-panel > :global(.card) {
    min-height: max(420px, calc(100dvh - 15rem));
  }

  .collections-panel :global(.table-wrap) {
    max-height: max(420px, calc(100dvh - 22rem));
    overflow: auto;
  }

  .collections-panel :global(.table-wrap th) {
    position: sticky;
    top: 0;
    z-index: 1;
    background: var(--color-surface-900);
  }

  .app-dialog {
    width: min(1500px, 96vw);
    max-width: 96vw;
    min-height: 70vh;
    max-height: 90vh;
    overflow: auto;
  }

  .chapter-preview-thumb {
    display: block;
    width: 260px;
    max-width: 30vw;
    padding: 0;
    border: 1px solid var(--color-surface-700);
    border-radius: 4px;
    overflow: hidden;
    background: var(--color-surface-900);
    cursor: zoom-in;
  }

  .chapter-preview-thumb img {
    display: block;
    width: 100%;
    height: auto;
  }

  .chapter-preview-dialog {
    max-width: 98vw;
    max-height: 98vh;
    padding: 0;
    overflow: visible;
    border: 0;
    background: transparent;
  }

  .chapter-preview-dialog::backdrop {
    background: oklch(0 0 0 / 0.82);
  }

  .chapter-preview-dialog__content {
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 0.5rem;
    max-width: calc(98vw - 1.5rem);
    max-height: calc(98vh - 1.5rem);
    padding: 0.75rem;
    overflow: auto;
    border-radius: 8px;
    background: var(--color-surface-900);
    border: 1px solid var(--color-surface-700);
  }

  .chapter-preview-dialog__content img {
    display: block;
    width: min(96vw, 1500px);
    height: auto;
    max-width: 100%;
    max-height: calc(94vh - 3rem);
    object-fit: contain;
  }

  .mapping-hint {
    display: block;
    margin-top: 0.35rem;
    color: var(--color-surface-300);
    font-size: 0.85rem;
    line-height: 1.4;
  }

  .modal-tabs {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
    margin: 1rem 0;
  }

  .score-group-filter {
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
    margin-bottom: 1rem;
  }

  .score-group-filter__hint {
    color: var(--color-surface-300);
    font-size: 0.85rem;
  }

  .score-group-filter__options {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem 1rem;
  }

  .tab-active {
    background: var(--color-primary-600);
    color: var(--color-primary-contrast-600);
  }

  .drop-zone {
    border: 2px dashed var(--color-surface-700);
    border-radius: var(--radius-base, 0.375rem);
    padding: 1rem;
    background: var(--color-surface-900);
    transition: border-color 0.15s ease-in-out, background 0.15s ease-in-out;
  }

  .drop-zone.active {
    border-color: var(--color-primary-400);
    background: color-mix(in oklab, var(--color-primary-500) 14%, var(--color-surface-900));
  }

  .collection-chip {
    display: inline-block;
    padding: 0.15rem 0.45rem;
    margin: 0 0.35rem 0.35rem 0;
    border-radius: 999px;
    background: color-mix(in oklab, var(--color-primary-500) 18%, var(--color-surface-900));
    color: var(--color-primary-200);
    font-size: 0.85rem;
  }

  .storage-warning {
    border: 1px solid color-mix(in oklab, var(--color-warning-500) 65%, transparent);
    background: color-mix(in oklab, var(--color-warning-500) 12%, var(--color-surface-900));
  }

  .action-icon {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 2rem;
    height: 2rem;
    border-radius: var(--radius-base, 0.375rem);
    border: 1px solid transparent;
    text-decoration: none;
    line-height: 1;
    font-size: 1rem;
    cursor: pointer;
  }

  .action-open {
    background: color-mix(in oklab, var(--color-primary-500) 18%, var(--color-surface-900));
    color: var(--color-primary-200);
    border-color: color-mix(in oklab, var(--color-primary-400) 50%, transparent);
  }

  .action-delete {
    background: color-mix(in oklab, var(--color-error-500) 16%, var(--color-surface-900));
    color: var(--color-error-200);
    border-color: color-mix(in oklab, var(--color-error-400) 50%, transparent);
  }

  .inline-toggle {
    display: inline-flex;
    align-items: center;
    gap: 0.5rem;
    font-size: 0.9rem;
    cursor: pointer;
  }

  .inline-toggle--filter {
    padding: 0.25rem 0.55rem;
    border: 1px solid var(--color-surface-700);
    border-radius: 999px;
    background: var(--color-surface-900);
    color: var(--color-surface-200);
  }

  .inline-toggle--filter input {
    accent-color: var(--color-primary-400);
  }

  .songs-page-header {
    position: relative;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.5rem;
    margin-bottom: 0.65rem;
    padding-bottom: 0.25rem;
    border-bottom: 1px solid var(--color-surface-700);
  }

  .songs-page-header :global(div.tabs) {
    flex: 0 1 auto;
    min-width: min(100%, 13rem);
    max-width: 100%;
    margin-bottom: 0;
    padding-bottom: 0;
    border-bottom: 0;
  }

  .songs-toolbar {
    display: flex;
    flex: 1 1 250px;
    min-width: 0;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
  }

  .songs-toolbar[hidden] {
    display: none;
  }

  .songs-toolbar-actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: flex-end;
    gap: 0.5rem;
    margin-left: auto;
  }

  .toolbar-menu summary {
    position: relative;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    background: var(--color-surface-800);
    color: var(--color-surface-200);
    list-style: none;
    cursor: pointer;
  }

  .toolbar-menu summary::-webkit-details-marker {
    display: none;
  }

  .toolbar-menu summary:hover,
  .toolbar-menu[open] summary {
    background: var(--color-surface-700);
  }

  .toolbar-menu summary:focus-visible {
    outline: 2px solid var(--color-primary-400);
    outline-offset: 2px;
  }

  .toolbar-menu summary svg {
    width: 1.2rem;
    height: 1.2rem;
    fill: none;
    stroke: currentColor;
    stroke-width: 1.8;
    stroke-linecap: round;
    stroke-linejoin: round;
  }

  .toolbar-menu__panel {
    position: absolute;
    z-index: 20;
    top: calc(100% + 0.35rem);
    right: 0;
    width: min(20rem, calc(100vw - 3rem));
    max-height: min(24rem, 50dvh);
    overflow-y: auto;
    padding: 0.75rem;
    border: 1px solid var(--color-surface-700);
    border-radius: 0.5rem;
    background: var(--color-surface-900);
    box-shadow: 0 12px 30px oklch(0 0 0 / 0.35);
  }

  .toolbar-menu__panel strong {
    display: block;
    margin-bottom: 0.45rem;
  }

  .toolbar-menu__panel label {
    display: flex;
    width: 100%;
    padding: 0.25rem 0;
    overflow-wrap: anywhere;
  }

  .toolbar-menu__panel input {
    flex-shrink: 0;
  }

  .toolbar-count {
    position: absolute;
    top: -0.3rem;
    right: -0.3rem;
    min-width: 1.1rem;
    padding: 0.1rem 0.2rem;
    border-radius: 999px;
    background: var(--color-primary-500);
    color: var(--color-surface-950);
    font-size: 0.65rem;
    line-height: 1;
    text-align: center;
  }

  .song-search {
    margin: 0 0 0.6rem;
  }

  :global(.song-grid-actions) {
    display: flex;
    align-items: center;
    gap: 0.25rem;
    height: 100%;
  }
  :global(.song-grid-actions button) {
    padding: 0.3rem;
    min-width: 2rem;
  }
  :global(.song-grid-actions .song-grid-actions__menu) {
    width: 2.75rem;
    min-height: 2.75rem;
    font-size: 1.3rem;
    line-height: 1;
  }
  .song-actions-menu {
    position: fixed;
    z-index: 1100;
    display: grid;
    gap: 0.25rem;
    width: min(17rem, calc(100vw - 1rem));
    max-height: calc(100dvh - 1rem);
    overflow: auto;
    padding: 0.5rem;
    border: 1px solid var(--color-surface-700);
    border-radius: 0.5rem;
    background: var(--color-surface-900);
    box-shadow: 0 12px 30px oklch(0 0 0 / 0.35);
  }

  .song-actions-menu button {
    justify-content: flex-start;
    gap: 0.6rem;
    min-height: 2.75rem;
    text-align: left;
  }
  :global(.song-collections-editor) {
    display: grid;
    gap: 0.4rem;
    padding: 0.7rem;
    max-height: 300px;
    overflow: auto;
    background: var(--color-surface-900);
    border: 1px solid var(--color-surface-700);
  }

  .mobile-select-all {
    display: none;
  }

  @media (max-width: 700px) {
    .mobile-select-all {
      display: inline-flex;
      margin-top: 1rem;
    }

    .chapter-preview-thumb {
      max-width: 100%;
    }
  }
</style>

{#if songActionsMenu}
  <div
    id="song-actions-menu"
    class="song-actions-menu"
    role="group"
    aria-label={`Aktionen für ${songActionsMenu.song.name}`}
    bind:this={songActionsMenuElement}
    style:left={`${songActionsPosition.left}px`}
    style:top={`${songActionsPosition.top}px`}
  >
    <button class="secondary" onclick={() => runSongAction(openScoresModal)}><OpenFileIcon /> Stimmen öffnen</button>
    {#if canManageSongs()}
      <button class="secondary" onclick={() => runSongAction(shareSong)}><MagicLinkIcon /> Magic-Link erstellen</button>
      <button class="secondary" onclick={() => runSongAction(beginSongEdit)}><EditIcon /> Stück bearbeiten</button>
      <button class="warn" onclick={() => runSongAction(removeSong)}><DeleteIcon /> Stück löschen</button>
    {/if}
  </div>
{/if}

{#if me}
  <div class="songs-page-header">
    {#if canManageSongs()}
      <Tabs tabs={songTabs} bind:activeTab={activePageTab} idPrefix="songs" label="Stücke und Sammlungen" onSelect={navigateToSongTab} />
    {/if}
      <div class="songs-toolbar" hidden={activePageTab !== "songs"}>
        {#if canToggleEditorMode()}
          <label class="inline-toggle inline-toggle--filter" style="margin: 0;">
            <input
              type="checkbox"
              checked={editorViewMode}
              onchange={(event) => {
                editorViewMode = event.currentTarget.checked;
                persistEditorModeState(editorViewMode);
                loadAll();
              }}
            />
            <span>{editorViewMode ? "Alle Stücke" : "Nur meine Gruppe"}</span>
          </label>
        {/if}
        <div class="songs-toolbar-actions">
          <details class="toolbar-menu" name="songs-toolbar-menus">
            <summary class="songs-toolbar-action" aria-label={`Nach Gruppen filtern (${selectedGroupIds.length} ausgewählt)`} title="Nach Gruppen filtern">
              <svg aria-hidden="true" viewBox="0 0 24 24">
                <circle cx="9" cy="8" r="3" />
                <path d="M3 20c0-3.1 2.5-5 6-5s6 1.9 6 5M16 5.5a3 3 0 0 1 0 5.8M18 15c1.9.7 3 2.3 3 5" />
              </svg>
              {#if selectedGroupIds.length}
                <span class="toolbar-count" aria-hidden="true">{selectedGroupIds.length}</span>
              {/if}
            </summary>
            <div class="toolbar-menu__panel">
              <strong>Nach Gruppen filtern</strong>
              {#each availableGroups as group (group.id)}
                <label><input type="checkbox" bind:group={selectedGroupIds} value={group.id} /> {group.name}</label>
              {:else}
                <span>Keine Gruppen vorhanden.</span>
              {/each}
            </div>
          </details>
          <details class="toolbar-menu" name="songs-toolbar-menus">
            <summary class="songs-toolbar-action" aria-label="Spalten auswählen" title="Spalten auswählen">
              <svg aria-hidden="true" viewBox="0 0 24 24">
                <rect x="3" y="4" width="18" height="16" rx="2" />
                <path d="M9 4v16M15 4v16" />
              </svg>
            </summary>
            <div class="toolbar-menu__panel">
              <strong>Spalten auswählen</strong>
              {#each songColumns.filter((column) => !fixedSongColumns.includes(column.colId)) as column (column.colId)}
                <label>
                  <input
                    type="checkbox"
                    checked={visibleSongColumns[column.colId] ?? !column.initialHide}
                    onchange={(event) => songGrid.toggleColumn(column.colId, event.currentTarget.checked)}
                  />
                  {column.headerName}
                </label>
              {/each}
            </div>
          </details>
          {#if canManageSongs()}
            <MagicLinkModal bind:this={magicLinkModal} showButton={false} />
            <button
              class="secondary songs-toolbar-action"
              onclick={() => magicLinkModal.open()}
              aria-label="Magic-Link erstellen"
              title="Magic-Link erstellen"
            >
              <MagicLinkIcon />
            </button>
            <NewSongFromPdfModal canManage={canManageSongs()} toolbar={true} />
            <button
              class="secondary songs-toolbar-action"
              aria-label="Neues Stück anlegen"
              title="Neues Stück anlegen"
              onclick={beginSongCreate}
            >
              +
            </button>
          {/if}
        </div>
      </div>
  </div>
  <section
    class="card songs-page"
    id="songs-panel-songs"
    role={canManageSongs() ? "tabpanel" : undefined}
    aria-labelledby={canManageSongs() ? "songs-tab-songs" : undefined}
    hidden={activePageTab !== "songs"}
  >
    <p class="song-search">
      <input aria-label="Stücke filtern" placeholder="Filtern (Name, Tonart, Komponist, Arrangement, Notizen)" bind:value={songFilter} />
    </p>
    <DataGrid rows={filteredSongs} columns={songColumns} onEdit={editSongCell} label="Stücke"
      noRowsText="Keine Stücke gefunden" fixedColumns={fixedSongColumns} fillHeight={true}
      showColumnPicker={false} unpinOnMobile={fixedSongColumns} bind:this={songGrid} bind:visibleColumns={visibleSongColumns} />
  </section>

  {#if canManageSongs()}
    <div
      class="collections-panel"
      id="songs-panel-collections"
      role="tabpanel"
      aria-labelledby="songs-tab-collections"
      tabindex="0"
      hidden={activePageTab !== "collections"}
    >
      {#if activePageTab === "collections"}
        <CollectionsManager onChange={refreshAfterCollectionChange} />
      {/if}
    </div>
  {/if}

  <dialog bind:this={scoresModal} class="app-dialog">
    <div class="row" style="justify-content: space-between; align-items: center;">
      <h3 style="margin: 0;">Stimmen für {activeSong?.name}</h3>
      <button type="button" class="secondary" onclick={closeScoresModal} aria-label="Schließen" title="Schließen">✕</button>
    </div>
    <div class="modal-tabs">
      <button class={modalTab === "scores" ? "tab-active" : "secondary"} onclick={() => switchModalTab("scores")}
        >Verfügbare Stimmen</button
      >
      {#if canManageSongs()}
        <button class={modalTab === "upload" ? "tab-active" : "secondary"} onclick={() => switchModalTab("upload")}
          >PDF hochladen</button
        >
        <button
          class={modalTab === "collections" ? "tab-active" : "secondary"}
          onclick={() => switchModalTab("collections")}
        >
          Sammlungen
        </button>
      {/if}
    </div>

    {#if modalTab === "scores"}
      {#if availableGroups.length > 0}
        <div class="score-group-filter" aria-label="Stimmen nach Gruppen filtern">
          <strong>Nach Gruppen filtern</strong>
          <span class="score-group-filter__hint">Keine Auswahl zeigt alle Stimmen.</span>
          <div class="score-group-filter__options">
            {#each availableGroups as group (group.id)}
              <label>
                <input type="checkbox" bind:group={selectedScoreGroupIds} value={group.id} />
                {group.name}
              </label>
            {/each}
          </div>
        </div>
      {/if}
      {#if filteredActiveSongScores.length === 0 && activeSongScores.length === 0}
        <p>Keine PDF-Stimmen für dieses Stück verfügbar.</p>
      {:else if filteredActiveSongScores.length === 0}
        <p>Keine Stimmen für die ausgewählten Gruppen verfügbar.</p>
      {:else}
        <label class="row" style="gap: 0.4rem; align-items: center;">
          <input type="checkbox" bind:checked={showScorePaths} />
          Pfade anzeigen
        </label>
        <div class="table-wrap">
          <table class="mobile-cards">
            <thead>
              <tr>
                <th>Aktion</th>
                <th>Stimme</th>
                {#if showScorePaths}
                  <th>Pfad</th>
                {/if}
                <th>Kommentar</th>
              </tr>
            </thead>
            <tbody>
              {#each filteredActiveSongScores as score}
                <tr>
                  <td data-label="Aktion">
                    <div class="row" style="gap: 0.5rem; flex-wrap: wrap;">
                      <a
                        href={getScoreDocumentUrl(score.id)}
                        target="_blank"
                        rel="noopener noreferrer"
                        onclick={(event) => openScore(event, score)}
                        class="action-icon action-open"
                        aria-label="PDF öffnen"
                        title="PDF öffnen"
                      >
                        <OpenFileIcon />
                      </a>
                      {#if canManageSongs()}
                        <button type="button" class="secondary" onclick={() => shareScore(score)} aria-label={`Stimme ${score.instrument_name} per Magic-Link teilen`} title="Stimme per Magic-Link teilen"><MagicLinkIcon /></button>
                      {/if}
                      {#if canEditScoreAssignments()}
                        <button
                          class="action-icon action-delete"
                          onclick={() => removeScore(score)}
                          aria-label="PDF löschen"
                          title="PDF löschen"
                        >
                          <DeleteIcon />
                        </button>
                      {/if}
                    </div>
                  </td>
                  <td data-label="Stimme">
                    {#if canEditScoreAssignments() && editingScoreId === score.id}
                      <div class="row" style="gap: 0.5rem; flex-wrap: wrap;">
                        <select
                          id={`score-instrument-${score.id}`}
                          aria-label={`Stimmenzuordnung für ${score.instrument_name}`}
                          bind:value={scoreInstrumentSelection[score.id]}
                          onblur={(event) => saveScoreField(score, "instrument_id", event.currentTarget.value)}
                        >
                          {#each instruments as instrument}
                            <option value={String(instrument.id)}>
                              {instrument.instrument_name} ({instrument.instrument_tuning})
                            </option>
                          {/each}
                        </select>
                      </div>
                    {:else}
                      <div class="row" style="gap: 0.5rem; flex-wrap: wrap;">
                        <span>{score.instrument_name} ({score.instrument_tuning ?? "-"})</span>
                        {#if canEditScoreAssignments()}
                          <button
                            class="secondary"
                            onclick={() => beginScoreInstrumentEdit(score)}
                            aria-label="Stimmenzuordnung bearbeiten"
                            title="Stimmenzuordnung bearbeiten"
                            style="padding: 0.15rem 0.4rem; min-width: 1.8rem; line-height: 1;"
                          >
                            <EditIcon />
                          </button>
                        {/if}
                      </div>
                    {/if}
                  </td>
                  {#if showScorePaths}
                    <td data-label="Pfad">{score.storage_path}</td>
                  {/if}
                  <td data-label="Kommentar">
                    {#if canManageSongs() && editingScoreNotesId === score.id}
                      <div style="min-width: 220px;">
                        <textarea
                          id={`score-notes-${score.id}`}
                          rows="3"
                          bind:value={scoreNotesSelection[score.id]}
                          aria-label={`Kommentar für ${score.instrument_name}`}
                          placeholder="Kommentar zur Stimme"
                          onblur={(event) => saveScoreField(score, "notes", event.currentTarget.value)}
                        ></textarea>
                      </div>
                    {:else}
                      <div class="row" style="gap: 0.5rem; flex-wrap: wrap; align-items: center;">
                        <span>{score.notes?.trim() || "-"}</span>
                        {#if canManageSongs()}
                          <button
                            class="secondary"
                            onclick={() => beginScoreNotesEdit(score)}
                            aria-label={`Kommentar für ${score.instrument_name} bearbeiten`}
                            title="Kommentar bearbeiten"
                            style="padding: 0.15rem 0.4rem; min-width: 1.8rem; line-height: 1;"
                          >
                            <EditIcon />
                          </button>
                        {/if}
                      </div>
                    {/if}
                  </td>
                </tr>
              {/each}
            </tbody>
          </table>
        </div>
      {/if}
    {:else if modalTab === "upload" && canManageSongs()}
      <div class="card">
        <div class="row">
          <div style="flex: 1 1 260px;">
            <label for="upload-default-tuning">Standard-Stimmung für neue Stimmen</label>
            <input id="upload-default-tuning" placeholder="z. B. C oder Bb" bind:value={uploadForm.default_new_instrument_tuning} />
          </div>
          <div
            style="flex: 2 1 420px;"
            class={`drop-zone ${isDragActive ? "active" : ""}`}
            role="region"
            aria-label="PDF Drag-and-Drop Upload-Bereich"
            ondragenter={() => (isDragActive = true)}
            ondragleave={() => (isDragActive = false)}
            ondragover={(event) => event.preventDefault()}
            ondrop={handleDrop}
          >
            <label for="upload-file">PDF-Datei</label>
            <input
              id="upload-file"
              type="file"
              accept=".pdf,application/pdf"
              onchange={handleFileInputChange}
            />
            <p style="margin: 0.5rem 0 0 0;">Datei hier hineinziehen oder per Dateiauswahl wählen.</p>
            {#if uploadForm.file}
              <p style="margin: 0.25rem 0 0 0;"><strong>Ausgewählt:</strong> {uploadForm.file.name}</p>
            {/if}
            {#if uploadStep === "mapping" && uploadPreview}
              <p style="margin: 0.25rem 0 0 0;">
                <strong>PDF eingelesen:</strong> {uploadPreview.chapters.length} Kapitel erkannt ({uploadPreview.page_count}
                Seiten)
              </p>
            {/if}
          </div>
          <div style="flex: 1 1 260px;">
            <label for="upload-notes">Notizen</label>
            <input id="upload-notes" bind:value={uploadForm.notes} />
          </div>
        </div>
        {#if uploadStep === "select"}
          <p style="margin-top: 1rem;">
            <button onclick={readPdfForVoiceAssignment}>PDF einlesen</button>
          </p>
        {:else if uploadPreview}
          <PdfPageEditor preview={uploadPreview} onBlockSelectionChange={handleBlockSelectionChange} bind:regions={pageRegions} bind:confirmed={pagesConfirmed} />
          <label class="mobile-select-all">
            <input
              type="checkbox"
              checked={chapterMappings.length > 0 && chapterMappings.every((mapping) => mapping.include)}
              onchange={(event) => setAllChapterImportSelection(event.currentTarget.checked)}
            />
            Alle Kapitel auswählen
          </label>
          <div class="table-wrap" style="margin-top: 1rem;">
            <table class="mobile-cards">
              <thead>
                <tr>
                  <th>
                    <label style="font-weight: normal;">
                      <input
                        type="checkbox"
                        checked={chapterMappings.length > 0 && chapterMappings.every((mapping) => mapping.include)}
                        onchange={(event) => setAllChapterImportSelection(event.currentTarget.checked)}
                      />
                      Alle
                    </label>
                  </th>
                  <th>Kapitel</th>
                  <th>Seiten</th>
                  <th>Vorschau</th>
                  <th>Zuordnung</th>
                </tr>
              </thead>
              <tbody>
                {#each uploadPreview.chapters as chapter, index (chapter.chapter_index)}
                  <tr>
                    <td data-label="Auswahl">
                      <input type="checkbox" checked={chapterMappings[index].include} onchange={(event) => setChapterImportSelection(chapter.chapter_index, event.currentTarget.checked)} aria-label={`Kapitel ${chapter.original_chapter_title ?? chapter.chapter_title ?? chapter.chapter_index + 1} auswählen`} />
                    </td>
                    <td data-label="Kapitel">{chapter.original_chapter_title ?? chapter.chapter_title ?? `Kapitel ${chapter.chapter_index + 1}`}</td>
                    <td data-label="Seiten">{chapterDisplayRange(chapter)}</td>
                    <td data-label="Vorschau">
                      {#if chapter.top_preview_data_url}
                        <button
                          type="button"
                          class="chapter-preview-thumb"
                          onclick={(event) => openChapterPreview(event, chapter.top_preview_data_url)}
                          aria-label="Vorschau vergrößern"
                          title="Klicken, um die Vorschau zu vergrößern"
                        >
                          <img
                            src={chapter.top_preview_data_url}
                            alt={`Oberer Seitenbereich: ${chapter.original_chapter_title ?? chapter.chapter_title ?? `Kapitel ${chapter.chapter_index + 1}`}`}
                          />
                        </button>
                      {/if}
                    </td>
                    <td data-label="Zuordnung">
                      {#if chapterMappings[index].include}
                        <div>
                          <label style="font-weight: normal;">
                            <input type="checkbox" bind:checked={chapterMappings[index].use_new_instrument} />
                            Neue Stimme anlegen
                          </label>
                        </div>
                        {#if chapterMappings[index].use_new_instrument}
                          <input
                            style="margin-top: 0.25rem;"
                            placeholder="Neue Stimme"
                            bind:value={chapterMappings[index].new_instrument_name}
                          />
                          <input
                            style="margin-top: 0.25rem;"
                            placeholder="Stimmung"
                            bind:value={chapterMappings[index].new_instrument_tuning}
                          />
                        {:else}
                          <select style="margin-top: 0.25rem;" bind:value={chapterMappings[index].instrument_id}>
                            <option value="">-- bitte wählen --</option>
                            {#each instruments as instrument}
                              <option value={String(instrument.id)}>
                                {instrument.instrument_name} ({instrument.instrument_tuning})
                              </option>
                            {/each}
                          </select>
                        {/if}
                        {#if uploadPreview.chapters[index]?.suggested_instrument_name}
                          <span class="mapping-hint">
                            Vorschlag: {uploadPreview.chapters[index].suggested_instrument_name}
                            {#if uploadPreview.chapters[index].suggested_instrument_tuning}
                              ({uploadPreview.chapters[index].suggested_instrument_tuning})
                            {/if}
                          </span>
                        {/if}
                      {:else}
                        <span>-</span>
                      {/if}
                    </td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
          <p style="margin-top: 1rem;">
            <button onclick={uploadPdf}>PDF hochladen</button>
          </p>
        {/if}
      </div>
    {:else if modalTab === "collections" && canManageSongs()}
      <div class="card">
        <h4>Sammlungen für dieses Stück</h4>
        <p>
          Sammlungen anlegen, umbenennen und löschen erfolgt im Tab
          <a href="/songs?tab=collections" onclick={closeScoresModal}>Sammlungen</a>.
        </p>
        {#if collections.length === 0}
          <p>Noch keine Sammlungen vorhanden.</p>
        {:else}
          <div class="row" style="margin-bottom: 1rem;">
            {#each collections as collection}
              <label style="min-width: 220px;">
                <input type="checkbox" bind:group={selectedSongCollectionIds} value={collection.id} />
                {collection.name}
              </label>
            {/each}
          </div>
          <p><button onclick={saveSongCollections}>Zuordnung speichern</button></p>
        {/if}
      </div>
    {/if}
  </dialog>
{/if}

<dialog
  bind:this={chapterPreviewDialog}
  class="chapter-preview-dialog"
  aria-label="Vergrößerte Stimmvorschau"
  onclick={(event) => {
    if (event.target === event.currentTarget) closeChapterPreview(event);
  }}
  onclose={() => (chapterPreviewImage = null)}
>
  <div class="chapter-preview-dialog__content">
    <button type="button" class="secondary" onclick={closeChapterPreview} aria-label="Schließen">✕</button>
    {#if chapterPreviewImage}
      <img src={chapterPreviewImage} alt="Vergrößerte Vorschau des oberen Seitenbereichs" />
    {/if}
  </div>
</dialog>

{#if canManageSongs() && showSongModal}
  <dialog bind:this={songModal} class="app-dialog form-dialog" onclose={() => showSongModal && closeSongModal()}>
    <div class="row" style="justify-content: space-between; align-items: center;">
      <h3 style="margin: 0;">{songFormMode === "edit" ? "Stück bearbeiten" : "Neues Stück anlegen"}</h3>
      <button type="button" class="secondary" onclick={closeSongModal} aria-label="Schließen" title="Schließen">✕</button>
    </div>
    <div class="card" style="margin-top: 1rem;">
      <div class="row">
        <div style="flex: 1 1 220px;">
          <label for="song-name">Name</label>
          <input id="song-name" bind:value={songForm.name} />
        </div>
        <div style="flex: 1 1 160px;">
          <label for="song-tune">Tonart</label>
          <input id="song-tune" bind:value={songForm.tune} />
        </div>
        <div style="flex: 1 1 220px;">
          <label for="song-composer">Komponist</label>
          <input id="song-composer" bind:value={songForm.composer} />
        </div>
      </div>
      <div class="row" style="margin-top: 1rem;">
        <div style="flex: 1 1 220px;">
          <label for="song-arrangement">Arrangement</label>
          <input id="song-arrangement" bind:value={songForm.arrangement} />
        </div>
        <div style="flex: 1 1 220px;">
          <label for="song-publisher">Verlag</label>
          <input id="song-publisher" bind:value={songForm.publisher} />
        </div>
        <div style="flex: 1 1 160px;">
          <label for="song-length">Länge</label>
          <input id="song-length" type="time" step="1" bind:value={songForm.length} />
        </div>
      </div>
      <div class="row" style="margin-top: 1rem;">
        <div style="flex: 1 1 220px;">
          <label for="song-ensemble">Besetzung</label>
          <select id="song-ensemble" bind:value={songForm.ensemble_id}>
            <option value="">Keine Auswahl</option>
            {#each songMetadata.ensembles as ensemble}
              <option value={String(ensemble.id)}>{ensemble.name}</option>
            {/each}
          </select>
        </div>
        <div style="flex: 1 1 220px;">
          <label for="song-kind">Art des Stücks</label>
          <select id="song-kind" bind:value={songForm.kind_of_song_id}>
            <option value="">Keine Auswahl</option>
            {#each songMetadata.kinds as kind}
              <option value={String(kind.id)}>{kind.name}</option>
            {/each}
          </select>
        </div>
        <div style="flex: 1 1 220px;">
          <label for="song-difficulty">Schwierigkeitsgrad</label>
          <select id="song-difficulty" bind:value={songForm.difficulty_level_id}>
            <option value="">Keine Auswahl</option>
            {#each songMetadata.difficulty_levels as level}
              <option value={String(level.id)}>{level.name}</option>
            {/each}
          </select>
        </div>
      </div>
      <div class="row" style="margin-top: 1rem;">
        <div style="flex: 1 1 220px;">
          <label for="song-rhythm">Rhythmus</label>
          <select id="song-rhythm" bind:value={songForm.song_rythm_id}>
            <option value="">Keine Auswahl</option>
            {#each songMetadata.rhythms as rhythm}
              <option value={String(rhythm.id)}>{rhythm.name}</option>
            {/each}
          </select>
        </div>
        <div style="flex: 1 1 220px;">
          <label for="song-storage">Physischer Aufbewahrungsort</label>
          <select id="song-storage" bind:value={songForm.physical_storage_id}>
            <option value="">Keine Auswahl</option>
            {#each songMetadata.physical_storages as storage}
              <option value={String(storage.id)}>{storage.storage_path || storage.notes || `#${storage.id}`}</option>
            {/each}
          </select>
        </div>
        <div style="flex: 1 1 220px;">
          <label for="song-notes">Notizen</label>
          <input id="song-notes" bind:value={songForm.notes} />
        </div>
      </div>
      <div class="row" style="margin-top: 1rem;">
        <label style="min-width: 220px;">
          <input type="checkbox" bind:checked={songForm.score_completed} />
          Notenmaterial vollständig
        </label>
        <label style="min-width: 220px;">
          <input type="checkbox" bind:checked={songForm.song_with_solo} />
          Stück enthält ein Solo
        </label>
      </div>
      <p style="margin-top: 1rem;">
        <button onclick={saveSong} aria-label={songFormMode === "edit" ? "Änderungen speichern" : "Stück anlegen"} title={songFormMode === "edit" ? "Änderungen speichern" : "Stück anlegen"}><SaveIcon /> {songFormMode === "edit" ? "Speichern" : "Anlegen"}</button>
        <button class="secondary" onclick={resetSongForm} aria-label="Formular zurücksetzen" title="Formular zurücksetzen">↺ Zurücksetzen</button>
      </p>
    </div>
  </dialog>
{/if}
