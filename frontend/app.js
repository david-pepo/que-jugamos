const state = {
  user: null,
  groups: [],
  invites: [],
  customGames: [],
  currentGroupId: Number(localStorage.getItem("active_group_id")) || null,
  commonGames: [],
  hasCalculated: false,
  winnerKey: null,
  steamFriends: [],
  friendsLoaded: false,
};

// --- Helpers ---
function escapeHtml(str) {
  return String(str ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  }[ch]));
}

function isSafeHttpUrl(url) {
  return typeof url === "string" && /^https?:\/\//i.test(url.trim());
}

function showToast(message, type = "ok") {
  const container = document.getElementById("toastContainer");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => el.remove(), 3600);
}

async function api(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  let data = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (!res.ok) {
    throw new Error(data?.detail || `Error HTTP ${res.status}`);
  }
  return data;
}

function avatarHtml(url, name) {
  if (url) {
    return `<img class="avatar" src="${escapeHtml(url)}" alt="${escapeHtml(name)}" />`;
  }
  const initial = (name || "?").trim().charAt(0).toUpperCase();
  return `<span class="avatar">${escapeHtml(initial)}</span>`;
}

function getActiveGroup() {
  return state.groups.find((g) => g.id === state.currentGroupId) || null;
}

function setActiveGroup(groupId) {
  state.currentGroupId = groupId;
  if (groupId) {
    localStorage.setItem("active_group_id", String(groupId));
  } else {
    localStorage.removeItem("active_group_id");
  }
  state.commonGames = [];
  state.customGames = [];
  state.hasCalculated = false;
  state.winnerKey = null;
  resetResultsView();
}

// --- Inicialización y links de invitación ---
async function init() {
  const params = new URLSearchParams(window.location.search);
  const joinFromUrl = params.get("join");
  if (joinFromUrl) {
    sessionStorage.setItem("pending_join_code", joinFromUrl.trim().toUpperCase());
  }

  try {
    const auth = await api("/auth/me");
    if (!auth.authenticated) {
      renderLoginView();
      return;
    }
    state.user = auth.user;
    renderUserbar();

    const pendingCode = sessionStorage.getItem("pending_join_code");
    if (pendingCode) {
      sessionStorage.removeItem("pending_join_code");
      history.replaceState(null, "", "/");
      try {
        const joined = await api(`/api/groups/join/${encodeURIComponent(pendingCode)}`, {
          method: "POST",
        });
        setActiveGroup(joined.id);
        showToast(`Te uniste al grupo "${joined.name}"`);
      } catch (err) {
        showToast(`No se pudo usar la invitación: ${err.message}`, "err");
      }
    }

    document.getElementById("loginView").classList.add("hidden");
    document.getElementById("appView").classList.remove("hidden");

    if (!state.user.steam_id) {
      document.getElementById("missingSteamCard").classList.remove("hidden");
    }

    await Promise.all([loadInvites(), loadGroups()]);
  } catch (err) {
    showToast(`Error conectando con el servidor: ${err.message}`, "err");
  }
}

function renderLoginView() {
  document.getElementById("loginView").classList.remove("hidden");
  document.getElementById("appView").classList.add("hidden");
  document.getElementById("userbar").innerHTML = "";

  const pendingCode = sessionStorage.getItem("pending_join_code");
  const banner = document.getElementById("inviteBanner");
  if (pendingCode) {
    banner.textContent = `Te invitaron a un grupo (código ${pendingCode}). Inicia sesión con Discord para unirte automáticamente.`;
    banner.classList.remove("hidden");
  }
}

function renderUserbar() {
  const u = state.user;
  document.getElementById("userbar").innerHTML = `
    <div class="user-chip">
      ${avatarHtml(u.avatar_url, u.username)}
      <div class="user-meta">
        <strong>${escapeHtml(u.username)}</strong>
        <span>${u.steam_id ? `Steam: ${escapeHtml(u.steam_id)}` : "Sin Steam vinculado"}</span>
      </div>
    </div>
    <button id="btnLogout" class="btn btn-secondary btn-sm">Salir</button>
  `;

  document.getElementById("btnLogout").onclick = async () => {
    await api("/auth/logout", { method: "POST" });
    state.user = null;
    location.href = "/";
  };
}

// --- Invitaciones pendientes ---
async function loadInvites() {
  const data = await api("/api/invites");
  state.invites = data.invites || [];
  renderInvites();
}

function renderInvites() {
  const card = document.getElementById("invitesCard");
  const list = document.getElementById("invitesList");
  const counter = document.getElementById("invitesCounter");

  if (!state.invites.length) {
    card.classList.add("hidden");
    return;
  }

  card.classList.remove("hidden");
  counter.textContent = `${state.invites.length}`;

  list.innerHTML = state.invites
    .map(
      (inv) => `
      <div class="invite-row">
        <div>
          <strong>${escapeHtml(inv.group_name)}</strong>
          <div class="muted" style="font-size:0.82rem;">
            Te invitó ${escapeHtml(inv.owner_name)} · ${inv.member_count} miembro${inv.member_count === 1 ? "" : "s"}
          </div>
        </div>
        <div class="row">
          <button class="btn btn-accent btn-sm" onclick="acceptInvite(${inv.member_id})">✓ Aceptar</button>
          <button class="btn btn-danger btn-sm" onclick="rejectInvite(${inv.member_id})">✕ Rechazar</button>
        </div>
      </div>
    `
    )
    .join("");
}

window.acceptInvite = async (memberId) => {
  try {
    const group = await api(`/api/invites/${memberId}/accept`, { method: "POST" });
    state.invites = state.invites.filter((i) => i.member_id !== memberId);
    renderInvites();

    const idx = state.groups.findIndex((g) => g.id === group.id);
    if (idx === -1) state.groups.push(group);
    else state.groups[idx] = group;

    setActiveGroup(group.id);
    renderGroups();
    await loadCustomGames();
    showToast(`Te uniste a "${group.name}"`);
  } catch (err) {
    showToast(err.message, "err");
  }
};

window.rejectInvite = async (memberId) => {
  try {
    await api(`/api/invites/${memberId}/reject`, { method: "POST" });
    state.invites = state.invites.filter((i) => i.member_id !== memberId);
    renderInvites();
    showToast("Invitación rechazada");
  } catch (err) {
    showToast(err.message, "err");
  }
};

// --- Grupos ---
async function loadGroups() {
  const data = await api("/api/groups");
  state.groups = data.groups || [];

  if (state.groups.length && !state.groups.some((g) => g.id === state.currentGroupId)) {
    setActiveGroup(state.groups[0].id);
  } else if (!state.groups.length) {
    setActiveGroup(null);
  }

  renderGroups();
  if (state.currentGroupId) {
    await loadCustomGames();
  }
}

function closeGroupPanels() {
  document.getElementById("createGroupForm").classList.add("hidden");
  document.getElementById("joinGroupForm").classList.add("hidden");
}

function renderGroups() {
  const noGroups = document.getElementById("noGroupsState");
  const toolbar = document.getElementById("groupToolbar");
  const grid = document.getElementById("workspaceGrid");
  const customCard = document.getElementById("customGamesCard");

  if (!state.groups.length) {
    noGroups.classList.remove("hidden");
    toolbar.classList.add("hidden");
    grid.classList.add("hidden");
    customCard.classList.add("hidden");
    return;
  }

  noGroups.classList.add("hidden");
  toolbar.classList.remove("hidden");
  grid.classList.remove("hidden");
  customCard.classList.remove("hidden");

  const select = document.getElementById("groupSelect");
  select.innerHTML = state.groups
    .map((g) => {
      const acceptedCount = g.members.filter((m) => m.status === "accepted").length;
      return `<option value="${g.id}" ${g.id === state.currentGroupId ? "selected" : ""}>${escapeHtml(g.name)} (${acceptedCount})</option>`;
    })
    .join("");

  const active = getActiveGroup();
  document.getElementById("inviteCodeText").textContent = active.invite_code;

  const isOwner = active.owner_id === state.user.id;
  document.getElementById("btnDeleteGroup").classList.toggle("hidden", !isOwner);
  document.getElementById("btnLeaveGroup").classList.toggle("hidden", isOwner);

  renderMembers();
  if (state.friendsLoaded) renderSteamFriends();
}

// --- Miembros ---
function renderMembers() {
  const group = getActiveGroup();
  if (!group) return;

  const accepted = group.members.filter((m) => m.status === "accepted");
  const pending = group.members.filter((m) => m.status === "pending");

  const inCallCount = accepted.filter((m) => m.in_call).length;
  document.getElementById("inCallCounter").textContent = `${inCallCount} en llamada`;

  const list = document.getElementById("memberList");
  if (!group.members.length) {
    list.innerHTML = `<div class="empty-mini">Este grupo aún no tiene miembros.</div>`;
    return;
  }

  const acceptedHtml = accepted
    .map((m) => {
      const isGroupOwner = m.user_id === group.owner_id;
      return `
        <div class="member-item ${m.in_call ? "is-in-call" : ""}">
          ${avatarHtml(m.avatar_url, m.display_name)}
          <div class="member-info">
            <div class="member-name">
              <span>${escapeHtml(m.display_name)}</span>
              ${m.in_call ? `<span class="badge-call">En llamada</span>` : ""}
            </div>
            <div class="member-sub">${m.steam_id ? `SteamID: ${escapeHtml(m.steam_id)}` : "Sin SteamID"}</div>
          </div>
          <label class="toggle" title="Marcar en llamada">
            <input type="checkbox" ${m.in_call ? "checked" : ""} onchange="toggleMember(${m.id})" />
            <span class="slider"></span>
          </label>
          ${
            isGroupOwner
              ? ""
              : `<button class="btn btn-ghost btn-sm" title="Quitar del grupo" onclick="removeMember(${m.id})">✕</button>`
          }
        </div>
      `;
    })
    .join("");

  const pendingHtml = pending.length
    ? `
      <div class="pending-section-title">Esperando confirmación (${pending.length})</div>
      ${pending
        .map(
          (m) => `
          <div class="member-item is-pending">
            ${avatarHtml(m.avatar_url, m.display_name)}
            <div class="member-info">
              <div class="member-name">
                <span>${escapeHtml(m.display_name)}</span>
                <span class="badge-pending">Pendiente</span>
              </div>
              <div class="member-sub">Debe iniciar sesión y aceptar para participar</div>
            </div>
            <button class="btn btn-ghost btn-sm" title="Cancelar invitación" onclick="removeMember(${m.id})">✕</button>
          </div>
        `
        )
        .join("")}
    `
    : "";

  list.innerHTML = acceptedHtml + pendingHtml;
}

window.toggleMember = async (memberId) => {
  const group = getActiveGroup();
  if (!group) return;
  try {
    const res = await api(`/api/groups/${group.id}/members/${memberId}/toggle`, {
      method: "PATCH",
    });
    const member = group.members.find((m) => m.id === memberId);
    if (member) member.in_call = res.in_call;
    renderMembers();
  } catch (err) {
    showToast(err.message, "err");
    renderMembers();
  }
};

window.removeMember = async (memberId) => {
  const group = getActiveGroup();
  if (!group) return;
  try {
    await api(`/api/groups/${group.id}/members/${memberId}`, { method: "DELETE" });
    group.members = group.members.filter((m) => m.id !== memberId);
    renderGroups();
    await loadCustomGames();
    showToast("Miembro o invitación eliminada");
  } catch (err) {
    showToast(err.message, "err");
  }
};

// --- Juegos Web y Otras Plataformas ---
async function loadCustomGames() {
  const group = getActiveGroup();
  if (!group) return;
  try {
    const data = await api(`/api/groups/${group.id}/custom-games`);
    state.customGames = data.custom_games || [];
    renderCustomGames();
  } catch (err) {
    showToast(err.message, "err");
  }
}

function updateCustomFormFields() {
  const type = document.getElementById("selCustomType").value;
  const platInp = document.getElementById("inpCustomPlatform");
  const urlInp = document.getElementById("inpCustomUrl");

  if (type === "web") {
    platInp.classList.add("hidden");
    urlInp.required = true;
    urlInp.placeholder = "Enlace del juego (ej. https://garticphone.com)";
  } else {
    platInp.classList.remove("hidden");
    urlInp.required = false;
    urlInp.placeholder = "Enlace opcional (web oficial o invitación)";
  }
}

function renderCustomGames() {
  const list = document.getElementById("customGamesList");
  const counter = document.getElementById("customGamesCounter");
  counter.textContent = `${state.customGames.length}`;

  if (!state.customGames.length) {
    list.innerHTML = `
      <div class="empty-mini" style="grid-column: 1 / -1;">
        Todavía no agregaron juegos web ni de otras plataformas en este grupo. Pulsa <strong>+ Agregar juego</strong> para sumar Gartic Phone, Valorant, Rocket League, etc.
      </div>
    `;
    return;
  }

  list.innerHTML = state.customGames
    .map((cg) => {
      const isWeb = cg.game_type === "web";
      const badge = isWeb
        ? `<span class="badge-web">🌐 Web</span>`
        : `<span class="badge-platform">🕹️ ${escapeHtml(cg.platform)}</span>`;

      const subtitle = isWeb
        ? `<div class="muted" style="font-size:0.8rem;">Disponible para todos en llamada</div>`
        : `<div class="muted" style="font-size:0.8rem;">${
            cg.owner_names.length
              ? `Lo tienen (${cg.owner_names.length}): ${escapeHtml(cg.owner_names.join(", "))}`
              : "Nadie lo ha marcado todavía"
          }</div>`;

      const linkBtn = isSafeHttpUrl(cg.url)
        ? `<a class="btn btn-ghost btn-sm" href="${escapeHtml(cg.url)}" target="_blank" rel="noopener">Abrir ↗</a>`
        : "";

      const ownBtn = isWeb
        ? ""
        : `<button class="btn btn-sm ${cg.i_own ? "btn-accent" : "btn-secondary"}" onclick="toggleCustomGameOwn(${cg.id})">
            ${cg.i_own ? "✓ Lo tengo" : "+ Lo tengo"}
          </button>`;

      return `
        <div class="custom-game-item">
          <div class="custom-game-top">
            <div>
              <div style="margin-bottom:4px;">${badge}</div>
              <strong>${escapeHtml(cg.name)}</strong>
              ${subtitle}
            </div>
            <button class="btn btn-ghost btn-sm" title="Eliminar juego del grupo" onclick="deleteCustomGame(${cg.id})">✕</button>
          </div>
          <div class="custom-game-footer">
            ${ownBtn}
            ${linkBtn}
          </div>
        </div>
      `;
    })
    .join("");
}

window.toggleCustomGameOwn = async (gameId) => {
  const group = getActiveGroup();
  if (!group) return;
  try {
    const data = await api(`/api/groups/${group.id}/custom-games/${gameId}/toggle-own`, {
      method: "POST",
    });
    state.customGames = data.custom_games || [];
    renderCustomGames();
    if (state.hasCalculated) {
      await calculateCommonGames(false);
    }
  } catch (err) {
    showToast(err.message, "err");
  }
};

window.deleteCustomGame = async (gameId) => {
  const group = getActiveGroup();
  if (!group) return;
  if (!confirm("¿Eliminar este juego del grupo?")) return;
  try {
    const data = await api(`/api/groups/${group.id}/custom-games/${gameId}`, {
      method: "DELETE",
    });
    state.customGames = data.custom_games || [];
    renderCustomGames();
    if (state.hasCalculated) {
      await calculateCommonGames(false);
    }
    showToast("Juego eliminado");
  } catch (err) {
    showToast(err.message, "err");
  }
};

// --- Amigos de Steam ---
async function loadSteamFriends() {
  const btn = document.getElementById("btnLoadFriends");
  const container = document.getElementById("steamFriendsList");
  btn.disabled = true;
  btn.textContent = "Cargando...";
  container.innerHTML = `<div class="empty-mini">Consultando tu lista de amigos en Steam...</div>`;

  try {
    const data = await api("/api/steam/friends");
    state.steamFriends = data.friends || [];
    state.friendsLoaded = true;
    renderSteamFriends();
  } catch (err) {
    container.innerHTML = `<div class="empty-mini">${escapeHtml(err.message)}</div>`;
    showToast(err.message, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = "Recargar";
  }
}

function renderSteamFriends() {
  const container = document.getElementById("steamFriendsList");
  const group = getActiveGroup();
  const query = document.getElementById("inpFilterFriends").value.trim().toLowerCase();

  const memberBySteam = new Map(
    (group?.members || []).filter((m) => m.steam_id).map((m) => [m.steam_id, m])
  );
  const filtered = state.steamFriends.filter((f) => f.name.toLowerCase().includes(query));

  if (!filtered.length) {
    container.innerHTML = `<div class="empty-mini">No se encontraron amigos con ese filtro.</div>`;
    return;
  }

  container.innerHTML = filtered
    .map((f) => {
      const existing = memberBySteam.get(f.steam_id);
      let actionHtml = `<button class="btn btn-secondary btn-sm" onclick="addSteamFriend('${escapeHtml(f.steam_id)}', '${escapeHtml(f.name).replace(/'/g, "\\'")}')">+ Invitar</button>`;
      if (existing?.status === "accepted") {
        actionHtml = `<span class="muted" style="font-size:0.75rem;">En el grupo</span>`;
      } else if (existing?.status === "pending") {
        actionHtml = `<span class="badge-pending">Invitado</span>`;
      }

      return `
        <div class="friend-row">
          ${avatarHtml(f.avatar_url, f.name)}
          <span class="friend-row-name">${escapeHtml(f.name)}</span>
          ${actionHtml}
        </div>
      `;
    })
    .join("");
}

window.addSteamFriend = async (steamId, name) => {
  const group = getActiveGroup();
  if (!group) return;
  try {
    const updated = await api(`/api/groups/${group.id}/members`, {
      method: "POST",
      body: JSON.stringify({ steam_input: steamId, display_name: name }),
    });
    const idx = state.groups.findIndex((g) => g.id === updated.id);
    if (idx !== -1) state.groups[idx] = updated;
    renderGroups();
    showToast(`Invitación enviada a ${name}. Aparecerá activo cuando la acepte.`);
  } catch (err) {
    showToast(err.message, "err");
  }
};

// --- Juegos en común, Favoritos y Ocultos ---
function resetResultsView() {
  document.getElementById("gamesCounter").classList.add("hidden");
  document.getElementById("warningsBox").classList.add("hidden");
  document.getElementById("winnerBanner").classList.add("hidden");
  document.getElementById("hiddenCountLabel").textContent = "(0)";
  document.getElementById("btnRandom").disabled = true;
  document.getElementById("resultsContainer").innerHTML = `
    <div class="empty-state">
      Marca al menos 2 personas en llamada y pulsa <strong>Calcular intersección</strong>.
    </div>
  `;
}

function sortCommonGames() {
  state.commonGames.sort((a, b) => {
    if (a.is_hidden !== b.is_hidden) return a.is_hidden ? 1 : -1;
    if (a.is_favorite !== b.is_favorite) return a.is_favorite ? -1 : 1;
    if (b.players_who_played !== a.players_who_played) {
      return b.players_who_played - a.players_who_played;
    }
    return b.total_hours - a.total_hours;
  });
}

async function calculateCommonGames(refresh = false) {
  const group = getActiveGroup();
  if (!group) return;

  const playedOnly = document.getElementById("chkPlayedOnly").checked;
  const resultsEl = document.getElementById("resultsContainer");
  const btnCalc = document.getElementById("btnCalculate");
  const btnRef = document.getElementById("btnRefresh");

  btnCalc.disabled = true;
  btnRef.disabled = true;
  document.getElementById("btnRandom").disabled = true;
  document.getElementById("winnerBanner").classList.add("hidden");
  state.winnerKey = null;

  resultsEl.innerHTML = `<div class="empty-state">⏳ Calculando juegos en común...</div>`;

  try {
    const data = await api(
      `/api/groups/${group.id}/common-games?played_only=${playedOnly}&refresh=${refresh}`
    );

    state.commonGames = data.common_games || [];
    state.hasCalculated = true;
    sortCommonGames();

    const warningsBox = document.getElementById("warningsBox");
    if (data.warnings && data.warnings.length) {
      warningsBox.innerHTML = `
        <strong>Avisos sobre bibliotecas:</strong>
        <ul>${data.warnings.map((w) => `<li>${escapeHtml(w)}</li>`).join("")}</ul>
      `;
      warningsBox.classList.remove("hidden");
    } else {
      warningsBox.classList.add("hidden");
    }

    renderGames();
    if (refresh) showToast("Bibliotecas actualizadas desde Steam");
  } catch (err) {
    state.hasCalculated = false;
    resultsEl.innerHTML = `<div class="empty-state">❌ ${escapeHtml(err.message)}</div>`;
    showToast(err.message, "err");
  } finally {
    btnCalc.disabled = false;
    btnRef.disabled = false;
  }
}

window.toggleFavorite = async (gameKey) => {
  const group = getActiveGroup();
  const game = state.commonGames.find((g) => g.game_key === gameKey);
  if (!group || !game) return;

  const nextVal = !game.is_favorite;
  try {
    const res = await api(`/api/groups/${group.id}/game-preferences`, {
      method: "PUT",
      body: JSON.stringify({ game_key: gameKey, is_favorite: nextVal }),
    });
    game.is_favorite = res.is_favorite;
    game.is_hidden = res.is_hidden;
    sortCommonGames();
    renderGames();
    showToast(
      res.is_favorite
        ? `★ "${game.name}" agregado a favoritos`
        : `"${game.name}" quitado de favoritos`
    );
  } catch (err) {
    showToast(err.message, "err");
  }
};

window.toggleHidden = async (gameKey) => {
  const group = getActiveGroup();
  const game = state.commonGames.find((g) => g.game_key === gameKey);
  if (!group || !game) return;

  const nextVal = !game.is_hidden;
  try {
    const res = await api(`/api/groups/${group.id}/game-preferences`, {
      method: "PUT",
      body: JSON.stringify({ game_key: gameKey, is_hidden: nextVal }),
    });
    game.is_favorite = res.is_favorite;
    game.is_hidden = res.is_hidden;

    if (res.is_hidden && state.winnerKey === gameKey) {
      state.winnerKey = null;
      document.getElementById("winnerBanner").classList.add("hidden");
    }

    sortCommonGames();
    renderGames();
    showToast(
      res.is_hidden
        ? `"${game.name}" ocultado en este grupo`
        : `"${game.name}" restaurado a la lista`
    );
  } catch (err) {
    showToast(err.message, "err");
  }
};

function getFilteredGames() {
  const q = document.getElementById("inpSearchGame").value.trim().toLowerCase();
  const favOnly = document.getElementById("chkFavoritesOnly").checked;
  const showHidden = document.getElementById("chkShowHidden").checked;

  return state.commonGames.filter((g) => {
    if (showHidden) {
      if (!g.is_hidden) return false;
    } else {
      if (g.is_hidden) return false;
      if (favOnly && !g.is_favorite) return false;
    }
    if (q && !g.name.toLowerCase().includes(q)) return false;
    return true;
  });
}

function renderGames() {
  const hiddenCount = state.commonGames.filter((g) => g.is_hidden).length;
  document.getElementById("hiddenCountLabel").textContent = `(${hiddenCount})`;

  const games = getFilteredGames();
  const playableGames = games.filter((g) => !g.is_hidden);

  const counter = document.getElementById("gamesCounter");
  const resultsEl = document.getElementById("resultsContainer");

  counter.textContent = `${games.length} juego${games.length === 1 ? "" : "s"}`;
  counter.classList.remove("hidden");
  document.getElementById("btnRandom").disabled = playableGames.length === 0;

  if (!games.length) {
    resultsEl.innerHTML = `
      <div class="empty-state">
        No se encontraron juegos con estos filtros. Prueba cambiar los filtros o agregar juegos web abajo.
      </div>
    `;
    return;
  }

  resultsEl.innerHTML = games
    .map((g, i) => {
      const isWinner = g.game_key === state.winnerKey;
      const safeKey = escapeHtml(g.game_key).replace(/'/g, "\\'");

      const cardClasses = [
        "game-card",
        isWinner ? "winner" : "",
        g.is_favorite && !isWinner ? "is-favorite" : "",
        g.is_hidden ? "is-hidden-game" : "",
      ]
        .filter(Boolean)
        .join(" ");

      let thumbHtml = "";
      let sourceBadge = "";
      let metaHtml = "";
      let breakdownHtml = "";
      let launchActions = "";

      if (g.source === "steam") {
        thumbHtml = `
          <img
            class="game-thumb"
            src="${escapeHtml(g.image_url)}"
            alt="${escapeHtml(g.name)}"
            loading="lazy"
            onerror="this.style.visibility='hidden'"
          />
        `;
        metaHtml = `${g.players_who_played}/${g.total_players} ya lo jugaron · ${g.total_hours}h acumuladas`;
        const hoursHtml = Object.entries(g.hours_by_member || {})
          .map(([name, h]) => `<span class="hour-chip">${escapeHtml(name)}: ${h}h</span>`)
          .join("");
        breakdownHtml = `<div class="game-hours-breakdown">${hoursHtml}</div>`;
        launchActions = `
          <a class="btn btn-secondary btn-sm" href="steam://run/${g.appid}" title="Abrir directamente en Steam">
            ▶ Jugar
          </a>
          <a class="btn btn-ghost btn-sm" href="https://store.steampowered.com/app/${g.appid}" target="_blank" rel="noopener">
            Tienda ↗
          </a>
        `;
      } else if (g.source === "web") {
        thumbHtml = `<div class="game-thumb-placeholder is-web">🌐</div>`;
        sourceBadge = `<span class="badge-web">🌐 Web</span>`;
        metaHtml = `Juego de navegador · Disponible para todos en llamada`;
        launchActions = isSafeHttpUrl(g.url)
          ? `<a class="btn btn-accent btn-sm" href="${escapeHtml(g.url)}" target="_blank" rel="noopener">🌐 Jugar ↗</a>`
          : "";
      } else {
        thumbHtml = `<div class="game-thumb-placeholder is-platform">🕹️</div>`;
        sourceBadge = `<span class="badge-platform">🕹️ ${escapeHtml(g.platform)}</span>`;
        metaHtml = `Todos en llamada (${g.total_players}/${g.total_players}) marcaron "Lo tengo"`;
        launchActions = isSafeHttpUrl(g.url)
          ? `<a class="btn btn-secondary btn-sm" href="${escapeHtml(g.url)}" target="_blank" rel="noopener">Abrir ↗</a>`
          : "";
      }

      return `
        <article class="${cardClasses}" id="game-${escapeHtml(g.game_key)}">
          <div class="game-rank">${isWinner ? "🏆" : i + 1}</div>
          ${thumbHtml}
          <div class="game-info">
            <div class="game-title-row">
              <span class="game-title">${escapeHtml(g.name)}</span>
              ${sourceBadge}
              ${g.is_favorite ? `<span class="badge-fav">★ Favorito</span>` : ""}
              ${g.is_hidden ? `<span class="badge-hidden">Oculto</span>` : ""}
            </div>
            <div class="game-meta">${metaHtml}</div>
            ${breakdownHtml}
          </div>
          <div class="game-actions">
            <div class="pref-buttons">
              <button
                class="btn btn-icon ${g.is_favorite ? "btn-fav-active" : "btn-secondary"}"
                title="${g.is_favorite ? "Quitar de favoritos" : "Marcar como favorito del grupo"}"
                onclick="toggleFavorite('${safeKey}')"
              >${g.is_favorite ? "★" : "☆"}</button>
              <button
                class="btn btn-icon ${g.is_hidden ? "btn-accent" : "btn-secondary"}"
                title="${g.is_hidden ? "Restaurar juego" : "Ocultar en este grupo"}"
                onclick="toggleHidden('${safeKey}')"
              >${g.is_hidden ? "👁️" : "🚫"}</button>
            </div>
            ${launchActions}
          </div>
        </article>
      `;
    })
    .join("");
}

function pickRandomGame() {
  const games = getFilteredGames().filter((g) => !g.is_hidden);
  if (!games.length) return;

  const pick = games[Math.floor(Math.random() * games.length)];
  state.winnerKey = pick.game_key;
  renderGames();

  let actionHtml = `<span class="pill">🕹️ ${escapeHtml(pick.platform)}</span>`;
  if (pick.source === "steam") {
    actionHtml = `<a class="btn btn-accent btn-sm" href="steam://run/${pick.appid}">▶ Abrir en Steam</a>`;
  } else if (isSafeHttpUrl(pick.url)) {
    actionHtml = `<a class="btn btn-accent btn-sm" href="${escapeHtml(pick.url)}" target="_blank" rel="noopener">🌐 Abrir juego ↗</a>`;
  }

  const banner = document.getElementById("winnerBanner");
  banner.innerHTML = `
    <div>
      <div class="muted" style="font-size:0.78rem;">🎲 El destino eligió por ustedes:</div>
      <strong style="font-size:1.15rem; color: var(--accent);">${escapeHtml(pick.name)}</strong>
    </div>
    ${actionHtml}
  `;
  banner.classList.remove("hidden");

  const card = document.getElementById(`game-${pick.game_key}`);
  if (card) card.scrollIntoView({ behavior: "smooth", block: "center" });
}

// --- Eventos de la UI ---
document.getElementById("linkSteamForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = document.getElementById("inpMySteam").value.trim();
  try {
    const res = await api("/api/me/steam", {
      method: "PATCH",
      body: JSON.stringify({ steam_input: input }),
    });
    state.user.steam_id = res.steam_id;
    document.getElementById("missingSteamCard").classList.add("hidden");
    renderUserbar();
    await Promise.all([loadInvites(), loadGroups()]);
    showToast("SteamID vinculado correctamente");
  } catch (err) {
    showToast(err.message, "err");
  }
});

document.getElementById("btnToggleCreateGroup").onclick = () => {
  const form = document.getElementById("createGroupForm");
  const isHidden = form.classList.contains("hidden");
  closeGroupPanels();
  if (isHidden) {
    form.classList.remove("hidden");
    document.getElementById("inpNewGroupName").focus();
  }
};

document.getElementById("btnToggleJoinGroup").onclick = () => {
  const form = document.getElementById("joinGroupForm");
  const isHidden = form.classList.contains("hidden");
  closeGroupPanels();
  if (isHidden) {
    form.classList.remove("hidden");
    document.getElementById("inpJoinCode").focus();
  }
};

document.getElementById("createGroupForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const inp = document.getElementById("inpNewGroupName");
  try {
    const created = await api("/api/groups", {
      method: "POST",
      body: JSON.stringify({ name: inp.value }),
    });
    inp.value = "";
    closeGroupPanels();
    state.groups.push(created);
    setActiveGroup(created.id);
    renderGroups();
    await loadCustomGames();
    showToast(`Grupo "${created.name}" creado`);
  } catch (err) {
    showToast(err.message, "err");
  }
});

document.getElementById("joinGroupForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const inp = document.getElementById("inpJoinCode");
  try {
    const joined = await api(`/api/groups/join/${encodeURIComponent(inp.value.trim())}`, {
      method: "POST",
    });
    inp.value = "";
    closeGroupPanels();
    const idx = state.groups.findIndex((g) => g.id === joined.id);
    if (idx === -1) state.groups.push(joined);
    else state.groups[idx] = joined;
    setActiveGroup(joined.id);
    await Promise.all([loadInvites(), loadCustomGames()]);
    renderGroups();
    showToast(`Te uniste a "${joined.name}"`);
  } catch (err) {
    showToast(err.message, "err");
  }
});

document.getElementById("groupSelect").addEventListener("change", async (e) => {
  setActiveGroup(Number(e.target.value));
  renderGroups();
  await loadCustomGames();
});

document.getElementById("btnCopyInvite").onclick = async () => {
  const group = getActiveGroup();
  if (!group) return;
  const link = `${window.location.origin}/?join=${group.invite_code}`;
  try {
    await navigator.clipboard.writeText(link);
    showToast("Link de invitación copiado al portapapeles");
  } catch {
    showToast(`Código: ${group.invite_code}`);
  }
};

document.getElementById("btnDeleteGroup").onclick = async () => {
  const group = getActiveGroup();
  if (!group) return;
  if (!confirm(`¿Seguro que quieres eliminar el grupo "${group.name}"?`)) return;
  try {
    await api(`/api/groups/${group.id}`, { method: "DELETE" });
    state.groups = state.groups.filter((g) => g.id !== group.id);
    setActiveGroup(state.groups[0]?.id || null);
    renderGroups();
    if (state.currentGroupId) await loadCustomGames();
    showToast("Grupo eliminado");
  } catch (err) {
    showToast(err.message, "err");
  }
};

document.getElementById("btnLeaveGroup").onclick = async () => {
  const group = getActiveGroup();
  if (!group) return;
  if (!confirm(`¿Seguro que quieres salir del grupo "${group.name}"?`)) return;
  try {
    await api(`/api/groups/${group.id}/leave`, { method: "POST" });
    state.groups = state.groups.filter((g) => g.id !== group.id);
    setActiveGroup(state.groups[0]?.id || null);
    renderGroups();
    if (state.currentGroupId) await loadCustomGames();
    showToast("Saliste del grupo");
  } catch (err) {
    showToast(err.message, "err");
  }
};

document.getElementById("addMemberForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const group = getActiveGroup();
  if (!group) return;
  const steamInp = document.getElementById("inpMemberSteam");
  const nameInp = document.getElementById("inpMemberName");
  const btn = document.getElementById("btnAddMember");

  btn.disabled = true;
  btn.textContent = "Invitando...";
  try {
    const updated = await api(`/api/groups/${group.id}/members`, {
      method: "POST",
      body: JSON.stringify({
        steam_input: steamInp.value,
        display_name: nameInp.value || null,
      }),
    });
    const idx = state.groups.findIndex((g) => g.id === updated.id);
    if (idx !== -1) state.groups[idx] = updated;
    steamInp.value = "";
    nameInp.value = "";
    renderGroups();
    showToast("Invitación enviada. Aparecerá activo cuando la acepte.");
  } catch (err) {
    showToast(err.message, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = "Invitar";
  }
});

// Formulario de Juegos Web y Otras Plataformas
document.getElementById("btnToggleCustomForm").onclick = () => {
  const form = document.getElementById("addCustomGameForm");
  form.classList.toggle("hidden");
  if (!form.classList.contains("hidden")) {
    updateCustomFormFields();
    document.getElementById("inpCustomName").focus();
  }
};

document.getElementById("btnCancelCustomForm").onclick = () => {
  document.getElementById("addCustomGameForm").classList.add("hidden");
};

document.getElementById("selCustomType").addEventListener("change", updateCustomFormFields);

document.getElementById("addCustomGameForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const group = getActiveGroup();
  if (!group) return;

  const gameType = document.getElementById("selCustomType").value;
  const nameInp = document.getElementById("inpCustomName");
  const platInp = document.getElementById("inpCustomPlatform");
  const urlInp = document.getElementById("inpCustomUrl");
  const btn = document.getElementById("btnSaveCustomGame");

  btn.disabled = true;
  btn.textContent = "Guardando...";
  try {
    const data = await api(`/api/groups/${group.id}/custom-games`, {
      method: "POST",
      body: JSON.stringify({
        name: nameInp.value,
        game_type: gameType,
        platform: gameType === "platform" ? platInp.value : "Web",
        url: urlInp.value || null,
        i_own: true,
      }),
    });
    state.customGames = data.custom_games || [];
    nameInp.value = "";
    platInp.value = "";
    urlInp.value = "";
    document.getElementById("addCustomGameForm").classList.add("hidden");
    renderCustomGames();
    showToast("Juego agregado al grupo");
    if (state.hasCalculated) {
      await calculateCommonGames(false);
    }
  } catch (err) {
    showToast(err.message, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = "Guardar juego";
  }
});

// Tabs de invitar amigos
document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const target = btn.dataset.tab;
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
    document.querySelectorAll(".tab-content").forEach((panel) => {
      panel.classList.toggle("hidden", panel.dataset.tabContent !== target);
    });
    if (target === "friends" && !state.friendsLoaded) {
      loadSteamFriends();
    }
  });
});

document.getElementById("btnLoadFriends").onclick = loadSteamFriends;
document.getElementById("inpFilterFriends").addEventListener("input", renderSteamFriends);

document.getElementById("btnCalculate").onclick = () => calculateCommonGames(false);
document.getElementById("btnRefresh").onclick = () => calculateCommonGames(true);
document.getElementById("btnRandom").onclick = pickRandomGame;
document.getElementById("inpSearchGame").addEventListener("input", renderGames);

document.getElementById("chkFavoritesOnly").addEventListener("change", (e) => {
  if (e.target.checked) {
    document.getElementById("chkShowHidden").checked = false;
  }
  renderGames();
});

document.getElementById("chkShowHidden").addEventListener("change", (e) => {
  if (e.target.checked) {
    document.getElementById("chkFavoritesOnly").checked = false;
  }
  renderGames();
});

document.getElementById("chkPlayedOnly").addEventListener("change", () => {
  if (state.hasCalculated) calculateCommonGames(false);
});

init();