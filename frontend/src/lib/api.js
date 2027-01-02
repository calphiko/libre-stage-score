export const API_URL = (import.meta.env.VITE_API_URL ?? "").replace(/\/+$/, "");

let csrfTokenCache = null;
let refreshPromise = null;

function apiUrl(path) {
  return `${API_URL}${path}`;
}

async function fetchApi(url, options) {
  try {
    return await fetch(url, options);
  } catch (error) {
    if (error instanceof TypeError) {
      const instance = API_URL || (typeof window !== "undefined" ? window.location.origin : "der aktuellen Adresse");
      throw new Error(`Die Instanz unter ${instance} ist nicht erreichbar. Prüfe Netzwerk und API-Konfiguration.`);
    }
    throw error;
  }
}

function notifyAuthChanged() {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent("auth:changed"));
}

function getCookieValue(name) {
  if (typeof document === "undefined") return null;
  const value = `; ${document.cookie}`;
  const parts = value.split(`; ${name}=`);
  if (parts.length !== 2) return null;
  return parts.pop().split(";").shift() ?? null;
}

function rememberCsrfToken(value) {
  if (!value || typeof value !== "string") return;
  csrfTokenCache = value.trim() || null;
}

function currentCsrfToken() {
  const fromCookie = getCookieValue("csrf_token");
  if (fromCookie) {
    rememberCsrfToken(fromCookie);
    return fromCookie;
  }
  return csrfTokenCache;
}

async function ensureCsrfToken() {
  const current = currentCsrfToken();
  if (current) return current;
  const res = await fetchApi(apiUrl("/csrf"), { credentials: "include" });
  if (!res.ok) return null;
  const data = await res.json().catch(() => ({}));
  rememberCsrfToken(data.csrf_token);
  return currentCsrfToken();
}

async function fetchWithAuth(url, options = {}) {
  const requestOptions = {
    ...options,
    credentials: "include",
    headers: { ...(options.headers ?? {}) },
  };
  const method = (requestOptions.method ?? "GET").toUpperCase();
  if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
    const token = await ensureCsrfToken();
    if (token) requestOptions.headers["X-CSRF-Token"] = token;
  }

  let res = await fetchApi(url, requestOptions);
  if (res.status === 401) {
    if (!refreshPromise) {
      refreshPromise = fetchApi(apiUrl("/refresh"), {
        method: "POST",
        credentials: "include",
      })
        .then(async (refresh) => {
          if (!refresh.ok) return false;
          const refreshed = await refresh.json().catch(() => ({}));
          rememberCsrfToken(refreshed.csrf_token);
          return true;
        })
        .finally(() => {
          refreshPromise = null;
        });
    }

    if (await refreshPromise) {
      if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
        const token = currentCsrfToken();
        if (token) requestOptions.headers["X-CSRF-Token"] = token;
      }
      res = await fetchApi(url, requestOptions);
    }
  }

  if (res.status === 401) {
    throw new Error("Nicht eingeloggt");
  }

  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    const detail = Array.isArray(body.detail)
      ? body.detail.map((item) => `${item.loc?.slice(1).join(".") || "Eingabe"}: ${item.msg}`).join("; ")
      : body.detail;
    throw new Error(detail ?? "Anfrage fehlgeschlagen");
  }
  return res;
}

export async function login(username, password) {
  const res = await fetchApi(apiUrl("/login"), {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail ?? "Login fehlgeschlagen");
  }
  const payload = await res.json();
  rememberCsrfToken(payload.csrf_token);
  notifyAuthChanged();
  return payload;
}

export async function logout() {
  const headers = { "Content-Type": "application/json" };
  const token = await ensureCsrfToken();
  if (token) headers["X-CSRF-Token"] = token;
  const res = await fetchApi(apiUrl("/logout"), {
    method: "POST",
    credentials: "include",
    headers,
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail ?? "Logout fehlgeschlagen");
  }
  notifyAuthChanged();
}

export async function getUser() {
  const res = await fetchWithAuth(`${API_URL}/me`, { method: "GET" });
  return res.json();
}

export async function getUserList() {
  const res = await fetchWithAuth(`${API_URL}/user_list`, { method: "GET" });
  return res.json();
}

export async function updateUser(data) {
  const res = await fetchWithAuth(`${API_URL}/update_user`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function changePasswordByUser(data) {
  const res = await fetchWithAuth(`${API_URL}/change_password`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function adminGetAllUsers() {
  const res = await fetchWithAuth(`${API_URL}/admin/users`, { method: "GET" });
  return res.json();
}

export async function adminCreateUser(data) {
  const res = await fetchWithAuth(`${API_URL}/admin/users`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function adminUpdateUser(data) {
  const res = await fetchWithAuth(`${API_URL}/admin/users/${data.id}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function adminDeactivateUser(userId) {
  const res = await fetchWithAuth(`${API_URL}/admin/users/${userId}`, {
    method: "DELETE",
    headers: { "Content-Type": "application/json" },
  });
  return res.json();
}

export async function adminActivateUser(userId) {
  const res = await fetchWithAuth(`${API_URL}/admin/users/${userId}/activate`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
  });
  return res.json();
}

export async function triggerSendPwResetToken(userId) {
  const res = await fetchWithAuth(`${API_URL}/admin/trigger_password_reset/${userId}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
  });
  return res.json();
}

export async function getEmailSettings() {
  const res = await fetchWithAuth(`${API_URL}/admin/email-settings`);
  return res.json();
}

export async function saveEmailSettings(data) {
  const res = await fetchWithAuth(`${API_URL}/admin/email-settings`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function testEmailSettings(recipient) {
  const res = await fetchWithAuth(`${API_URL}/admin/email-settings/test`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ recipient }),
  });
  return res.json();
}

export async function getInstruments(view = "user") {
  const params = new URLSearchParams({ view });
  const res = await fetchWithAuth(`${API_URL}/admin/instruments?${params.toString()}`, { method: "GET" });
  return res.json();
}

export async function createInstrument(data) {
  const res = await fetchWithAuth(`${API_URL}/admin/instruments`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function updateInstrument(instrumentId, data) {
  const res = await fetchWithAuth(`${API_URL}/admin/instruments/${instrumentId}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function deleteInstrument(instrumentId) {
  const res = await fetchWithAuth(`${API_URL}/admin/instruments/${instrumentId}`, {
    method: "DELETE",
    headers: { "Content-Type": "application/json" },
  });
  return res.json();
}

export async function getGroups() {
  const res = await fetchWithAuth(`${API_URL}/admin/groups`, { method: "GET" });
  return res.json();
}

export async function createGroup(data) {
  const res = await fetchWithAuth(`${API_URL}/admin/groups`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function updateGroup(groupId, data) {
  const res = await fetchWithAuth(`${API_URL}/admin/groups/${groupId}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function deleteGroup(groupId) {
  const res = await fetchWithAuth(`${API_URL}/admin/groups/${groupId}`, {
    method: "DELETE",
    headers: { "Content-Type": "application/json" },
  });
  return res.json();
}

export async function getAssignableUsers() {
  const res = await fetchWithAuth(`${API_URL}/admin/users/assignable`, { method: "GET" });
  return res.json();
}

export async function getUserGroups(userId) {
  const res = await fetchWithAuth(`${API_URL}/admin/users/${userId}/groups`, { method: "GET" });
  return res.json();
}

export async function updateUserGroups(userId, groupIds) {
  const res = await fetchWithAuth(`${API_URL}/admin/users/${userId}/groups`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ group_ids: groupIds }),
  });
  return res.json();
}

export async function getGroupInstruments(groupId) {
  const res = await fetchWithAuth(`${API_URL}/admin/groups/${groupId}/instruments`, { method: "GET" });
  return res.json();
}

export async function updateGroupInstruments(groupId, instrumentIds, notes = null) {
  const res = await fetchWithAuth(`${API_URL}/admin/groups/${groupId}/instruments`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ instrument_ids: instrumentIds, notes }),
  });
  return res.json();
}

export async function getCollections() {
  const res = await fetchWithAuth(`${API_URL}/admin/collections`, { method: "GET" });
  return res.json();
}

export async function getSongMetadata() {
  const res = await fetchWithAuth(`${API_URL}/admin/song-metadata`, { method: "GET" });
  return res.json();
}

export async function createSongMetadata(category, data) {
  const res = await fetchWithAuth(`${API_URL}/admin/song-metadata/${category}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function updateSongMetadata(category, itemId, data) {
  const res = await fetchWithAuth(`${API_URL}/admin/song-metadata/${category}/${itemId}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function deleteSongMetadata(category, itemId) {
  const res = await fetchWithAuth(`${API_URL}/admin/song-metadata/${category}/${itemId}`, {
    method: "DELETE",
  });
  return res.json();
}

export async function createCollection(data) {
  const res = await fetchWithAuth(`${API_URL}/admin/collections`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function updateCollection(collectionId, data) {
  const res = await fetchWithAuth(`${API_URL}/admin/collections/${collectionId}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function deleteCollection(collectionId) {
  const res = await fetchWithAuth(`${API_URL}/admin/collections/${collectionId}`, {
    method: "DELETE",
    headers: { "Content-Type": "application/json" },
  });
  return res.json();
}

export async function getUserInstruments(userId) {
  const res = await fetchWithAuth(`${API_URL}/admin/users/${userId}/instruments`, { method: "GET" });
  return res.json();
}

export async function assignUserInstruments(userId, instrumentIds, notes = null) {
  const res = await fetchWithAuth(`${API_URL}/admin/users/${userId}/instruments`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ instrument_ids: instrumentIds, notes }),
  });
  return res.json();
}

export async function removeUserInstrument(userId, instrumentId) {
  const res = await fetchWithAuth(`${API_URL}/admin/users/${userId}/instruments/${instrumentId}`, {
    method: "DELETE",
    headers: { "Content-Type": "application/json" },
  });
  return res.json();
}

export async function getSongs(view = "editor") {
  const params = new URLSearchParams({ view });
  const res = await fetchWithAuth(`${API_URL}/admin/songs?${params.toString()}`, { method: "GET" });
  return res.json();
}

export async function createSong(data) {
  const res = await fetchWithAuth(`${API_URL}/admin/songs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function updateSong(songId, data) {
  const res = await fetchWithAuth(`${API_URL}/admin/songs/${songId}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function patchSong(songId, data) {
  const res = await fetchWithAuth(`${API_URL}/admin/songs/${songId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function deleteSong(songId) {
  const res = await fetchWithAuth(`${API_URL}/admin/songs/${songId}`, {
    method: "DELETE",
    headers: { "Content-Type": "application/json" },
  });
  return res.json();
}

export async function updateSongCollections(songId, collectionIds) {
  const res = await fetchWithAuth(`${API_URL}/admin/songs/${songId}/collections`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ collection_ids: collectionIds }),
  });
  return res.json();
}

export async function getScores(songId = null, view = "editor") {
  const params = new URLSearchParams({ view });
  if (songId !== null && songId !== undefined) params.set("song_id", String(songId));
  const url = `${API_URL}/admin/scores?${params.toString()}`;
  const res = await fetchWithAuth(url, { method: "GET" });
  return res.json();
}

export async function createScore(data) {
  const res = await fetchWithAuth(`${API_URL}/admin/scores`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function updateScore(scoreId, data) {
  const res = await fetchWithAuth(`${API_URL}/admin/scores/${scoreId}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function deleteScore(scoreId) {
  const res = await fetchWithAuth(`${API_URL}/admin/scores/${scoreId}`, {
    method: "DELETE",
    headers: { "Content-Type": "application/json" },
  });
  return res.json();
}

export async function uploadScorePdf(songId, file, options = {}) {
  const { instrumentId = null, instrumentName = null, instrumentTuning = null, notes = null } = options;
  const formData = new FormData();
  formData.append("song_id", String(songId));
  if (instrumentId !== null && instrumentId !== undefined) {
    formData.append("instrument_id", String(instrumentId));
  }
  if (instrumentName) {
    formData.append("instrument_name", instrumentName);
  }
  if (instrumentTuning) {
    formData.append("instrument_tuning", instrumentTuning);
  }
  formData.append("file", file);
  if (notes) formData.append("notes", notes);

  const res = await fetchWithAuth(`${API_URL}/admin/scores/upload`, {
    method: "POST",
    body: formData,
  });
  return res.json();
}

export async function previewScorePdfUpload(songId, file) {
  const formData = new FormData();
  formData.append("song_id", String(songId));
  formData.append("file", file);
  const res = await fetchWithAuth(`${API_URL}/admin/scores/upload/preview`, {
    method: "POST",
    body: formData,
  });
  return res.json();
}

export async function mergeNewSongPdfs(files) {
  const formData = new FormData();
  for (const file of files) formData.append("files", file);
  const res = await fetchWithAuth(`${API_URL}/admin/songs/upload/merge`, {
    method: "POST",
    body: formData,
  });
  return res.blob();
}

export async function previewNewSongPdfUpload(file) {
  const formData = new FormData();
  formData.append("file", file);
  const res = await fetchWithAuth(`${API_URL}/admin/songs/upload/preview`, {
    method: "POST",
    body: formData,
  });
  return res.json();
}

export async function getLocalPdfSuggestions(data) {
  const res = await fetchWithAuth(`${API_URL}/admin/songs/upload/suggestions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function commitLocalSongPdfUpload(file, data) {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("data", JSON.stringify(data));
  const res = await fetchWithAuth(`${API_URL}/admin/songs/upload/commit-file`, {
    method: "POST",
    body: formData,
  });
  return res.json();
}

export async function commitScorePdfUpload(data) {
  const res = await fetchWithAuth(`${API_URL}/admin/scores/upload/commit`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function commitNewSongPdfUpload(data) {
  const res = await fetchWithAuth(`${API_URL}/admin/songs/upload/commit`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function getStorageStatus() {
  const res = await fetchWithAuth(`${API_URL}/admin/storage/status`, { method: "GET" });
  return res.json();
}

export async function getSyncStatus() {
  const res = await fetchWithAuth(apiUrl("/admin/sync/status"), { method: "GET" });
  return res.json();
}

export async function getSyncConflicts() {
  const res = await fetchWithAuth(apiUrl("/admin/sync/conflicts"), { method: "GET" });
  return res.json();
}

export async function resolveSyncConflict(conflictId, resolution = "Manuell geprüft") {
  const res = await fetchWithAuth(apiUrl(`/admin/sync/conflicts/${conflictId}/resolve`), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ resolution }),
  });
  return res.json();
}

export async function createSyncPeer(data) {
  const res = await fetchWithAuth(apiUrl("/admin/sync/peers"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function updateSyncPeer(peerId, data) {
  const res = await fetchWithAuth(apiUrl(`/admin/sync/peers/${peerId}`), {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function deleteSyncPeer(peerId) {
  const res = await fetchWithAuth(apiUrl(`/admin/sync/peers/${peerId}`), { method: "DELETE" });
  return res.json();
}

export async function isSetupRequired() {
  const res = await fetch(apiUrl("/setup/status"), { headers: { Accept: "application/json" } });
  if (!res.ok) return false;
  return (await res.json()).setup_required === true;
}

export async function pairSpoke(hubUrl, code) {
  const res = await fetchApi(apiUrl("/setup/pair"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ hub_url: hubUrl, code }),
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail || "Kopplung fehlgeschlagen");
  }
}

// The local service restarts into the full application after pairing.
export async function waitForApp() {
  for (let attempt = 0; attempt < 60; attempt += 1) {
    const res = await fetch(apiUrl("/health")).catch(() => null);
    if (res?.ok) return;
    await new Promise((resolve) => setTimeout(resolve, 1000));
  }
  throw new Error("Die Anwendung startet nicht; bitte neu öffnen");
}

export async function createPairingCode() {
  const res = await fetchWithAuth(apiUrl("/admin/sync/pairing-codes"), { method: "POST" });
  return res.json();
}

export async function getSyncBlobStatus() {
  const res = await fetchWithAuth(apiUrl("/admin/sync/blobs"), { method: "GET" });
  return res.json();
}

export async function rescrapeStorage() {
  const res = await fetchWithAuth(`${API_URL}/admin/storage/rescrape`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
  });
  return res.json();
}

export function getScoreDocumentUrl(scoreId) {
  return apiUrl(`/scores/${scoreId}/document`);
}

export async function openScoreInSystemViewer(scoreId) {
  await fetchWithAuth(apiUrl(`/desktop/scores/${scoreId}/open`), { method: "POST" });
}

export async function createMagicLink(data) {
  const res = await fetchWithAuth(apiUrl("/magic-links"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function getMagicLinks() {
  const res = await fetchWithAuth(apiUrl("/magic-links"), { method: "GET" });
  return res.json();
}

export async function revokeMagicLink(linkId) {
  const res = await fetchWithAuth(apiUrl(`/magic-links/${linkId}`), { method: "DELETE" });
  return res.json();
}

export async function updateMagicLink(linkId, data) {
  const res = await fetchWithAuth(apiUrl(`/magic-links/${linkId}`), {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function copyMagicLink(linkId) {
  const res = await fetchWithAuth(apiUrl(`/magic-links/${linkId}/copy`), {
    method: "POST",
  });
  return res.json();
}

export async function getMagicLinkAccess(linkId) {
  const res = await fetchWithAuth(apiUrl(`/magic-links/${linkId}/access`), { method: "GET" });
  return res.json();
}

const MAGIC_LINK_SESSION_KEY = "magic-link-token";

export function setMagicLinkToken(token) {
  if (typeof window !== "undefined" && token) window.sessionStorage.setItem(MAGIC_LINK_SESSION_KEY, token);
}

export function getMagicLinkToken() {
  if (typeof window === "undefined") return null;
  return window.sessionStorage.getItem(MAGIC_LINK_SESSION_KEY);
}

export function clearMagicLinkToken() {
  if (typeof window !== "undefined") window.sessionStorage.removeItem(MAGIC_LINK_SESSION_KEY);
}

async function fetchShare(path, options = {}) {
  const token = getMagicLinkToken();
  if (!token) throw new Error("Magic-Link-Kontext ist nicht verfügbar.");
  const res = await fetchApi(apiUrl(path), {
    ...options,
    headers: {
      ...(options.headers ?? {}),
      Authorization: `Bearer ${token}`,
    },
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail ?? "Freigabe ist nicht verfügbar.");
  }
  return res;
}

export async function redeemMagicLink(token) {
  const res = await fetchApi(apiUrl("/magic-links/redeem"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token }),
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail ?? "Ungültiger oder abgelaufener Magic-Link.");
  }
  setMagicLinkToken(token);
  return res.json();
}

export async function getMagicLinkSession() {
  const res = await fetchShare("/magic-links/session");
  return res.json();
}

export async function getSharedCollections() {
  return (await fetchShare("/magic-links/collections")).json();
}

export async function getSharedSongs() {
  return (await fetchShare("/magic-links/songs")).json();
}

export async function getSharedSong(songId) {
  return (await fetchShare(`/magic-links/songs/${songId}`)).json();
}

export async function getSharedScores(songId = null) {
  const suffix = songId == null ? "" : `?song_id=${encodeURIComponent(songId)}`;
  return (await fetchShare(`/magic-links/scores${suffix}`)).json();
}

export async function getSharedScoreDocument(scoreId, operationId) {
  const suffix = operationId ? `?operation_id=${encodeURIComponent(operationId)}` : "";
  return fetchShare(`/magic-links/scores/${scoreId}/document${suffix}`);
}

export async function verifyPwResetToken(resetToken) {
  const res = await fetchApi(apiUrl("/password_reset/verify_reset_token"), {
    method: "GET",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${resetToken}`,
    },
  });
  if (!res.ok) throw new Error("Ungültiger oder abgelaufener Reset-Token");
  return res.json();
}

export async function resetPassword(resetToken, newPassword) {
  const res = await fetchApi(apiUrl("/password_reset/new_password"), {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${resetToken}`,
    },
    body: JSON.stringify({ new_password: newPassword }),
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail ?? "Passwort zurücksetzen fehlgeschlagen");
  }
  return res.json();
}
