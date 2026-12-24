/* ==========================================================================
   TalentRank AI — Shared Frontend Utilities & API Client
   ========================================================================== */

window.TalentRank = (function () {
  const ACTOR_KEY = "talentrank_actor";
  const STATUS_LABELS = {
    new: "New",
    screening: "Screening",
    shortlisted: "Shortlisted",
    interview: "Interview",
    offered: "Offered",
    rejected: "Rejected",
  };

  function getActor() {
    return localStorage.getItem(ACTOR_KEY) || "Sarah Chen (Lead Recruiter)";
  }

  function setActor(name) {
    localStorage.setItem(ACTOR_KEY, name);
  }

  function esc(str) {
    const div = document.createElement("div");
    div.textContent = str == null ? "" : String(str);
    return div.innerHTML;
  }

  function initials(name) {
    if (!name) return "??";
    const parts = String(name).trim().split(/\s+/);
    return parts.slice(0, 2).map((p) => p[0] || "").join("").toUpperCase();
  }

  function scoreClass(score) {
    const n = Number(score) || 0;
    if (n >= 80) return "score-high";
    if (n >= 65) return "score-mid";
    if (n >= 50) return "score-warn";
    return "score-low";
  }

  function scoreRingHTML(score, lg = false) {
    const val = Math.round(Number(score) || 0);
    return `<div class="score-ring ${scoreClass(val)} ${lg ? "lg" : ""}" style="--score:${val}">
      <div class="score-ring-inner">${val}%</div>
    </div>`;
  }

  function statusBadgeHTML(status) {
    const s = String(status || "new").toLowerCase();
    const label = STATUS_LABELS[s] || s;
    return `<span class="badge badge-${esc(s)}">${esc(label)}</span>`;
  }

  function formatDate(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  }

  function formatDateTime(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  }

  function formatBytes(bytes) {
    const b = Number(bytes) || 0;
    if (b < 1024) return `${b} B`;
    if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
    return `${(b / (1024 * 1024)).toFixed(1)} MB`;
  }

  function toast(message, type = "info") {
    let container = document.getElementById("toastContainer");
    if (!container) {
      container = document.createElement("div");
      container.id = "toastContainer";
      container.className = "toast-container";
      document.body.appendChild(container);
    }
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transform = "translateY(8px)";
      el.style.transition = "all 0.2s ease";
      setTimeout(() => el.remove(), 220);
    }, 3600);
  }

  async function api(url, options = {}) {
    const headers = Object.assign({ "X-Actor-Name": getActor() }, options.headers || {});
    const isFormData = options.body instanceof FormData;
    if (!isFormData && options.body && typeof options.body === "object") {
      headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(options.body);
    }
    const resp = await fetch(url, Object.assign({}, options, { headers }));
    const contentType = resp.headers.get("content-type") || "";
    const data = contentType.includes("application/json") ? await resp.json() : await resp.text();
    if (!resp.ok) {
      const errMsg = (data && data.error) || `Request failed (${resp.status})`;
      throw new Error(errMsg);
    }
    return data;
  }

  function openModal(id) {
    const el = document.getElementById(id);
    if (el) el.classList.add("open");
  }

  function closeModal(id) {
    const el = document.getElementById(id);
    if (el) el.classList.remove("open");
  }

  function initShell() {
    const actorSelect = document.getElementById("actorSelect");
    if (actorSelect) {
      actorSelect.value = getActor();
      actorSelect.addEventListener("change", () => {
        setActor(actorSelect.value);
        toast(`Switched active profile to ${actorSelect.value}`, "info");
      });
    }

    const menuBtn = document.getElementById("menuToggle");
    const sidebar = document.getElementById("sidebar");
    const overlay = document.getElementById("sidebarOverlay");
    if (menuBtn && sidebar && overlay) {
      menuBtn.addEventListener("click", () => {
        sidebar.classList.toggle("open");
        overlay.classList.toggle("open");
      });
      overlay.addEventListener("click", () => {
        sidebar.classList.remove("open");
        overlay.classList.remove("open");
      });
    }

    document.querySelectorAll(".modal-backdrop").forEach((bd) => {
      bd.addEventListener("click", (e) => {
        if (e.target === bd) bd.classList.remove("open");
      });
    });
  }

  document.addEventListener("DOMContentLoaded", initShell);

  return {
    STATUS_LABELS,
    getActor,
    setActor,
    esc,
    initials,
    scoreClass,
    scoreRingHTML,
    statusBadgeHTML,
    formatDate,
    formatDateTime,
    formatBytes,
    toast,
    api,
    openModal,
    closeModal,
  };
})();
