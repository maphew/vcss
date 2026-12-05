(() => {
  "use strict";

  const CUSTOM_STORAGE_KEY = "vcss.customRepos.v1";
  const THEME_STORAGE_KEY = "vcss.theme.v1";

  const VCS_COLORS = {
    fossil: "#5c8a47",
    git: "#f05032",
    jj: "#8b5cf6",
    hg: "#3b82f6",
    pijul: "#e11d48",
    darcs: "#d97706",
  };

  const state = {
    baseRepos: [],
    customRepos: [],
    query: "",
    vcs: null,
    tag: null,
    license: null,
    trait: null, // "export" | "exact" | "did"
    sort: "recent",
    viewMode: "list", // "list" | "grid"
    activeTab: "explore", // "explore" | "releases" | "protocol"
    activeRepoKey: null,
  };

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function safeHttpUrl(raw) {
    try {
      const u = new URL(String(raw));
      if (u.protocol === "https:" || u.protocol === "http:") {
        return u.href;
      }
    } catch {
      return null;
    }
    return null;
  }

  function hostLabel(urlStr) {
    try {
      const u = new URL(String(urlStr));
      return u.host;
    } catch {
      return String(urlStr || "");
    }
  }

  function authorityDisplay(urlStr) {
    try {
      const u = new URL(String(urlStr));
      const cleanPath = u.pathname.replace(/\/+$/, "");
      return cleanPath && cleanPath !== "/" ? `${u.host}${cleanPath}` : u.host;
    } catch {
      return String(urlStr || "");
    }
  }

  function vcsColor(vcs) {
    return VCS_COLORS[String(vcs || "").toLowerCase()] || "#64748b";
  }

  function cloneCommand(repo, endpoint) {
    const vcs = String(repo.vcs || "git").toLowerCase();
    const url = endpoint.url;
    if (vcs === "fossil") return `fossil clone ${url} ${repo.name}.fossil`;
    if (vcs === "jj") return `jj git clone ${url}`;
    if (vcs === "hg") return `hg clone ${url}`;
    if (vcs === "pijul") return `pijul clone ${url}`;
    if (vcs === "darcs") return `darcs clone ${url}`;
    if (vcs === "git") return `git clone ${url}`;
    return `${vcs} clone ${url}`;
  }

  function parseDateMs(iso) {
    if (!iso) return 0;
    const ms = Date.parse(iso);
    return Number.isFinite(ms) ? ms : 0;
  }

  function formatShortDate(iso) {
    const ms = parseDateMs(iso);
    if (!ms) return "";
    return new Date(ms).toLocaleDateString(undefined, {
      year: "numeric",
      month: "short",
      day: "numeric",
    });
  }

  function repoKey(repo) {
    return `${repo._custom ? "custom:" : ""}${repo.name}`;
  }

  function allRepos() {
    return [...state.customRepos, ...state.baseRepos];
  }

  function hasExportMirror(repo) {
    return (repo.mirrors || []).some((m) => m.type === "export");
  }

  function hasExactMirror(repo) {
    return (repo.mirrors || []).some((m) => m.type === "exact");
  }

  function hasDidIdentity(repo) {
    if (repo.maintainer && repo.maintainer.did) return true;
    return (repo.also_known_as || []).some((u) => String(u).startsWith("at://") || String(u).startsWith("did:"));
  }

  let toastTimer = null;
  function showToast(msg) {
    const el = $("#toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 2200);
  }

  async function copyText(text, label = "Copied to clipboard") {
    try {
      await navigator.clipboard.writeText(text);
      showToast(label);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try {
        document.execCommand("copy");
        showToast(label);
      } catch {
        showToast("Copy failed");
      }
      ta.remove();
    }
  }

  function loadCustomRepos() {
    try {
      const raw = localStorage.getItem(CUSTOM_STORAGE_KEY);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed.map((r) => ({ ...r, _custom: true })) : [];
    } catch {
      return [];
    }
  }

  function saveCustomRepos() {
    try {
      localStorage.setItem(CUSTOM_STORAGE_KEY, JSON.stringify(state.customRepos));
    } catch {
      // Ignore storage quota errors in private browsing.
    }
  }

  function initTheme() {
    let saved = "system";
    try {
      const val = localStorage.getItem(THEME_STORAGE_KEY);
      if (val === "light" || val === "dark" || val === "system") {
        saved = val;
      }
    } catch {
      // Ignore storage errors.
    }
    applyTheme(saved, false);
  }

  function applyTheme(mode, persist = true) {
    const valid = mode === "light" || mode === "dark" || mode === "system" ? mode : "system";
    if (valid === "system") {
      delete document.documentElement.dataset.theme;
    } else {
      document.documentElement.dataset.theme = valid;
    }
    if (persist) {
      try {
        localStorage.setItem(THEME_STORAGE_KEY, valid);
      } catch {
        // Ignore storage errors.
      }
    }
    $$("[data-theme-value]").forEach((btn) => {
      const isSelected = btn.dataset.themeValue === valid;
      btn.classList.toggle("active", isSelected);
      btn.setAttribute("aria-checked", String(isSelected));
    });
  }

  function matchesFilters(repo) {
    if (state.vcs && String(repo.vcs).toLowerCase() !== state.vcs) return false;
    if (state.tag && !(repo.tags || []).includes(state.tag)) return false;
    if (state.license && (repo.license || "") !== state.license) return false;
    if (state.trait === "export" && !hasExportMirror(repo)) return false;
    if (state.trait === "exact" && !hasExactMirror(repo)) return false;
    if (state.trait === "did" && !hasDidIdentity(repo)) return false;

    const q = state.query.trim().toLowerCase();
    if (!q) return true;
    const haystack = [
      repo.name,
      repo.display_name,
      repo.description,
      repo.vcs,
      repo.license,
      repo.authority_url,
      repo.maintainer && repo.maintainer.name,
      repo.maintainer && repo.maintainer.did,
      ...(repo.tags || []),
      ...(repo.mirrors || []).map((m) => m.url),
      ...(repo.clone_urls || []).map((c) => c.url),
      ...(repo.also_known_as || []),
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    return q.split(/\s+/).every((term) => haystack.includes(term));
  }

  function activityDateMs(repo) {
    return Math.max(parseDateMs(repo.latest_release?.date), parseDateMs(repo.pushed_at));
  }

  function sortRepos(repos) {
    const copy = repos.slice();
    if (state.sort === "stars") {
      copy.sort(
        (a, b) =>
          (Number(b.stars) || 0) - (Number(a.stars) || 0) ||
          activityDateMs(b) - activityDateMs(a) ||
          String(a.name).localeCompare(String(b.name))
      );
    } else if (state.sort === "name") {
      copy.sort((a, b) =>
        String(a.display_name || a.name).localeCompare(String(b.display_name || b.name))
      );
    } else if (state.sort === "mirrors") {
      copy.sort((a, b) => {
        const diff = (b.mirrors || []).length - (a.mirrors || []).length;
        if (diff !== 0) return diff;
        return activityDateMs(b) - activityDateMs(a);
      });
    } else if (state.sort === "vcs") {
      copy.sort((a, b) => {
        const c = String(a.vcs).localeCompare(String(b.vcs));
        return c !== 0 ? c : String(a.name).localeCompare(String(b.name));
      });
    } else {
      copy.sort(
        (a, b) =>
          activityDateMs(b) - activityDateMs(a) ||
          (Number(b.stars) || 0) - (Number(a.stars) || 0) ||
          String(a.name).localeCompare(String(b.name))
      );
    }
    return copy;
  }

  function renderHeroStats(repos) {
    const vcsSet = new Set(repos.map((r) => String(r.vcs).toLowerCase()));
    const releaseCount = repos.filter((r) => r.latest_release && r.latest_release.tag).length;
    const mirrorCount = repos.reduce((sum, r) => sum + (r.mirrors || []).length, 0);

    $("#stat-projects").textContent = String(repos.length);
    $("#stat-vcs").textContent = String(vcsSet.size);
    $("#stat-releases").textContent = String(releaseCount);
    $("#stat-mirrors").textContent = String(mirrorCount);
    $("#tab-count-explore").textContent = String(repos.length);
    $("#tab-count-releases").textContent = String(releaseCount);
  }

  function renderSidebar(repos) {
    // VCS facets
    const vcsCounts = new Map();
    const tagCounts = new Map();
    const licenseCounts = new Map();
    let exportCount = 0;
    let exactCount = 0;
    let didCount = 0;

    for (const r of repos) {
      const v = String(r.vcs || "").toLowerCase();
      vcsCounts.set(v, (vcsCounts.get(v) || 0) + 1);
      for (const t of r.tags || []) {
        tagCounts.set(t, (tagCounts.get(t) || 0) + 1);
      }
      if (r.license) {
        licenseCounts.set(r.license, (licenseCounts.get(r.license) || 0) + 1);
      }
      if (hasExportMirror(r)) exportCount += 1;
      if (hasExactMirror(r)) exactCount += 1;
      if (hasDidIdentity(r)) didCount += 1;
    }

    const vcsSorted = Array.from(vcsCounts.entries()).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    $("#vcs-facets").innerHTML = vcsSorted
      .map(([v, count]) => {
        const active = state.vcs === v ? " active" : "";
        return `
          <button type="button" class="facet-btn${active}" data-filter-vcs="${esc(v)}">
            <span class="facet-left">
              <span class="vcs-dot" style="background:${vcsColor(v)}"></span>
              <span>${esc(v)}</span>
            </span>
            <span class="facet-count">${count}</span>
          </button>`;
      })
      .join("");

    const traits = [
      { id: "export", label: "Read-only export mirror", count: exportCount },
      { id: "exact", label: "Exact mirror", count: exactCount },
      { id: "did", label: "ATProto / DID linked", count: didCount },
    ];
    $("#trait-facets").innerHTML = traits
      .map((t) => {
        const active = state.trait === t.id ? " active" : "";
        return `
          <button type="button" class="facet-btn${active}" data-filter-trait="${esc(t.id)}">
            <span class="facet-left">${esc(t.label)}</span>
            <span class="facet-count">${t.count}</span>
          </button>`;
      })
      .join("");

    const topTags = Array.from(tagCounts.entries())
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .slice(0, 18);
    $("#topic-facets").innerHTML = topTags
      .map(([tag, count]) => {
        const active = state.tag === tag ? " active" : "";
        return `
          <button type="button" class="topic-pill${active}" data-filter-tag="${esc(tag)}">
            ${esc(tag)} <span class="topic-count">${count}</span>
          </button>`;
      })
      .join("");

    const licSorted = Array.from(licenseCounts.entries()).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    $("#license-facets").innerHTML = licSorted
      .map(([lic, count]) => {
        const active = state.license === lic ? " active" : "";
        return `
          <button type="button" class="facet-btn${active}" data-filter-license="${esc(lic)}">
            <span class="facet-left">${esc(lic)}</span>
            <span class="facet-count">${count}</span>
          </button>`;
      })
      .join("");
  }

  function renderActiveFilters() {
    const chips = [];
    if (state.query.trim()) {
      chips.push({ label: `search: ${state.query.trim()}`, clear: "query" });
    }
    if (state.vcs) {
      chips.push({ label: `vcs: ${state.vcs}`, clear: "vcs" });
    }
    if (state.tag) {
      chips.push({ label: `topic: ${state.tag}`, clear: "tag" });
    }
    if (state.license) {
      chips.push({ label: `license: ${state.license}`, clear: "license" });
    }
    if (state.trait) {
      const names = {
        export: "export mirror",
        exact: "exact mirror",
        did: "ATProto / DID",
      };
      chips.push({ label: names[state.trait] || state.trait, clear: "trait" });
    }

    const wrap = $("#active-filters");
    if (!chips.length) {
      wrap.innerHTML = "";
      return;
    }

    wrap.innerHTML =
      chips
        .map(
          (c) =>
            `<span class="filter-chip">${esc(c.label)} <button type="button" data-clear-filter="${esc(c.clear)}" aria-label="Remove filter">&times;</button></span>`
        )
        .join("") +
      `<button type="button" class="btn btn-ghost btn-sm" data-clear-filter="all">Clear all</button>`;
  }

  function renderRepoCard(repo) {
    const key = repoKey(repo);
    const title = repo.display_name || repo.name;
    const primaryClone = (repo.clone_urls || [])[0];
    const quickCmd = primaryClone ? cloneCommand(repo, primaryClone) : "";
    const originText = authorityDisplay(repo.authority_url);

    const badges = [];
    if (repo._custom) {
      badges.push(`<span class="badge badge-custom">Added live</span>`);
    } else if (repo.source_kind === "live" || repo.name === "vcss") {
      badges.push(`<span class="badge badge-live">Live repo</span>`);
    } else if (repo.source_kind === "demo") {
      badges.push(`<span class="badge">Multi-VCS demo</span>`);
    }
    if (repo.is_fork) {
      badges.push(`<span class="badge">Fork</span>`);
    }
    if (repo.is_archived) {
      badges.push(`<span class="badge badge-export">Archived</span>`);
    }
    const mirrors = repo.mirrors || [];
    for (const m of mirrors.slice(0, 2)) {
      const mHost = hostLabel(m.url);
      if (m.type === "export") {
        badges.push(
          `<span class="badge badge-export" title="Read-only export mirror at ${esc(mHost)}; writes happen at upstream authority">Export &rarr; ${esc(mHost)}</span>`
        );
      } else {
        badges.push(
          `<span class="badge badge-exact" title="Bit-for-bit exact mirror at ${esc(mHost)}">Mirror &rarr; ${esc(mHost)}</span>`
        );
      }
    }
    if (hasDidIdentity(repo)) {
      badges.push(`<span class="badge badge-did" title="Linked to decentralized identifier / ATProto">DID</span>`);
    }

    const tagsHtml = (repo.tags || [])
      .map((t) => {
        const active = state.tag === t ? " active" : "";
        return `<button type="button" class="topic-pill${active}" data-filter-tag="${esc(t)}">${esc(t)}</button>`;
      })
      .join("");

    const starMeta =
      typeof repo.stars === "number" && repo.stars > 0
        ? `<span class="meta-item star-meta" title="${repo.stars} GitHub stars"><svg width="13" height="13" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M8 .25a.75.75 0 0 1 .673.418l1.882 3.815 4.21.612a.75.75 0 0 1 .416 1.279l-3.046 2.97.719 4.192a.751.751 0 0 1-1.088.791L8 12.347l-3.766 1.98a.75.75 0 0 1-1.088-.79l.72-4.194L.818 6.374a.75.75 0 0 1 .416-1.28l4.21-.611L7.327.668A.75.75 0 0 1 8 .25Z"></path></svg>${repo.stars}</span>`
        : "";

    const langMeta = repo.language ? `<span class="meta-item">${esc(repo.language)}</span>` : "";

    const rel = repo.latest_release;
    const releaseMeta = rel
      ? `<span class="meta-item" title="Latest release"><strong>${esc(rel.tag)}</strong>${
          rel.date ? ` &middot; ${esc(formatShortDate(rel.date))}` : ""
        }</span>`
      : repo.pushed_at
        ? `<span class="meta-item" title="Last pushed">Updated ${esc(formatShortDate(repo.pushed_at))}</span>`
        : "";

    const licMeta = repo.license ? `<span class="meta-item">${esc(repo.license)}</span>` : "";
    const maintMeta =
      repo.maintainer && repo.maintainer.name
        ? `<span class="meta-item">by ${esc(repo.maintainer.name)}</span>`
        : "";
    const mirrorCount = (repo.mirrors || []).length;
    const mirrorMeta =
      mirrorCount > 0
        ? `<span class="meta-item">${mirrorCount} mirror${mirrorCount === 1 ? "" : "s"}</span>`
        : "";

    const removeBtn = repo._custom
      ? `<button type="button" class="btn btn-ghost btn-sm" data-remove-custom="${esc(repo.name)}" title="Remove custom repo">Remove</button>`
      : "";

    return `
      <article class="repo-card">
        <div class="repo-card-head">
          <div class="repo-title-group">
            <div class="repo-origin">
              <span class="repo-origin-host">${esc(originText)}</span>
              ${badges.join("")}
            </div>
            <div class="repo-name-row">
              <button type="button" class="repo-title-btn" data-open-repo="${esc(key)}">${esc(title)}</button>
              <span class="repo-slug">${esc(repo.name)}</span>
            </div>
          </div>
          <div class="repo-card-actions">
            ${
              quickCmd
                ? `<button type="button" class="btn btn-sm" data-copy-cmd="${esc(quickCmd)}" title="Copy clone command">Clone</button>`
                : ""
            }
            <button type="button" class="btn btn-sm" data-open-repo="${esc(key)}">Details</button>
            ${removeBtn}
          </div>
        </div>
        ${repo.description ? `<p class="repo-desc">${esc(repo.description)}</p>` : ""}
        ${tagsHtml ? `<div class="repo-topics">${tagsHtml}</div>` : ""}
        <div class="repo-meta-row">
          <span class="meta-item">
            <span class="vcs-dot" style="background:${vcsColor(repo.vcs)}"></span>
            <code>${esc(repo.vcs)}</code>
          </span>
          ${starMeta}
          ${langMeta}
          ${releaseMeta}
          ${licMeta}
          ${mirrorMeta}
          ${maintMeta}
        </div>
      </article>`;
  }

  function renderExplore() {
    const repos = allRepos();
    renderHeroStats(repos);
    renderSidebar(repos);
    renderActiveFilters();

    const filtered = sortRepos(repos.filter(matchesFilters));
    $("#results-summary").textContent =
      filtered.length === repos.length
        ? `${filtered.length} syndicated repositories`
        : `Showing ${filtered.length} of ${repos.length} repositories`;

    const listEl = $("#repo-list");
    listEl.classList.toggle("view-grid", state.viewMode === "grid");

    if (!filtered.length) {
      listEl.innerHTML = `
        <div class="empty-state">
          <h3>No matching repositories</h3>
          <p>Try clearing a filter or broadening your search terms.</p>
          <button type="button" class="btn" data-clear-filter="all">Reset filters</button>
        </div>`;
      return;
    }

    listEl.innerHTML = filtered.map(renderRepoCard).join("");
  }

  function renderReleases() {
    const repos = allRepos()
      .filter((r) => r.latest_release && r.latest_release.tag)
      .sort((a, b) => parseDateMs(b.latest_release.date) - parseDateMs(a.latest_release.date));

    const el = $("#releases-list");
    if (!repos.length) {
      el.innerHTML = `<div class="empty-state"><h3>No releases yet</h3></div>`;
      return;
    }

    el.innerHTML = repos
      .map((r) => {
        const key = repoKey(r);
        const rel = r.latest_release;
        const shortArtifact = rel.artifact ? rel.artifact.slice(0, 12) : "";
        const title = r.display_name || r.name;
        return `
          <article class="release-row">
            <div class="release-date-col">
              <div><strong>${esc(formatShortDate(rel.date) || "Undated")}</strong></div>
              <div style="margin-top:4px;">
                <span class="vcs-dot" style="background:${vcsColor(r.vcs)}"></span>
                <code>${esc(r.vcs)}</code>
              </div>
            </div>
            <div>
              <div class="repo-name-row" style="margin-bottom:6px;">
                <button type="button" class="repo-title-btn" data-open-repo="${esc(key)}">${esc(title)}</button>
                <span class="release-tag-pill">${esc(rel.tag)}</span>
                ${
                  shortArtifact
                    ? `<button type="button" class="release-artifact" data-copy-cmd="${esc(rel.artifact)}" title="Copy full artifact hash">${esc(shortArtifact)}</button>`
                    : ""
                }
              </div>
              ${r.description ? `<p class="repo-desc">${esc(r.description)}</p>` : ""}
              <div class="repo-meta-row" style="margin-top:8px;">
                <span class="meta-item">Authority: <code>${esc(hostLabel(r.authority_url))}</code></span>
                ${r.maintainer?.name ? `<span class="meta-item">by ${esc(r.maintainer.name)}</span>` : ""}
              </div>
            </div>
            <div>
              <button type="button" class="btn btn-sm" data-open-repo="${esc(key)}">Inspect</button>
            </div>
          </article>`;
      })
      .join("");
  }

  function openRepoModal(key) {
    const repo = allRepos().find((r) => repoKey(r) === key);
    if (!repo) return;
    state.activeRepoKey = key;

    const modal = $("#repo-modal");
    const title = repo.display_name || repo.name;
    const authHref = safeHttpUrl(repo.authority_url);

    $("#modal-repo-title").textContent = title;
    $("#modal-repo-sub").innerHTML = `
      <code>${esc(repo.name)}</code>
      &middot;
      <span class="vcs-dot" style="background:${vcsColor(repo.vcs)}"></span>
      <code>${esc(repo.vcs)}</code>
      ${typeof repo.stars === "number" && repo.stars > 0 ? `&middot; <span class="star-meta">&#9733; ${repo.stars}</span>` : ""}
      ${repo.language ? `&middot; ${esc(repo.language)}` : ""}
      ${repo.license ? `&middot; ${esc(repo.license)}` : ""}
      ${repo.maintainer?.name ? `&middot; Maintained by <strong>${esc(repo.maintainer.name)}</strong>` : ""}`;

    const cloneUrls = repo.clone_urls || [];
    const cloneTabsHtml = cloneUrls
      .map(
        (c, idx) =>
          `<button type="button" class="btn btn-sm${idx === 0 ? " btn-accent" : ""}" data-clone-idx="${idx}">${esc(
            String(c.protocol || "https").toUpperCase()
          )}</button>`
      )
      .join("");
    const firstCmd = cloneUrls[0] ? cloneCommand(repo, cloneUrls[0]) : "";

    const mirrorsHtml = (repo.mirrors || [])
      .map((m) => {
        const isExport = m.type === "export";
        const badgeClass = isExport ? "badge-export" : "badge-exact";
        const badgeText = isExport ? "export (read-only)" : "exact mirror";
        const syncLink = safeHttpUrl(m.sync_status_url);
        return `
          <div class="topology-node">
            <div>
              <div style="display:flex;align-items:center;gap:8px;margin-bottom:3px;flex-wrap:wrap;">
                <span class="badge ${badgeClass}">${badgeText}</span>
                ${
                  syncLink
                    ? `<a href="${esc(syncLink)}" target="_blank" rel="noopener">Sync status &nearr;</a>`
                    : ""
                }
              </div>
              <div class="topology-url">${esc(m.url)}</div>
            </div>
            <button type="button" class="btn btn-sm" data-copy-cmd="${esc(m.url)}">Copy URL</button>
          </div>`;
      })
      .join("");

    const rel = repo.latest_release;
    const releaseSection = rel
      ? `
        <div class="detail-section">
          <h4>Latest Release</h4>
          <div class="topology-node">
            <div>
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:4px;">
                <span class="release-tag-pill">${esc(rel.tag)}</span>
                ${rel.date ? `<span style="color:var(--fg-muted);font-size:12px;">${esc(formatShortDate(rel.date))}</span>` : ""}
              </div>
              ${
                rel.artifact
                  ? `<div style="font-size:12px;color:var(--fg-muted);">Artifact / Revision: <code style="word-break:break-all;">${esc(rel.artifact)}</code></div>`
                  : ""
              }
            </div>
            ${
              rel.artifact
                ? `<button type="button" class="btn btn-sm" data-copy-cmd="${esc(rel.artifact)}">Copy hash</button>`
                : ""
            }
          </div>
        </div>`
      : "";

    const akaItems = [];
    if (repo.maintainer?.did) {
      akaItems.push({ label: "Maintainer DID", value: repo.maintainer.did, href: null });
    }
    for (const uri of repo.also_known_as || []) {
      akaItems.push({ label: uri.startsWith("at://") ? "ATProto Record" : "Identity Link", value: uri, href: safeHttpUrl(uri) });
    }

    const akaSection = akaItems.length
      ? `
        <div class="detail-section">
          <h4>Identity &amp; Cross-Network Links (also_known_as)</h4>
          <div class="aka-list">
            ${akaItems
              .map(
                (item) => `
                <div class="aka-item">
                  <span>
                    <span class="badge" style="margin-right:6px;">${esc(item.label)}</span>
                    ${
                      item.href
                        ? `<a href="${esc(item.href)}" target="_blank" rel="noopener">${esc(item.value)}</a>`
                        : esc(item.value)
                    }
                  </span>
                  <button type="button" class="btn btn-sm" data-copy-cmd="${esc(item.value)}">Copy</button>
                </div>`
              )
              .join("")}
          </div>
        </div>`
      : "";

    const tagsSection = (repo.tags || []).length
      ? `
        <div class="detail-section">
          <h4>Topics</h4>
          <div class="repo-topics">
            ${repo.tags
              .map((t) => `<button type="button" class="topic-pill" data-modal-tag="${esc(t)}">${esc(t)}</button>`)
              .join("")}
          </div>
        </div>`
      : "";

    const uiOnlyKeys = new Set(["source_kind", "stars", "language", "is_fork", "is_archived", "pushed_at", "feed_url"]);
    const cleanRaw = Object.fromEntries(
      Object.entries(repo).filter(([k, v]) => !k.startsWith("_") && !uiOnlyKeys.has(k) && v !== null && v !== "")
    );
    if (!cleanRaw.version) cleanRaw.version = "1.0";

    $("#modal-repo-body").innerHTML = `
      ${repo.description ? `<p style="margin:0;font-size:15px;">${esc(repo.description)}</p>` : ""}

      <div class="detail-section">
        <h4>Clone Repository (${esc(repo.vcs)})</h4>
        <div class="clone-box">
          <div class="clone-tabs" id="modal-clone-tabs">${cloneTabsHtml}</div>
          <div class="clone-cmd-row">
            <input type="text" class="clone-cmd-input" id="modal-clone-input" readonly value="${esc(firstCmd)}">
            <button type="button" class="btn btn-primary" id="modal-clone-copy">Copy</button>
          </div>
        </div>
      </div>

      <div class="detail-section">
        <h4>Authority &amp; Mirror Topology</h4>
        <div class="topology-list">
          <div class="topology-node authority">
            <div>
              <div style="display:flex;align-items:center;gap:8px;margin-bottom:3px;flex-wrap:wrap;">
                <span class="badge badge-live">Canonical Authority</span>
                <span style="font-size:12px;color:var(--fg-muted);">Source of truth for commits, issues, and releases</span>
              </div>
              <div class="topology-url">${esc(repo.authority_url)}</div>
            </div>
            ${
              authHref
                ? `<a class="btn btn-sm" href="${esc(authHref)}" target="_blank" rel="noopener">Visit Upstream &nearr;</a>`
                : ""
            }
          </div>
          ${
            mirrorsHtml ||
            `<div style="font-size:12px;color:var(--fg-muted);padding:2px 2px;">No external mirrors declared. Hosted solely at its sovereign authority.</div>`
          }
        </div>
      </div>

      ${releaseSection}
      ${akaSection}
      ${tagsSection}

      <div class="detail-section">
        <h4>Underlying Descriptor</h4>
        <details>
          <summary style="cursor:pointer;font-size:13px;color:var(--accent);margin-bottom:8px;">
            Inspect raw <code>repo.json</code>${repo.feed_url ? ` (${esc(repo.feed_url)})` : ""}
          </summary>
          <pre class="code-block"><code>${esc(JSON.stringify(cleanRaw, null, 2))}</code></pre>
        </details>
      </div>
    `;

    // Wire clone protocol tabs
    $$("[data-clone-idx]", modal).forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = Number(btn.dataset.cloneIdx);
        const ep = cloneUrls[idx];
        if (!ep) return;
        $$("[data-clone-idx]", modal).forEach((b) => b.classList.remove("btn-accent"));
        btn.classList.add("btn-accent");
        $("#modal-clone-input").value = cloneCommand(repo, ep);
      });
    });

    $("#modal-clone-copy")?.addEventListener("click", () => {
      copyText($("#modal-clone-input").value, "Clone command copied");
    });

    modal.classList.add("open");
    modal.setAttribute("aria-hidden", "false");
    if (location.hash !== `#repo/${repo.name}`) {
      history.replaceState(null, "", `#repo/${encodeURIComponent(repo.name)}`);
    }
  }

  function closeRepoModal() {
    const modal = $("#repo-modal");
    modal.classList.remove("open");
    modal.setAttribute("aria-hidden", "true");
    state.activeRepoKey = null;
    if (location.hash.startsWith("#repo/")) {
      history.replaceState(null, "", state.activeTab === "explore" ? "#explore" : `#${state.activeTab}`);
    }
  }

  function openAddModal() {
    const modal = $("#add-modal");
    $("#add-status").className = "form-status";
    $("#add-status").textContent = "";
    modal.classList.add("open");
    modal.setAttribute("aria-hidden", "false");
  }

  function closeAddModal() {
    const modal = $("#add-modal");
    modal.classList.remove("open");
    modal.setAttribute("aria-hidden", "true");
  }

  function validateRepoDocClient(doc, sourceUrl = null) {
    const errors = [];
    if (!doc || typeof doc !== "object" || Array.isArray(doc)) {
      return ["Root value must be a JSON object."];
    }
    if (doc.version !== "1.0") errors.push('version must be "1.0".');
    if (typeof doc.name !== "string" || !/^[a-z0-9_-]{1,64}$/.test(doc.name)) {
      errors.push("name must match ^[a-z0-9_-]{1,64}$.");
    }
    if (typeof doc.vcs !== "string" || !/^[a-z][a-z0-9+._-]{0,31}$/.test(doc.vcs)) {
      errors.push("vcs must be a lowercase VCS identifier.");
    }
    if (typeof doc.authority_url !== "string" || !doc.authority_url.startsWith("https://")) {
      errors.push("authority_url must be an https:// URL.");
    }
    if (!Array.isArray(doc.clone_urls) || doc.clone_urls.length === 0) {
      errors.push("clone_urls must be a non-empty array.");
    }
    if (sourceUrl && typeof doc.authority_url === "string") {
      try {
        const srcHost = new URL(sourceUrl).hostname.toLowerCase();
        const authHost = new URL(doc.authority_url).hostname.toLowerCase();
        if (srcHost && authHost && srcHost !== authHost) {
          errors.push(`Strict host warning: authority_url host (${authHost}) differs from feed host (${srcHost}).`);
        }
      } catch {
        // Already caught above.
      }
    }
    return errors;
  }

  function upsertCustomRepo(doc, feedUrl) {
    const entry = {
      name: doc.name,
      display_name: doc.display_name || doc.name,
      description: doc.description || "",
      vcs: doc.vcs,
      authority_url: doc.authority_url,
      clone_urls: doc.clone_urls,
      mirrors: doc.mirrors || [],
      latest_release: doc.latest_release || null,
      tags: doc.tags || [],
      license: doc.license || "",
      maintainer: doc.maintainer || null,
      also_known_as: doc.also_known_as || [],
      feed_url: feedUrl || "(pasted JSON)",
      _custom: true,
    };
    state.customRepos = [
      entry,
      ...state.customRepos.filter((r) => r.name !== entry.name),
    ];
    saveCustomRepos();
    renderExplore();
    renderReleases();
    return entry;
  }

  async function handleAddByUrl(ev) {
    ev.preventDefault();
    const urlInput = $("#add-url-input").value.trim();
    const status = $("#add-status");
    status.className = "form-status";
    status.textContent = "";

    if (!urlInput.startsWith("https://")) {
      status.className = "form-status error";
      status.textContent = "RFC-0001 requires an https:// URL for repo.json descriptors.";
      return;
    }

    try {
      const res = await fetch(urlInput, { headers: { Accept: "application/json" } });
      if (!res.ok) throw new Error(`HTTP ${res.status} ${res.statusText}`);
      const doc = await res.json();
      const errs = validateRepoDocClient(doc, urlInput);
      const blocking = errs.filter((e) => !e.startsWith("Strict host warning"));
      if (blocking.length) {
        status.className = "form-status error";
        status.textContent = "Validation failed: " + blocking.join(" ");
        return;
      }
      const added = upsertCustomRepo(doc, urlInput);
      const warn = errs.find((e) => e.startsWith("Strict host warning"));
      status.className = "form-status ok";
      status.textContent = `Added "${added.display_name}" to your directory.${warn ? " Note: " + warn : ""}`;
      showToast(`Subscribed to ${added.name}`);
      setTab("explore");
    } catch (err) {
      status.className = "form-status error";
      status.textContent = `Could not fetch URL (${err.message}). If the remote server does not send CORS headers, use the "Paste JSON" tab instead.`;
    }
  }

  function handleAddByJson(ev) {
    ev.preventDefault();
    const raw = $("#add-json-input").value.trim();
    const status = $("#add-status");
    status.className = "form-status";
    status.textContent = "";

    let doc;
    try {
      doc = JSON.parse(raw);
    } catch (err) {
      status.className = "form-status error";
      status.textContent = `Invalid JSON: ${err.message}`;
      return;
    }
    const errs = validateRepoDocClient(doc);
    if (errs.length) {
      status.className = "form-status error";
      status.textContent = "Validation failed: " + errs.join(" ");
      return;
    }
    const added = upsertCustomRepo(doc, "(pasted JSON)");
    status.className = "form-status ok";
    status.textContent = `Validated and added "${added.display_name}" to your directory.`;
    showToast(`Added ${added.name}`);
    setTab("explore");
  }

  function setTab(tab) {
    const valid = ["explore", "releases", "protocol"];
    state.activeTab = valid.includes(tab) ? tab : "explore";
    $$(".nav-tab").forEach((btn) => {
      const isCurrent = btn.dataset.tab === state.activeTab;
      btn.classList.toggle("active", isCurrent);
      btn.setAttribute("aria-selected", String(isCurrent));
    });
    $$(".view-panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === `view-${state.activeTab}`);
    });
    if (state.activeTab === "protocol" && !$("#inspector-output").dataset.loaded) {
      inspectEndpoint(".well-known/repo.json");
    }
  }

  async function inspectEndpoint(url) {
    const out = $("#inspector-output");
    if (!out) return;
    out.dataset.loaded = "1";
    out.textContent = `Fetching ${url}...`;
    $$("[data-inspect-url]").forEach((btn) => {
      btn.classList.toggle("btn-accent", btn.dataset.inspectUrl === url);
    });
    try {
      const res = await fetch(url);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      out.textContent = await res.text();
    } catch (err) {
      out.textContent = `Could not fetch ${url} in this context (${err.message}). Open over HTTPS or local HTTP server to inspect live responses.`;
    }
  }

  function wireEvents() {
    $$("[data-theme-value]").forEach((btn) => {
      btn.addEventListener("click", () => applyTheme(btn.dataset.themeValue));
    });

    $("#search-input")?.addEventListener("input", (ev) => {
      state.query = ev.target.value;
      if (state.activeTab !== "explore") setTab("explore");
      renderExplore();
    });

    $("#sort-select")?.addEventListener("change", (ev) => {
      state.sort = ev.target.value;
      renderExplore();
    });

    $$("[data-view-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.viewMode = btn.dataset.viewMode;
        $$("[data-view-mode]").forEach((b) =>
          b.classList.toggle("active", b.dataset.viewMode === state.viewMode)
        );
        renderExplore();
      });
    });

    $$(".nav-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        setTab(btn.dataset.tab);
        history.replaceState(null, "", `#${btn.dataset.tab}`);
      });
    });

    $("#open-add-modal")?.addEventListener("click", openAddModal);
    $("#close-add-modal")?.addEventListener("click", closeAddModal);
    $("#close-repo-modal")?.addEventListener("click", closeRepoModal);

    $("#add-modal")?.addEventListener("click", (ev) => {
      if (ev.target === ev.currentTarget) closeAddModal();
    });
    $("#repo-modal")?.addEventListener("click", (ev) => {
      if (ev.target === ev.currentTarget) closeRepoModal();
    });

    $$("[data-add-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const mode = btn.dataset.addMode;
        $$("[data-add-mode]").forEach((b) => b.classList.toggle("btn-accent", b === btn));
        $("#add-form-url").style.display = mode === "url" ? "block" : "none";
        $("#add-form-json").style.display = mode === "json" ? "block" : "none";
      });
    });

    $("#add-form-url")?.addEventListener("submit", handleAddByUrl);
    $("#add-form-json")?.addEventListener("submit", handleAddByJson);

    $("#fill-sample-json")?.addEventListener("click", () => {
      $("#add-json-input").value = JSON.stringify(
        {
          version: "1.0",
          name: "my-fossil-app",
          display_name: "My Sovereign Tool",
          description: "Self-hosted Fossil repository tested live in the vcss directory.",
          vcs: "fossil",
          authority_url: "https://code.example.org/my-fossil-app",
          clone_urls: [
            { protocol: "https", url: "https://code.example.org/my-fossil-app" },
          ],
          mirrors: [
            { type: "export", url: "https://github.com/example/my-fossil-app.git" },
          ],
          tags: ["fossil", "cli", "self-hosted"],
          license: "MIT",
          maintainer: { name: "Alex Example" },
          latest_release: {
            tag: "v0.1.0",
            date: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
          },
        },
        null,
        2
      );
    });

    // Global delegated clicks for dynamic filters, cards, copy buttons, inspector
    document.addEventListener("click", (ev) => {
      const target = ev.target.closest("button, a");
      if (!target) return;

      if (target.dataset.filterVcs) {
        const v = target.dataset.filterVcs;
        state.vcs = state.vcs === v ? null : v;
        renderExplore();
        return;
      }
      if (target.dataset.filterTag) {
        const t = target.dataset.filterTag;
        state.tag = state.tag === t ? null : t;
        renderExplore();
        return;
      }
      if (target.dataset.modalTag) {
        state.tag = target.dataset.modalTag;
        closeRepoModal();
        setTab("explore");
        renderExplore();
        return;
      }
      if (target.dataset.filterLicense) {
        const l = target.dataset.filterLicense;
        state.license = state.license === l ? null : l;
        renderExplore();
        return;
      }
      if (target.dataset.filterTrait) {
        const tr = target.dataset.filterTrait;
        state.trait = state.trait === tr ? null : tr;
        renderExplore();
        return;
      }
      if (target.dataset.clearFilter) {
        const which = target.dataset.clearFilter;
        if (which === "all" || which === "query") {
          state.query = "";
          if ($("#search-input")) $("#search-input").value = "";
        }
        if (which === "all" || which === "vcs") state.vcs = null;
        if (which === "all" || which === "tag") state.tag = null;
        if (which === "all" || which === "license") state.license = null;
        if (which === "all" || which === "trait") state.trait = null;
        renderExplore();
        return;
      }
      if (target.dataset.openRepo) {
        openRepoModal(target.dataset.openRepo);
        return;
      }
      if (target.dataset.copyCmd) {
        copyText(target.dataset.copyCmd, "Copied to clipboard");
        return;
      }
      if (target.dataset.removeCustom) {
        const name = target.dataset.removeCustom;
        state.customRepos = state.customRepos.filter((r) => r.name !== name);
        saveCustomRepos();
        renderExplore();
        renderReleases();
        showToast(`Removed ${name}`);
        return;
      }
      if (target.dataset.inspectUrl) {
        inspectEndpoint(target.dataset.inspectUrl);
      }
    });

    // Keyboard shortcuts
    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") {
        if ($("#repo-modal").classList.contains("open")) closeRepoModal();
        if ($("#add-modal").classList.contains("open")) closeAddModal();
        return;
      }
      const tag = (document.activeElement && document.activeElement.tagName) || "";
      if (ev.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(tag)) {
        ev.preventDefault();
        $("#search-input")?.focus();
      }
    });
  }

  function applyHashRoute() {
    const hash = decodeURIComponent(location.hash || "");
    if (hash.startsWith("#repo/")) {
      const slug = hash.slice("#repo/".length);
      const match = allRepos().find((r) => r.name === slug);
      if (match) {
        setTab("explore");
        openRepoModal(repoKey(match));
        return;
      }
    }
    if (hash === "#releases") {
      setTab("releases");
    } else if (hash === "#protocol") {
      setTab("protocol");
    } else {
      setTab("explore");
    }
  }

  function bootstrap() {
    initTheme();
    state.customRepos = loadCustomRepos();

    const embedded = $("#initial-catalog");
    if (embedded) {
      try {
        const parsed = JSON.parse(embedded.textContent || "{}");
        state.baseRepos = Array.isArray(parsed.repositories) ? parsed.repositories : [];
      } catch {
        state.baseRepos = [];
      }
    }

    wireEvents();
    renderExplore();
    renderReleases();
    applyHashRoute();

    // Refresh from live catalog.json when served over HTTP(S)
    if (location.protocol === "http:" || location.protocol === "https:") {
      fetch("catalog.json", { headers: { Accept: "application/json" } })
        .then((r) => (r.ok ? r.json() : null))
        .then((data) => {
          if (data && Array.isArray(data.repositories) && data.repositories.length) {
            state.baseRepos = data.repositories;
            renderExplore();
            renderReleases();
          }
        })
        .catch(() => {
          // Embedded catalog fallback already rendered.
        });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bootstrap);
  } else {
    bootstrap();
  }
})();
