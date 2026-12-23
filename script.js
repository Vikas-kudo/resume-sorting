/* ==========================================================================
   Resume Sorting — Frontend Application Logic
   Connects all UI pages & workflows to the Flask REST API.
   No AWS credentials or secrets are ever handled in browser code.
   ========================================================================== */

(() => {
  "use strict";

  const PIPELINE_STATUSES = ["New", "Shortlisted", "Interview", "Hired", "Rejected"];

  // ---------- Utility Helpers ----------
  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function initials(name) {
    const parts = String(name || "?").trim().split(/\s+/).filter(Boolean);
    if (!parts.length) return "?";
    if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
    return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
  }

  function scoreColor(score) {
    const s = Number(score || 0);
    if (s >= 80) return "#10b981";
    if (s >= 65) return "#3b82f6";
    if (s >= 48) return "#f59e0b";
    return "#ef4444";
  }

  function fitBadgeClass(label) {
    const l = String(label || "").toLowerCase();
    if (l.includes("strong")) return "badge-success";
    if (l.includes("good")) return "badge-info";
    if (l.includes("moderate")) return "badge-warning";
    return "badge-danger";
  }

  function statusBadgeClass(status) {
    switch (status) {
      case "Shortlisted": return "badge-success";
      case "Interview": return "badge-purple";
      case "Hired": return "badge-success";
      case "Rejected": return "badge-danger";
      default: return "badge-info";
    }
  }

  function eventBadgeInfo(eventType) {
    const map = {
      HIGH_MATCH_ALERT: { label: "High Match", cls: "badge-success", bg: "#ecfdf5", fg: "#059669", icon: "★" },
      NEW_APPLICATION: { label: "New Resume", cls: "badge-info", bg: "#eff6ff", fg: "#2563eb", icon: "↑" },
      STATUS_CHANGED: { label: "Status Update", cls: "badge-purple", bg: "#f5f3ff", fg: "#7c3aed", icon: "⇄" },
      BULK_SHORTLIST_SUMMARY: { label: "Bulk Action", cls: "badge-warning", bg: "#fffbeb", fg: "#d97706", icon: "≡" },
      JOB_CREATED: { label: "New Job", cls: "badge-info", bg: "#e0f2fe", fg: "#0284c7", icon: "+" },
      JOB_RERANKED: { label: "Re-Ranked", cls: "badge-neutral", bg: "#f1f5f9", fg: "#475569", icon: "↻" },
      SYSTEM_TEST: { label: "Test Alert", cls: "badge-neutral", bg: "#f1f5f9", fg: "#475569", icon: "✓" },
    };
    return map[eventType] || { label: eventType || "Event", cls: "badge-neutral", bg: "#f1f5f9", fg: "#475569", icon: "•" };
  }

  function formatDate(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  }

  function formatDateTime(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  }

  function showToast(message, type = "info") {
    const container = document.getElementById("toastContainer");
    if (!container) return;
    const toast = document.createElement("div");
    toast.className = `toast ${type}`;
    toast.innerHTML = `<div style="flex:1;">${escapeHtml(message)}</div>`;
    container.appendChild(toast);
    setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transition = "opacity 220ms ease";
      setTimeout(() => toast.remove(), 240);
    }, 4200);
  }

  async function apiFetch(url, options = {}) {
    const config = { ...options };
    if (config.body && !(config.body instanceof FormData) && typeof config.body === "object") {
      config.headers = { "Content-Type": "application/json", ...(config.headers || {}) };
      config.body = JSON.stringify(config.body);
    }
    const resp = await fetch(url, config);
    const contentType = resp.headers.get("content-type") || "";
    const payload = contentType.includes("application/json") ? await resp.json() : await resp.text();
    if (!resp.ok) {
      const msg = (payload && typeof payload === "object" && payload.error) ? payload.error : `Request failed (${resp.status})`;
      throw new Error(msg);
    }
    return payload;
  }

  function renderScoreRing(score, size = 112) {
    const s = Math.max(0, Math.min(100, Number(score || 0)));
    const stroke = 10;
    const r = (size - stroke) / 2;
    const circ = 2 * Math.PI * r;
    const offset = circ - (s / 100) * circ;
    const color = scoreColor(s);
    return `
      <div class="score-ring" style="width:${size}px;height:${size}px;">
        <svg width="${size}" height="${size}" style="transform:rotate(-90deg);">
          <circle cx="${size / 2}" cy="${size / 2}" r="${r}" stroke="#e2e8f0" stroke-width="${stroke}" fill="none"/>
          <circle cx="${size / 2}" cy="${size / 2}" r="${r}" stroke="${color}" stroke-width="${stroke}"
                  fill="none" stroke-linecap="round"
                  stroke-dasharray="${circ}" stroke-dashoffset="${offset}"
                  style="transition:stroke-dashoffset 450ms ease;"/>
        </svg>
        <div class="score-ring-label">
          <strong style="color:${color};">${s.toFixed(1)}</strong>
          <span>/ 100</span>
        </div>
      </div>`;
  }

  function renderBreakdownBars(breakdown = {}, weights = null) {
    const items = [
      { key: "skills", label: "Skills Match", color: "#4f46e5" },
      { key: "experience", label: "Experience Match", color: "#0ea5e9" },
      { key: "education", label: "Education Match", color: "#8b5cf6" },
      { key: "semantic", label: "Semantic Relevance", color: "#10b981" },
    ];
    return items.map((item) => {
      const val = Number(breakdown[item.key] ?? 0);
      const wLabel = weights && weights[item.key] !== undefined ? ` (${weights[item.key]}% wt)` : "";
      return `
        <div class="breakdown-row">
          <div class="breakdown-meta">
            <span>${item.label}${wLabel}</span>
            <span>${val.toFixed(1)} / 100</span>
          </div>
          <div class="progress-track">
            <div class="progress-fill" style="width:${Math.min(100, val)}%;background:${item.color};"></div>
          </div>
        </div>`;
    }).join("");
  }

  function renderSkillTags(skills = [], cls = "") {
    if (!skills.length) return `<span class="text-muted text-sm">None detected</span>`;
    return `<div class="skill-list">${skills.map((s) => `<span class="skill-tag ${cls}">${escapeHtml(s)}</span>`).join("")}</div>`;
  }

  function setupDropzone(zoneId, inputId, onFilesSelected) {
    const zone = document.getElementById(zoneId);
    const input = document.getElementById(inputId);
    if (!zone || !input) return;

    zone.addEventListener("click", () => input.click());
    zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("dragover"); });
    zone.addEventListener("dragleave", () => zone.classList.remove("dragover"));
    zone.addEventListener("drop", (e) => {
      e.preventDefault();
      zone.classList.remove("dragover");
      if (e.dataTransfer?.files?.length) {
        input.files = e.dataTransfer.files;
        onFilesSelected(e.dataTransfer.files);
      }
    });
    input.addEventListener("change", () => {
      if (input.files?.length) onFilesSelected(input.files);
    });
  }

  // ---------- Sidebar Mobile Toggle ----------
  function initNavigation() {
    const toggle = document.getElementById("menuToggle");
    const sidebar = document.getElementById("sidebar");
    const backdrop = document.getElementById("sidebarBackdrop");
    if (!toggle || !sidebar || !backdrop) return;
    const close = () => { sidebar.classList.remove("open"); backdrop.classList.remove("open"); };
    toggle.addEventListener("click", () => {
      sidebar.classList.toggle("open");
      backdrop.classList.toggle("open");
    });
    backdrop.addEventListener("click", close);
  }

  // ==========================================================================
  // PAGE: Dashboard (index.html)
  // ==========================================================================
  async function initDashboard() {
    try {
      const data = await apiFetch("/api/dashboard");
      const k = data.kpis;
      document.getElementById("kpiOpenJobs").textContent = k.open_jobs;
      document.getElementById("kpiTotalJobsFoot").textContent = `${k.total_jobs} total role(s) configured`;
      document.getElementById("kpiCandidates").textContent = k.total_candidates;
      document.getElementById("kpiShortlistedFoot").textContent = `${k.shortlisted} shortlisted / active`;
      document.getElementById("kpiStrongMatches").textContent = k.strong_matches;
      document.getElementById("kpiAvgScore").textContent = `${Number(k.avg_score || 0).toFixed(1)}`;
      document.getElementById("kpiNotifFoot").textContent = `${k.notifications_count} alert(s) logged`;

      // Score distribution chart
      const maxBucket = Math.max(1, ...data.score_distribution.map((b) => b.count));
      document.getElementById("scoreDistChart").innerHTML = data.score_distribution.map((b) => `
        <div class="chart-bar-row">
          <span style="font-weight:700;color:#475569;">${escapeHtml(b.label)}</span>
          <div class="chart-bar-track">
            <div class="chart-bar-fill" style="width:${(b.count / maxBucket) * 100}%;background:${b.color};"></div>
          </div>
          <span style="text-align:right;font-weight:800;">${b.count}</span>
        </div>`).join("");

      // Pipeline stages
      const totalC = Math.max(1, k.total_candidates);
      document.getElementById("pipelineChart").innerHTML = `<div class="pipeline-list">` +
        PIPELINE_STATUSES.map((st) => {
          const count = data.pipeline[st] || 0;
          const pct = Math.round((count / totalC) * 100);
          return `
            <div>
              <div class="pipeline-row mb-12" style="margin-bottom:4px;">
                <span class="badge ${statusBadgeClass(st)}">${escapeHtml(st)}</span>
                <span class="pipeline-count">${count} <span class="text-muted" style="font-weight:500;font-size:11.5px;">(${pct}%)</span></span>
              </div>
              <div class="progress-track">
                <div class="progress-fill" style="width:${pct}%;background:#4f46e5;"></div>
              </div>
            </div>`;
        }).join("") + `</div>`;

      // Top candidates
      const topBody = document.getElementById("topCandidatesBody");
      if (!data.top_candidates.length) {
        topBody.innerHTML = `<tr><td colspan="5" class="empty-state">No candidates yet. Upload a resume to start ranking.</td></tr>`;
      } else {
        topBody.innerHTML = data.top_candidates.map((c) => `
          <tr>
            <td>
              <div class="candidate-cell">
                <div class="avatar">${escapeHtml(initials(c.full_name))}</div>
                <div>
                  <a class="candidate-name" href="/candidates/${encodeURIComponent(c.candidate_id)}">${escapeHtml(c.full_name)}</a>
                  <span class="candidate-meta">${escapeHtml(c.current_title || c.location || c.email || "")}</span>
                </div>
              </div>
            </td>
            <td><span class="text-sm">${escapeHtml(c.job_title)}</span></td>
            <td class="score-bar-cell">
              <span class="score-number" style="color:${scoreColor(c.score_total)};">${Number(c.score_total).toFixed(1)}</span>
              <div class="progress-track"><div class="progress-fill" style="width:${c.score_total}%;background:${scoreColor(c.score_total)};"></div></div>
            </td>
            <td><span class="badge ${statusBadgeClass(c.status)}">${escapeHtml(c.status)}</span></td>
            <td><a class="btn btn-secondary btn-sm" href="/candidates/${encodeURIComponent(c.candidate_id)}">Review</a></td>
          </tr>`).join("");
      }

      // Skill gaps
      const gapsEl = document.getElementById("skillGapsList");
      if (!data.top_skill_gaps.length) {
        gapsEl.innerHTML = `<div class="empty-state">No recurring required-skill gaps found.</div>`;
      } else {
        const maxGap = Math.max(1, ...data.top_skill_gaps.map((g) => g.count));
        gapsEl.innerHTML = data.top_skill_gaps.map((g) => `
          <div class="breakdown-row">
            <div class="breakdown-meta">
              <span>${escapeHtml(g.skill)}</span>
              <span style="color:#dc2626;">${g.count} candidate(s) missing</span>
            </div>
            <div class="progress-track">
              <div class="progress-fill" style="width:${(g.count / maxGap) * 100}%;background:#ef4444;"></div>
            </div>
          </div>`).join("");
      }

      // Job stats
      const jobBody = document.getElementById("jobStatsBody");
      if (!data.job_stats.length) {
        jobBody.innerHTML = `<tr><td colspan="4" class="empty-state">No job roles created yet.</td></tr>`;
      } else {
        jobBody.innerHTML = data.job_stats.map((j) => `
          <tr>
            <td>
              <a class="candidate-name" href="/candidates?job_id=${encodeURIComponent(j.job_id)}">${escapeHtml(j.title)}</a>
              <span class="candidate-meta">${escapeHtml(j.department)} · ${escapeHtml(j.location)}</span>
            </td>
            <td><strong>${j.candidate_count}</strong></td>
            <td><strong>${j.shortlisted_count}</strong></td>
            <td><span class="score-number" style="color:${scoreColor(j.avg_score)};">${Number(j.avg_score).toFixed(1)}</span></td>
          </tr>`).join("");
      }

      // Recent notifications
      const notifEl = document.getElementById("recentNotificationsFeed");
      if (!data.recent_notifications.length) {
        notifEl.innerHTML = `<div class="empty-state">No notifications emitted yet.</div>`;
      } else {
        notifEl.innerHTML = data.recent_notifications.map((n) => {
          const info = eventBadgeInfo(n.event_type);
          return `
            <div class="notif-item">
              <div class="notif-icon" style="background:${info.bg};color:${info.fg};">${info.icon}</div>
              <div class="notif-body">
                <div class="notif-title">${escapeHtml(n.subject)}</div>
                <div class="notif-msg">${escapeHtml(n.message)}</div>
                <div class="notif-meta">
                  <span class="badge ${info.cls}">${escapeHtml(info.label)}</span>
                  <span>${escapeHtml(n.channel)}</span>
                  <span>${formatDateTime(n.created_at)}</span>
                </div>
              </div>
            </div>`;
        }).join("");
      }
    } catch (err) {
      showToast(`Failed to load dashboard: ${err.message}`, "error");
    }
  }

  // ==========================================================================
  // PAGE: Job Roles & Criteria (jobs.html)
  // ==========================================================================
  function initJobsPage() {
    const grid = document.getElementById("jobsGrid");
    const modal = document.getElementById("jobModal");
    const form = document.getElementById("jobForm");
    let jobsCache = [];

    const sliderIds = ["wSkills", "wExp", "wEdu", "wSem"];
    const valIds = ["wSkillsVal", "wExpVal", "wEduVal", "wSemVal"];

    function updateWeightSummary() {
      const vals = sliderIds.map((id) => Number(document.getElementById(id).value || 0));
      const sum = vals.reduce((a, b) => a + b, 0);
      sliderIds.forEach((id, i) => {
        document.getElementById(valIds[i]).textContent = `${vals[i]}%`;
      });
      const badge = document.getElementById("weightSumBadge");
      badge.textContent = sum === 100 ? "Total: 100%" : `Raw: ${sum}% (auto-normalized)`;
      badge.className = `badge ${sum === 100 ? "badge-success" : "badge-warning"}`;
    }
    sliderIds.forEach((id) => document.getElementById(id).addEventListener("input", updateWeightSummary));

    function openModal(job = null) {
      form.reset();
      document.getElementById("jobIdInput").value = job ? job.job_id : "";
      document.getElementById("jobModalTitle").textContent = job ? `Edit: ${job.title}` : "Create Job Role";
      document.getElementById("jobTitle").value = job ? job.title : "";
      document.getElementById("jobDepartment").value = job ? (job.department || "") : "Engineering";
      document.getElementById("jobLocation").value = job ? (job.location || "") : "Remote";
      document.getElementById("jobType").value = job ? (job.employment_type || "Full-Time") : "Full-Time";
      document.getElementById("jobStatus").value = job ? (job.status || "Open") : "Open";
      document.getElementById("jobMinExp").value = job ? (job.min_experience ?? 0) : 3;
      document.getElementById("jobEducation").value = job ? (job.education_level || "Bachelor's") : "Bachelor's";
      document.getElementById("jobThreshold").value = job ? (job.auto_shortlist_threshold ?? 80) : 80;
      document.getElementById("jobRequiredSkills").value = job ? (job.required_skills || []).join(", ") : "";
      document.getElementById("jobPreferredSkills").value = job ? (job.preferred_skills || []).join(", ") : "";
      document.getElementById("jobDescription").value = job ? (job.description || "") : "";
      const w = (job && job.weights) || { skills: 45, experience: 25, education: 10, semantic: 20 };
      document.getElementById("wSkills").value = w.skills ?? 45;
      document.getElementById("wExp").value = w.experience ?? 25;
      document.getElementById("wEdu").value = w.education ?? 10;
      document.getElementById("wSem").value = w.semantic ?? 20;
      updateWeightSummary();
      modal.classList.add("open");
    }

    function closeModal() { modal.classList.remove("open"); }
    document.getElementById("newJobBtn").addEventListener("click", () => openModal(null));
    document.getElementById("closeJobModal").addEventListener("click", closeModal);
    document.getElementById("cancelJobModal").addEventListener("click", closeModal);
    modal.addEventListener("click", (e) => { if (e.target === modal) closeModal(); });

    async function loadJobs() {
      try {
        const res = await apiFetch("/api/jobs");
        jobsCache = res.jobs || [];
        if (!jobsCache.length) {
          grid.innerHTML = `<div class="card"><div class="card-body empty-state"><h4>No job roles yet</h4><p>Create your first open role to configure AI ranking criteria.</p></div></div>`;
          return;
        }
        grid.innerHTML = jobsCache.map((j) => {
          const w = j.weights || {};
          const stClass = j.status === "Open" ? "badge-success" : (j.status === "Paused" ? "badge-warning" : "badge-neutral");
          return `
            <div class="card job-card">
              <div class="card-body">
                <div class="flex-between mb-12" style="align-items:flex-start;">
                  <div>
                    <h3 style="font-size:16px;">${escapeHtml(j.title)}</h3>
                    <div class="text-sm text-muted mt-8" style="margin-top:3px;">${escapeHtml(j.department)} · ${escapeHtml(j.location)} · ${escapeHtml(j.employment_type)}</div>
                  </div>
                  <span class="badge ${stClass}">${escapeHtml(j.status)}</span>
                </div>
                <p class="text-sm" style="color:#475569;margin-bottom:10px;">${escapeHtml((j.description || "").slice(0, 150))}${(j.description || "").length > 150 ? "…" : ""}</p>
                <div class="job-stats-row">
                  <div><strong>${j.candidate_count}</strong><span>Applicants</span></div>
                  <div><strong>${j.shortlisted_count}</strong><span>Shortlisted</span></div>
                  <div><strong style="color:${scoreColor(j.avg_score)};">${Number(j.avg_score).toFixed(1)}</strong><span>Avg Score</span></div>
                </div>
                <div class="text-sm" style="font-weight:700;margin-bottom:5px;">Required Skills (${(j.required_skills || []).length})</div>
                ${renderSkillTags(j.required_skills || [], "matched")}
                <div class="text-sm text-muted mt-12">
                  Min Exp: <strong>${j.min_experience} yrs</strong> · Edu: <strong>${escapeHtml(j.education_level)}</strong> · Alert ≥ <strong>${j.auto_shortlist_threshold}</strong>
                </div>
                <div class="text-sm text-muted mt-8">
                  Weights: Skills ${w.skills ?? 45}% · Exp ${w.experience ?? 25}% · Edu ${w.education ?? 10}% · Semantic ${w.semantic ?? 20}%
                </div>
              </div>
              <div style="padding:12px 18px;border-top:1px solid #e2e8f0;background:#f8fafc;display:flex;gap:8px;flex-wrap:wrap;justify-content:space-between;">
                <a class="btn btn-secondary btn-sm" href="/candidates?job_id=${encodeURIComponent(j.job_id)}">View Ranked</a>
                <div class="flex gap-8">
                  <button class="btn btn-ghost btn-sm" type="button" data-rerank="${escapeHtml(j.job_id)}">Re-Rank</button>
                  <button class="btn btn-ghost btn-sm" type="button" data-edit="${escapeHtml(j.job_id)}">Edit</button>
                  <button class="btn btn-ghost btn-sm" type="button" style="color:#dc2626;" data-delete="${escapeHtml(j.job_id)}">Delete</button>
                </div>
              </div>
            </div>`;
        }).join("");

        grid.querySelectorAll("[data-edit]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const job = jobsCache.find((x) => x.job_id === btn.dataset.edit);
            if (job) openModal(job);
          });
        });
        grid.querySelectorAll("[data-rerank]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            btn.disabled = true;
            try {
              const r = await apiFetch(`/api/jobs/${encodeURIComponent(btn.dataset.rerank)}/rerank`, { method: "POST" });
              showToast(`Re-ranked ${r.reranked} candidate(s) successfully.`, "success");
              loadJobs();
            } catch (err) {
              showToast(err.message, "error");
            } finally {
              btn.disabled = false;
            }
          });
        });
        grid.querySelectorAll("[data-delete]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            const job = jobsCache.find((x) => x.job_id === btn.dataset.delete);
            if (!confirm(`Delete job role "${job ? job.title : btn.dataset.delete}"?`)) return;
            try {
              await apiFetch(`/api/jobs/${encodeURIComponent(btn.dataset.delete)}`, { method: "DELETE" });
              showToast("Job role deleted.", "success");
              loadJobs();
            } catch (err) {
              showToast(err.message, "error");
            }
          });
        });
      } catch (err) {
        grid.innerHTML = `<div class="alert alert-danger">${escapeHtml(err.message)}</div>`;
      }
    }

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const jobId = document.getElementById("jobIdInput").value;
      const payload = {
        title: document.getElementById("jobTitle").value.trim(),
        department: document.getElementById("jobDepartment").value.trim(),
        location: document.getElementById("jobLocation").value.trim(),
        employment_type: document.getElementById("jobType").value,
        status: document.getElementById("jobStatus").value,
        min_experience: Number(document.getElementById("jobMinExp").value || 0),
        education_level: document.getElementById("jobEducation").value,
        auto_shortlist_threshold: Number(document.getElementById("jobThreshold").value || 80),
        required_skills: document.getElementById("jobRequiredSkills").value,
        preferred_skills: document.getElementById("jobPreferredSkills").value,
        description: document.getElementById("jobDescription").value.trim(),
        weights: {
          skills: Number(document.getElementById("wSkills").value),
          experience: Number(document.getElementById("wExp").value),
          education: Number(document.getElementById("wEdu").value),
          semantic: Number(document.getElementById("wSem").value),
        },
        rerank: true,
      };
      const btn = document.getElementById("saveJobBtn");
      btn.disabled = true;
      try {
        if (jobId) {
          const res = await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}`, { method: "PUT", body: payload });
          showToast(`Job updated & ${res.reranked_candidates} candidate(s) re-ranked.`, "success");
        } else {
          await apiFetch("/api/jobs", { method: "POST", body: payload });
          showToast("Job role created and SNS event published.", "success");
        }
        closeModal();
        loadJobs();
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        btn.disabled = false;
      }
    });

    loadJobs();
  }

  // ==========================================================================
  // PAGE: Ranked Candidates (candidates.html)
  // ==========================================================================
  function initCandidatesPage() {
    const tbody = document.getElementById("candidatesTableBody");
    const summary = document.getElementById("candidatesSummary");
    const selectAll = document.getElementById("selectAllCandidates");
    const bulkBar = document.getElementById("bulkActionBar");
    const selectedCount = document.getElementById("selectedCount");
    const selectedIds = new Set();

    const fSearch = document.getElementById("fSearch");
    const fJob = document.getElementById("fJob");
    const fStatus = document.getElementById("fStatus");
    const fMinScore = document.getElementById("fMinScore");
    const fMinScoreLabel = document.getElementById("fMinScoreLabel");
    const fMinExp = document.getElementById("fMinExp");
    const fEducation = document.getElementById("fEducation");
    const fSkill = document.getElementById("fSkill");
    const fSort = document.getElementById("fSort");

    function getParams() {
      const p = new URLSearchParams();
      if (fSearch.value.trim()) p.set("q", fSearch.value.trim());
      if (fJob.value && fJob.value !== "all") p.set("job_id", fJob.value);
      if (fStatus.value && fStatus.value !== "all") p.set("status", fStatus.value);
      if (Number(fMinScore.value) > 0) p.set("min_score", fMinScore.value);
      if (fMinExp.value && Number(fMinExp.value) > 0) p.set("min_exp", fMinExp.value);
      if (fEducation.value && fEducation.value !== "all") p.set("education", fEducation.value);
      if (fSkill.value.trim()) p.set("skill", fSkill.value.trim());
      p.set("sort", fSort.value || "score_desc");
      return p;
    }

    function updateBulkBar() {
      selectedCount.textContent = selectedIds.size;
      bulkBar.classList.toggle("visible", selectedIds.size > 0);
    }

    async function loadJobFilter() {
      const res = await apiFetch("/api/jobs");
      const urlJob = new URLSearchParams(window.location.search).get("job_id");
      const urlSort = new URLSearchParams(window.location.search).get("sort");
      fJob.innerHTML = `<option value="all">All Roles</option>` +
        (res.jobs || []).map((j) => `<option value="${escapeHtml(j.job_id)}">${escapeHtml(j.title)}</option>`).join("");
      if (urlJob) fJob.value = urlJob;
      if (urlSort) fSort.value = urlSort;
    }

    async function loadCandidates() {
      try {
        const params = getParams();
        const res = await apiFetch(`/api/candidates?${params.toString()}`);
        const list = res.candidates || [];
        summary.textContent = `Showing ${res.count} of ${res.total} evaluated candidate(s)`;
        selectedIds.clear();
        selectAll.checked = false;
        updateBulkBar();

        if (!list.length) {
          tbody.innerHTML = `<tr><td colspan="9" class="empty-state">No candidates match your current filters.</td></tr>`;
          return;
        }
        tbody.innerHTML = list.map((c, idx) => {
          const reqCount = (c.matched_required_skills || []).length + (c.missing_required_skills || []).length;
          const matchCount = (c.matched_required_skills || []).length;
          return `
            <tr>
              <td><input type="checkbox" class="row-check" data-id="${escapeHtml(c.candidate_id)}" aria-label="Select ${escapeHtml(c.full_name)}"></td>
              <td><strong>#${idx + 1}</strong></td>
              <td>
                <div class="candidate-cell">
                  <div class="avatar">${escapeHtml(initials(c.full_name))}</div>
                  <div>
                    <a class="candidate-name" href="/candidates/${encodeURIComponent(c.candidate_id)}">${escapeHtml(c.full_name)}</a>
                    <span class="candidate-meta">${escapeHtml(c.current_title || c.email || c.location || "—")}</span>
                  </div>
                </div>
              </td>
              <td><span class="text-sm">${escapeHtml(c.job_title)}</span></td>
              <td class="score-bar-cell">
                <div class="flex-between" style="gap:6px;">
                  <span class="score-number" style="color:${scoreColor(c.score_total)};">${Number(c.score_total).toFixed(1)}</span>
                  <span class="badge ${fitBadgeClass(c.fit_label)}" style="font-size:10px;padding:2px 6px;">${escapeHtml(c.fit_label.replace(" Match", ""))}</span>
                </div>
                <div class="progress-track"><div class="progress-fill" style="width:${c.score_total}%;background:${scoreColor(c.score_total)};"></div></div>
              </td>
              <td>
                <div class="text-sm" style="font-weight:700;margin-bottom:3px;">${matchCount}/${reqCount} required</div>
                <div class="skill-list">
                  ${(c.matched_required_skills || []).slice(0, 3).map((s) => `<span class="skill-tag matched">${escapeHtml(s)}</span>`).join("")}
                  ${(c.missing_required_skills || []).slice(0, 1).map((s) => `<span class="skill-tag missing">−${escapeHtml(s)}</span>`).join("")}
                </div>
              </td>
              <td>
                <div class="text-sm"><strong>${Number(c.experience_years || 0).toFixed(1)} yrs</strong></div>
                <div class="text-sm text-muted">${escapeHtml(c.education_level || "—")}</div>
              </td>
              <td>
                <select class="form-control status-select" data-id="${escapeHtml(c.candidate_id)}" style="padding:5px 8px;font-size:12px;min-width:116px;">
                  ${PIPELINE_STATUSES.map((st) => `<option value="${st}" ${c.status === st ? "selected" : ""}>${st}</option>`).join("")}
                </select>
              </td>
              <td>
                <div class="flex gap-8">
                  <a class="btn btn-secondary btn-sm" href="/candidates/${encodeURIComponent(c.candidate_id)}">Profile</a>
                  <button class="btn btn-ghost btn-sm" type="button" style="color:#dc2626;" data-del="${escapeHtml(c.candidate_id)}" title="Delete">✕</button>
                </div>
              </td>
            </tr>`;
        }).join("");

        tbody.querySelectorAll(".row-check").forEach((chk) => {
          chk.addEventListener("change", () => {
            if (chk.checked) selectedIds.add(chk.dataset.id);
            else selectedIds.delete(chk.dataset.id);
            updateBulkBar();
          });
        });
        tbody.querySelectorAll(".status-select").forEach((sel) => {
          sel.addEventListener("change", async () => {
            try {
              await apiFetch(`/api/candidates/${encodeURIComponent(sel.dataset.id)}/status`, {
                method: "PATCH",
                body: { status: sel.value },
              });
              showToast(`Candidate status updated to ${sel.value} (SNS event triggered).`, "success");
            } catch (err) {
              showToast(err.message, "error");
              loadCandidates();
            }
          });
        });
        tbody.querySelectorAll("[data-del]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            if (!confirm("Permanently remove this candidate profile?")) return;
            try {
              await apiFetch(`/api/candidates/${encodeURIComponent(btn.dataset.del)}`, { method: "DELETE" });
              showToast("Candidate removed.", "success");
              loadCandidates();
            } catch (err) {
              showToast(err.message, "error");
            }
          });
        });
      } catch (err) {
        tbody.innerHTML = `<tr><td colspan="9" class="alert alert-danger">${escapeHtml(err.message)}</td></tr>`;
      }
    }

    selectAll.addEventListener("change", () => {
      tbody.querySelectorAll(".row-check").forEach((chk) => {
        chk.checked = selectAll.checked;
        if (chk.checked) selectedIds.add(chk.dataset.id);
        else selectedIds.delete(chk.dataset.id);
      });
      updateBulkBar();
    });

    document.querySelectorAll("[data-bulk-status]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!selectedIds.size) return;
        try {
          const r = await apiFetch("/api/candidates/bulk-status", {
            method: "POST",
            body: { candidate_ids: Array.from(selectedIds), status: btn.dataset.bulkStatus },
          });
          showToast(`Updated ${r.updated_count} candidate(s) to ${r.status}.`, "success");
          loadCandidates();
        } catch (err) {
          showToast(err.message, "error");
        }
      });
    });

    document.getElementById("compareSelectedBtn").addEventListener("click", () => {
      if (selectedIds.size < 2) {
        showToast("Select at least 2 candidates to compare.", "info");
        return;
      }
      const ids = Array.from(selectedIds).slice(0, 4).join(",");
      window.location.href = `/compare?ids=${encodeURIComponent(ids)}`;
    });

    document.getElementById("exportCsvBtn").addEventListener("click", () => {
      window.location.href = `/api/candidates/export?${getParams().toString()}`;
    });

    let debounceTimer = null;
    const triggerReload = () => { clearTimeout(debounceTimer); debounceTimer = setTimeout(loadCandidates, 200); };
    [fSearch, fSkill, fMinExp].forEach((el) => el.addEventListener("input", triggerReload));
    [fJob, fStatus, fEducation, fSort].forEach((el) => el.addEventListener("change", loadCandidates));
    fMinScore.addEventListener("input", () => {
      fMinScoreLabel.textContent = fMinScore.value;
      triggerReload();
    });

    document.getElementById("resetFiltersBtn").addEventListener("click", () => {
      fSearch.value = ""; fJob.value = "all"; fStatus.value = "all";
      fMinScore.value = "0"; fMinScoreLabel.textContent = "0";
      fMinExp.value = ""; fEducation.value = "all"; fSkill.value = "";
      fSort.value = "score_desc";
      loadCandidates();
    });

    loadJobFilter().then(loadCandidates).catch((err) => showToast(err.message, "error"));
  }

  // ==========================================================================
  // PAGE: Upload & AI Score (upload.html)
  // ==========================================================================
  function initUploadPage() {
    // Tabs
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
        document.querySelectorAll(".tab-panel").forEach((p) => p.classList.add("hidden"));
        btn.classList.add("active");
        document.getElementById(`tab-${btn.dataset.tab}`).classList.remove("hidden");
      });
    });

    const uJob = document.getElementById("uJob");
    const bJob = document.getElementById("bJob");
    apiFetch("/api/jobs").then((res) => {
      const options = (res.jobs || []).map((j) =>
        `<option value="${escapeHtml(j.job_id)}">${escapeHtml(j.title)} (${escapeHtml(j.status)})</option>`
      ).join("");
      uJob.innerHTML = options || `<option value="">No jobs available — create one first</option>`;
      bJob.innerHTML = options || `<option value="">No jobs available — create one first</option>`;
    }).catch((err) => showToast(err.message, "error"));

    setupDropzone("singleDropzone", "uFile", (files) => {
      document.getElementById("uFileName").textContent = `Selected: ${files[0].name}`;
    });
    setupDropzone("bulkDropzone", "bFiles", (files) => {
      document.getElementById("bulkFileCount").textContent = `${files.length} file(s) ready for batch ranking`;
    });

    function buildSingleFormData() {
      const fd = new FormData();
      fd.append("job_id", uJob.value);
      fd.append("full_name", document.getElementById("uFullName").value.trim());
      fd.append("email", document.getElementById("uEmail").value.trim());
      fd.append("phone", document.getElementById("uPhone").value.trim());
      fd.append("location", document.getElementById("uLocation").value.trim());
      fd.append("current_title", document.getElementById("uTitle").value.trim());
      fd.append("resume_text", document.getElementById("uResumeText").value.trim());
      fd.append("auto_shortlist", document.getElementById("uAutoShortlist").checked ? "true" : "false");
      const fileInput = document.getElementById("uFile");
      if (fileInput.files?.[0]) fd.append("resume_file", fileInput.files[0]);
      return fd;
    }

    function renderPreview(data) {
      const a = data.analysis;
      const ex = data.extracted || {};
      const badge = document.getElementById("previewBadge");
      badge.textContent = a.fit_label;
      badge.className = `badge ${fitBadgeClass(a.fit_label)}`;

      // Auto-fill detected fields if empty
      if (!document.getElementById("uFullName").value && ex.full_name) document.getElementById("uFullName").value = ex.full_name;
      if (!document.getElementById("uEmail").value && ex.email) document.getElementById("uEmail").value = ex.email;
      if (!document.getElementById("uPhone").value && ex.phone) document.getElementById("uPhone").value = ex.phone;
      if (!document.getElementById("uLocation").value && ex.location) document.getElementById("uLocation").value = ex.location;
      if (!document.getElementById("uTitle").value && ex.current_title) document.getElementById("uTitle").value = ex.current_title;

      document.getElementById("previewResultArea").innerHTML = `
        <div class="flex" style="align-items:center;gap:20px;flex-wrap:wrap;margin-bottom:16px;">
          ${renderScoreRing(a.score_total, 114)}
          <div style="flex:1;min-width:200px;">
            <h3 style="font-size:17px;">${escapeHtml(ex.full_name || "Candidate Resume")}</h3>
            <div class="text-sm text-muted mb-12">Evaluated against <strong>${escapeHtml(data.job_title)}</strong></div>
            <p class="text-sm" style="color:#334155;">${escapeHtml(a.ai_summary)}</p>
          </div>
        </div>
        <div class="divider"></div>
        <h4 style="font-size:13px;margin-bottom:10px;">Weighted Score Breakdown</h4>
        ${renderBreakdownBars(a.score_breakdown, a.weights_used)}
        <div class="divider"></div>
        <div class="grid-2" style="margin-bottom:0;gap:14px;">
          <div>
            <div class="text-sm" style="font-weight:700;margin-bottom:6px;color:#059669;">Matched Required Skills (${(a.matched_required_skills || []).length})</div>
            ${renderSkillTags(a.matched_required_skills, "matched")}
          </div>
          <div>
            <div class="text-sm" style="font-weight:700;margin-bottom:6px;color:#dc2626;">Missing Required Skills (${(a.missing_required_skills || []).length})</div>
            ${renderSkillTags(a.missing_required_skills, "missing")}
          </div>
        </div>
        <div class="mt-16">
          <div class="text-sm" style="font-weight:700;margin-bottom:6px;color:#0284c7;">Bonus / Preferred Skills Matched</div>
          ${renderSkillTags(a.matched_preferred_skills, "preferred")}
        </div>
        <div class="mt-16 text-sm text-muted">
          Detected Experience: <strong>${Number(a.experience_years || 0).toFixed(1)} yrs</strong> ·
          Education: <strong>${escapeHtml(a.education_level)}</strong>
        </div>`;
    }

    document.getElementById("previewScoreBtn").addEventListener("click", async () => {
      const btn = document.getElementById("previewScoreBtn");
      btn.disabled = true;
      btn.textContent = "Analyzing…";
      try {
        const res = await apiFetch("/api/candidates/analyze", { method: "POST", body: buildSingleFormData() });
        renderPreview(res);
        showToast("AI evaluation preview generated.", "success");
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        btn.disabled = false;
        btn.textContent = "Preview AI Score";
      }
    });

    document.getElementById("singleUploadForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = document.getElementById("saveCandidateBtn");
      btn.disabled = true;
      btn.textContent = "Saving…";
      try {
        const cand = await apiFetch("/api/candidates", { method: "POST", body: buildSingleFormData() });
        showToast(`Saved ${cand.full_name} — Score ${cand.score_total}/100 (${cand.status}).`, "success");
        setTimeout(() => { window.location.href = `/candidates/${encodeURIComponent(cand.candidate_id)}`; }, 650);
      } catch (err) {
        showToast(err.message, "error");
        btn.disabled = false;
        btn.textContent = "Analyze & Save Candidate";
      }
    });

    document.getElementById("bulkUploadForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fileInput = document.getElementById("bFiles");
      if (!fileInput.files?.length) {
        showToast("Select at least one resume file.", "error");
        return;
      }
      const fd = new FormData();
      fd.append("job_id", bJob.value);
      fd.append("auto_shortlist", document.getElementById("bAutoShortlist").checked ? "true" : "false");
      Array.from(fileInput.files).forEach((f) => fd.append("resume_files", f));

      const btn = document.getElementById("bulkSubmitBtn");
      const out = document.getElementById("bulkResultsArea");
      btn.disabled = true;
      btn.textContent = "Ranking batch…";
      try {
        const res = await apiFetch("/api/candidates/bulk", { method: "POST", body: fd });
        out.classList.remove("hidden");
        const okRows = (res.succeeded || []).map((c) => `
          <tr>
            <td><a href="/candidates/${encodeURIComponent(c.candidate_id)}"><strong>${escapeHtml(c.full_name)}</strong></a></td>
            <td class="text-sm text-muted">${escapeHtml(c.filename)}</td>
            <td><strong style="color:${scoreColor(c.score_total)};">${Number(c.score_total).toFixed(1)}</strong></td>
            <td><span class="badge ${fitBadgeClass(c.fit_label)}">${escapeHtml(c.fit_label)}</span></td>
            <td><span class="badge ${statusBadgeClass(c.status)}">${escapeHtml(c.status)}</span></td>
          </tr>`).join("");
        const errHtml = (res.failed || []).length
          ? `<div class="alert alert-warning mt-12"><strong>Failed (${res.failed.length}):</strong> ${res.failed.map((f) => `${escapeHtml(f.filename)}: ${escapeHtml(f.error)}`).join(" | ")}</div>`
          : "";
        out.innerHTML = `
          <h3 class="mb-12">Batch Ranking Results (${res.succeeded.length} succeeded)</h3>
          <div class="table-wrap"><table class="data-table">
            <thead><tr><th>Candidate</th><th>File</th><th>Score</th><th>Fit</th><th>Status</th></tr></thead>
            <tbody>${okRows}</tbody>
          </table></div>
          ${errHtml}`;
        showToast(`Ranked ${res.succeeded.length} resume(s) successfully.`, "success");
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        btn.disabled = false;
        btn.textContent = "Upload & Rank All";
      }
    });
  }

  // ==========================================================================
  // PAGE: Candidate Detail (candidate_detail.html)
  // ==========================================================================
  async function initCandidateDetail() {
    const root = document.getElementById("candidateDetailRoot");
    const candidateId = root.dataset.candidateId;

    function highlightResume(text, skills = []) {
      let safe = escapeHtml(text || "");
      const unique = [...new Set(skills)].filter((s) => s.length >= 2).sort((a, b) => b.length - a.length);
      unique.forEach((skill) => {
        const escapedSkill = skill.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        const re = new RegExp(`(?<![A-Za-z0-9])(${escapedSkill})(?![A-Za-z0-9])`, "gi");
        safe = safe.replace(re, "<mark>$1</mark>");
      });
      return safe;
    }

    async function render() {
      try {
        const c = await apiFetch(`/api/candidates/${encodeURIComponent(candidateId)}`);
        const stars = [1, 2, 3, 4, 5].map((n) =>
          `<button class="star-btn ${n <= (c.rating || 0) ? "filled" : ""}" type="button" data-star="${n}" aria-label="Rate ${n}">★</button>`
        ).join("");
        const notesHtml = (c.notes || []).length
          ? c.notes.map((n) => `
              <div class="note-card">
                <div class="note-header"><strong>${escapeHtml(n.author)}</strong><span>${formatDateTime(n.created_at)}</span></div>
                <div>${escapeHtml(n.text)}</div>
              </div>`).join("")
          : `<p class="text-sm text-muted">No reviewer notes yet.</p>`;

        root.innerHTML = `
          <div class="page-header">
            <div class="flex" style="align-items:center;gap:16px;">
              <div class="avatar" style="width:54px;height:54px;font-size:18px;">${escapeHtml(initials(c.full_name))}</div>
              <div>
                <div class="flex gap-8" style="align-items:center;flex-wrap:wrap;">
                  <h1>${escapeHtml(c.full_name)}</h1>
                  <span class="badge ${fitBadgeClass(c.fit_label)}">${escapeHtml(c.fit_label)}</span>
                  <span class="badge ${statusBadgeClass(c.status)}">${escapeHtml(c.status)}</span>
                </div>
                <p>${escapeHtml(c.current_title || "Applicant")} · ${escapeHtml(c.job_title)} · ${escapeHtml(c.location || "Location N/A")}</p>
              </div>
            </div>
            <div class="header-actions">
              <a class="btn btn-secondary btn-sm" href="/candidates">← Back</a>
              <button class="btn btn-secondary btn-sm" id="rescoreBtn" type="button">Re-Score</button>
              <a class="btn btn-secondary btn-sm" href="/compare?ids=${encodeURIComponent(c.candidate_id)}">Compare</a>
              <button class="btn btn-danger btn-sm" id="deleteCandBtn" type="button">Delete</button>
            </div>
          </div>

          <div class="grid-1-2">
            <div>
              <div class="card mb-16">
                <div class="card-body" style="text-align:center;">
                  ${renderScoreRing(c.score_total, 134)}
                  <h3 class="mt-12">${escapeHtml(c.fit_label)}</h3>
                  <p class="text-sm text-muted mt-8">${escapeHtml(c.ai_summary)}</p>
                  <div class="divider"></div>
                  <div style="text-align:left;">
                    ${renderBreakdownBars(c.score_breakdown, c.weights_used)}
                  </div>
                </div>
              </div>

              <div class="card mb-16">
                <div class="card-header"><h3>Pipeline Stage &amp; Rating</h3></div>
                <div class="card-body">
                  <div class="form-group mb-12">
                    <label for="detailStatus">Hiring Stage</label>
                    <select class="form-control" id="detailStatus">
                      ${PIPELINE_STATUSES.map((st) => `<option value="${st}" ${c.status === st ? "selected" : ""}>${st}</option>`).join("")}
                    </select>
                    <span class="form-hint">Changing stage emits an Amazon SNS STATUS_CHANGED alert.</span>
                  </div>
                  <div class="form-group">
                    <label>Recruiter Rating</label>
                    <div class="star-rating" id="ratingStars">${stars}</div>
                  </div>
                </div>
              </div>

              <div class="card">
                <div class="card-header"><h3>Contact &amp; Metadata</h3></div>
                <div class="card-body text-sm">
                  <div class="flex-between mb-12"><span class="text-muted">Email</span><strong>${escapeHtml(c.email || "—")}</strong></div>
                  <div class="flex-between mb-12"><span class="text-muted">Phone</span><strong>${escapeHtml(c.phone || "—")}</strong></div>
                  <div class="flex-between mb-12"><span class="text-muted">Experience</span><strong>${Number(c.experience_years || 0).toFixed(1)} yrs</strong></div>
                  <div class="flex-between mb-12"><span class="text-muted">Education</span><strong>${escapeHtml(c.education_level || "—")}</strong></div>
                  <div class="flex-between mb-12"><span class="text-muted">Source</span><strong>${escapeHtml(c.source || "—")}</strong></div>
                  <div class="flex-between mb-12"><span class="text-muted">File</span><strong class="font-mono" style="font-size:11.5px;">${escapeHtml(c.resume_filename || "—")}</strong></div>
                  <div class="flex-between"><span class="text-muted">Submitted</span><strong>${formatDate(c.created_at)}</strong></div>
                </div>
              </div>
            </div>

            <div>
              <div class="card mb-16">
                <div class="card-header"><h3>Skills Analysis</h3></div>
                <div class="card-body">
                  <div class="grid-2" style="margin-bottom:14px;gap:14px;">
                    <div>
                      <div class="text-sm" style="font-weight:700;color:#059669;margin-bottom:6px;">Matched Required (${(c.matched_required_skills || []).length})</div>
                      ${renderSkillTags(c.matched_required_skills, "matched")}
                    </div>
                    <div>
                      <div class="text-sm" style="font-weight:700;color:#dc2626;margin-bottom:6px;">Missing Required (${(c.missing_required_skills || []).length})</div>
                      ${renderSkillTags(c.missing_required_skills, "missing")}
                    </div>
                  </div>
                  <div class="mb-12">
                    <div class="text-sm" style="font-weight:700;color:#0284c7;margin-bottom:6px;">Preferred / Bonus Skills Matched (${(c.matched_preferred_skills || []).length})</div>
                    ${renderSkillTags(c.matched_preferred_skills, "preferred")}
                  </div>
                  <div>
                    <div class="text-sm" style="font-weight:700;color:#475569;margin-bottom:6px;">All Extracted Resume Skills (${(c.parsed_skills || []).length})</div>
                    ${renderSkillTags(c.parsed_skills)}
                  </div>
                </div>
              </div>

              <div class="card mb-16">
                <div class="card-header">
                  <div>
                    <h3>Resume Content</h3>
                    <div class="subtitle">Matched required skills are highlighted</div>
                  </div>
                </div>
                <div class="card-body">
                  <div class="resume-viewer">${highlightResume(c.resume_text, c.matched_required_skills || [])}</div>
                </div>
              </div>

              <div class="card">
                <div class="card-header"><h3>Reviewer Notes</h3></div>
                <div class="card-body">
                  <form id="noteForm" class="mb-16">
                    <div class="form-grid mb-12">
                      <div class="form-group">
                        <label for="noteAuthor">Author</label>
                        <input class="form-control" id="noteAuthor" value="Hiring Manager">
                      </div>
                      <div class="form-group full">
                        <label for="noteText">Add Evaluation Note</label>
                        <textarea class="form-control" id="noteText" rows="2" placeholder="Record interview feedback, strengths, or follow-up questions…" required></textarea>
                      </div>
                    </div>
                    <button class="btn btn-primary btn-sm" type="submit">Add Note</button>
                  </form>
                  <div id="notesContainer">${notesHtml}</div>
                </div>
              </div>
            </div>
          </div>`;

        document.getElementById("detailStatus").addEventListener("change", async (e) => {
          try {
            await apiFetch(`/api/candidates/${encodeURIComponent(candidateId)}/status`, {
              method: "PATCH",
              body: { status: e.target.value },
            });
            showToast(`Status updated to ${e.target.value}.`, "success");
            render();
          } catch (err) { showToast(err.message, "error"); }
        });

        root.querySelectorAll("[data-star]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            try {
              await apiFetch(`/api/candidates/${encodeURIComponent(candidateId)}`, {
                method: "PUT",
                body: { rating: Number(btn.dataset.star) },
              });
              showToast(`Rating updated to ${btn.dataset.star}/5.`, "success");
              render();
            } catch (err) { showToast(err.message, "error"); }
          });
        });

        document.getElementById("noteForm").addEventListener("submit", async (e) => {
          e.preventDefault();
          try {
            await apiFetch(`/api/candidates/${encodeURIComponent(candidateId)}/notes`, {
              method: "POST",
              body: {
                author: document.getElementById("noteAuthor").value.trim(),
                text: document.getElementById("noteText").value.trim(),
              },
            });
            showToast("Note added.", "success");
            render();
          } catch (err) { showToast(err.message, "error"); }
        });

        document.getElementById("rescoreBtn").addEventListener("click", async () => {
          try {
            await apiFetch(`/api/candidates/${encodeURIComponent(candidateId)}/rescore`, { method: "POST" });
            showToast("Candidate re-scored against current job criteria.", "success");
            render();
          } catch (err) { showToast(err.message, "error"); }
        });

        document.getElementById("deleteCandBtn").addEventListener("click", async () => {
          if (!confirm(`Delete ${c.full_name}?`)) return;
          try {
            await apiFetch(`/api/candidates/${encodeURIComponent(candidateId)}`, { method: "DELETE" });
            showToast("Candidate deleted.", "success");
            window.location.href = "/candidates";
          } catch (err) { showToast(err.message, "error"); }
        });
      } catch (err) {
        root.innerHTML = `<div class="alert alert-danger">${escapeHtml(err.message)}</div>`;
      }
    }

    render();
  }

  // ==========================================================================
  // PAGE: Compare Candidates (compare.html)
  // ==========================================================================
  function initComparePage() {
    const picker = document.getElementById("comparePicker");
    const chips = document.getElementById("compareSelectedChips");
    const matrixCard = document.getElementById("compareMatrixCard");
    let allCandidates = [];
    const params = new URLSearchParams(window.location.search);
    let selectedIds = (params.get("ids") || "").split(",").map((s) => s.trim()).filter(Boolean).slice(0, 4);

    async function renderMatrix() {
      chips.innerHTML = selectedIds.map((id) => {
        const c = allCandidates.find((x) => x.candidate_id === id);
        return `<span class="skill-tag matched">${escapeHtml(c ? c.full_name : id)} <button type="button" data-remove="${escapeHtml(id)}" style="background:none;border:none;cursor:pointer;color:inherit;font-weight:800;">×</button></span>`;
      }).join("");
      chips.querySelectorAll("[data-remove]").forEach((btn) => {
        btn.addEventListener("click", () => {
          selectedIds = selectedIds.filter((x) => x !== btn.dataset.remove);
          renderMatrix();
        });
      });

      if (selectedIds.length < 2) {
        matrixCard.innerHTML = `<div class="card-body empty-state"><h4>Select at least 2 candidates</h4><p>Use the dropdown above to compare candidates side-by-side.</p></div>`;
        return;
      }
      const data = await apiFetch(`/api/compare?ids=${encodeURIComponent(selectedIds.join(","))}`);
      const cands = data.candidates || [];
      const headers = cands.map((c) => `
        <th>
          <a href="/candidates/${encodeURIComponent(c.candidate_id)}">${escapeHtml(c.full_name)}</a>
          <div style="font-weight:400;text-transform:none;font-size:11.5px;">${escapeHtml(c.job_title)}</div>
        </th>`).join("");

      const rows = [
        ["Total AI Score", (c) => `<strong style="font-size:18px;color:${scoreColor(c.score_total)};">${Number(c.score_total).toFixed(1)}</strong> / 100`],
        ["Fit Label", (c) => `<span class="badge ${fitBadgeClass(c.fit_label)}">${escapeHtml(c.fit_label)}</span>`],
        ["Pipeline Stage", (c) => `<span class="badge ${statusBadgeClass(c.status)}">${escapeHtml(c.status)}</span>`],
        ["Skills Score", (c) => `${Number(c.score_breakdown?.skills ?? 0).toFixed(1)} / 100`],
        ["Experience Score", (c) => `${Number(c.score_breakdown?.experience ?? 0).toFixed(1)} / 100`],
        ["Education Score", (c) => `${Number(c.score_breakdown?.education ?? 0).toFixed(1)} / 100`],
        ["Semantic Score", (c) => `${Number(c.score_breakdown?.semantic ?? 0).toFixed(1)} / 100`],
        ["Years Experience", (c) => `${Number(c.experience_years || 0).toFixed(1)} yrs`],
        ["Education", (c) => escapeHtml(c.education_level || "—")],
        ["Rating", (c) => `${"★".repeat(c.rating || 0)}${"☆".repeat(Math.max(0, 5 - (c.rating || 0)))}`],
        ["Missing Required", (c) => (c.missing_required_skills || []).length ? renderSkillTags(c.missing_required_skills, "missing") : `<span class="badge badge-success">None!</span>`],
      ];

      const skillRows = (data.skill_matrix || []).slice(0, 18).map((skill) => `
        <tr>
          <td class="sticky-col" style="font-weight:500;">${escapeHtml(skill)}</td>
          ${cands.map((c) => {
            const has = (c.parsed_skills || []).some((s) => s.toLowerCase() === skill.toLowerCase()) ||
                        (c.matched_required_skills || []).some((s) => s.toLowerCase() === skill.toLowerCase());
            return `<td>${has ? `<span class="badge badge-success">✓ Matched</span>` : `<span class="text-muted text-sm">—</span>`}</td>`;
          }).join("")}
        </tr>`).join("");

      matrixCard.innerHTML = `
        <div class="table-wrap">
          <table class="data-table compare-table">
            <thead><tr><th class="sticky-col">Metric</th>${headers}</tr></thead>
            <tbody>
              ${rows.map(([label, fn]) => `<tr><td class="sticky-col">${label}</td>${cands.map((c) => `<td>${fn(c)}</td>`).join("")}</tr>`).join("")}
              <tr><td class="sticky-col" colspan="${cands.length + 1}" style="background:#eef2ff;color:#4f46e5;">Skill Coverage Matrix</td></tr>
              ${skillRows}
            </tbody>
          </table>
        </div>`;
    }

    document.getElementById("addCompareBtn").addEventListener("click", () => {
      const id = picker.value;
      if (!id) return;
      if (selectedIds.includes(id)) { showToast("Candidate already added.", "info"); return; }
      if (selectedIds.length >= 4) { showToast("Maximum 4 candidates can be compared.", "warning"); return; }
      selectedIds.push(id);
      renderMatrix();
    });

    document.getElementById("clearCompareBtn").addEventListener("click", () => {
      selectedIds = [];
      renderMatrix();
    });

    apiFetch("/api/candidates?sort=score_desc").then((res) => {
      allCandidates = res.candidates || [];
      picker.innerHTML = `<option value="">Select a candidate…</option>` +
        allCandidates.map((c) => `<option value="${escapeHtml(c.candidate_id)}">${escapeHtml(c.full_name)} — ${Number(c.score_total).toFixed(1)} (${escapeHtml(c.job_title)})</option>`).join("");
      if (!selectedIds.length && allCandidates.length >= 2) {
        selectedIds = [allCandidates[0].candidate_id, allCandidates[1].candidate_id];
      }
      renderMatrix();
    }).catch((err) => showToast(err.message, "error"));
  }

  // ==========================================================================
  // PAGE: Notifications & AWS Status (notifications.html)
  // ==========================================================================
  function initNotificationsPage() {
    const listEl = document.getElementById("notificationsList");
    const summaryEl = document.getElementById("notifSummary");
    const filterEl = document.getElementById("notifFilter");
    const awsCard = document.getElementById("awsInfoCard");

    async function loadNotifications() {
      try {
        const et = filterEl.value;
        const res = await apiFetch(`/api/notifications${et !== "all" ? `?event_type=${encodeURIComponent(et)}` : ""}`);
        summaryEl.textContent = `${res.count} event(s) · Mode: ${res.mode === "aws" ? "Amazon SNS" : "Local Simulator"}`;
        if (!res.notifications.length) {
          listEl.innerHTML = `<div class="empty-state">No notifications match this filter.</div>`;
          return;
        }
        listEl.innerHTML = res.notifications.map((n) => {
          const info = eventBadgeInfo(n.event_type);
          const statusCls = n.status === "Sent" ? "badge-success" : (n.status === "Failed" ? "badge-danger" : "badge-info");
          return `
            <div class="notif-item">
              <div class="notif-icon" style="background:${info.bg};color:${info.fg};">${info.icon}</div>
              <div class="notif-body">
                <div class="flex-between" style="gap:8px;align-items:flex-start;">
                  <div class="notif-title">${escapeHtml(n.subject)}</div>
                  <button class="btn btn-ghost btn-sm" type="button" data-del-notif="${escapeHtml(n.notification_id)}" title="Dismiss">✕</button>
                </div>
                <div class="notif-msg">${escapeHtml(n.message)}</div>
                <div class="notif-meta">
                  <span class="badge ${info.cls}">${escapeHtml(info.label)}</span>
                  <span class="badge ${statusCls}">${escapeHtml(n.status)}</span>
                  <span>${escapeHtml(n.channel)}</span>
                  <span class="font-mono" style="font-size:11px;">ID: ${escapeHtml(n.sns_message_id || "—")}</span>
                  <span>${formatDateTime(n.created_at)}</span>
                </div>
              </div>
            </div>`;
        }).join("");

        listEl.querySelectorAll("[data-del-notif]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            try {
              await apiFetch(`/api/notifications/${encodeURIComponent(btn.dataset.delNotif)}`, { method: "DELETE" });
              loadNotifications();
            } catch (err) { showToast(err.message, "error"); }
          });
        });
      } catch (err) {
        listEl.innerHTML = `<div class="alert alert-danger">${escapeHtml(err.message)}</div>`;
      }
    }

    async function loadAwsInfo() {
      try {
        const info = await apiFetch("/api/system/aws-info");
        awsCard.innerHTML = `
          <div class="text-sm">
            <div class="flex-between mb-12"><span class="text-muted">Active Mode</span><span class="badge ${info.mode === "aws" ? "badge-success" : "badge-info"}">${escapeHtml(info.mode.toUpperCase())}</span></div>
            <div class="mb-12"><span class="text-muted">Detail:</span><div>${escapeHtml(info.mode_reason)}</div></div>
            <div class="divider"></div>
            <div class="flex-between mb-12"><span class="text-muted">AWS Region</span><strong>${escapeHtml(info.aws_region)}</strong></div>
            <div class="flex-between mb-12"><span class="text-muted">Jobs Table</span><strong class="font-mono" style="font-size:11.5px;">${escapeHtml(info.tables.jobs)}</strong></div>
            <div class="flex-between mb-12"><span class="text-muted">Candidates Table</span><strong class="font-mono" style="font-size:11.5px;">${escapeHtml(info.tables.candidates)}</strong></div>
            <div class="flex-between mb-12"><span class="text-muted">Notifications Table</span><strong class="font-mono" style="font-size:11.5px;">${escapeHtml(info.tables.notifications)}</strong></div>
            <div class="flex-between mb-12"><span class="text-muted">SNS Topic ARN</span><strong>${info.sns_topic_configured ? escapeHtml(info.sns_topic_arn_masked) : "Not set (simulated)"}</strong></div>
            <div class="divider"></div>
            <div class="flex-between mb-12"><span class="text-muted">Hardcoded Keys</span><span class="badge badge-success">None (Zero)</span></div>
            <div class="flex-between mb-12"><span class="text-muted">PDF Parser (pypdf)</span><span class="badge ${info.pdf_parser_available ? "badge-success" : "badge-warning"}">${info.pdf_parser_available ? "Ready" : "Unavailable"}</span></div>
            <div class="flex-between"><span class="text-muted">DOCX Parser</span><span class="badge ${info.docx_parser_available ? "badge-success" : "badge-warning"}">${info.docx_parser_available ? "Ready" : "Unavailable"}</span></div>
            <div class="text-sm text-muted mt-12">Auth: ${escapeHtml(info.auth_method)}</div>
          </div>`;
      } catch (err) {
        awsCard.innerHTML = `<div class="alert alert-danger">${escapeHtml(err.message)}</div>`;
      }
    }

    filterEl.addEventListener("change", loadNotifications);
    document.getElementById("testNotifForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await apiFetch("/api/notifications/test", {
          method: "POST",
          body: {
            subject: document.getElementById("tnSubject").value.trim(),
            recipient: document.getElementById("tnRecipient").value.trim(),
            message: document.getElementById("tnMessage").value.trim(),
          },
        });
        showToast(`Notification ${res.status} via ${res.channel}.`, "success");
        loadNotifications();
      } catch (err) { showToast(err.message, "error"); }
    });

    loadNotifications();
    loadAwsInfo();
  }

  // ==========================================================================
  // PAGE: Public Candidate Application Portal (apply.html)
  // ==========================================================================
  function initApplyPage() {
    const aJob = document.getElementById("aJob");
    const roleDetails = document.getElementById("applyRoleDetails");
    const successBanner = document.getElementById("applySuccessBanner");
    let openJobs = [];

    function renderSelectedRole() {
      const job = openJobs.find((j) => j.job_id === aJob.value);
      if (!job) {
        roleDetails.innerHTML = `<div class="empty-state">Select a job role to view requirements.</div>`;
        return;
      }
      roleDetails.innerHTML = `
        <h3 style="font-size:17px;">${escapeHtml(job.title)}</h3>
        <div class="text-sm text-muted mb-12">${escapeHtml(job.department)} · ${escapeHtml(job.location)} · ${escapeHtml(job.employment_type)}</div>
        <p class="text-sm mb-16" style="color:#334155;">${escapeHtml(job.description)}</p>
        <div class="text-sm" style="font-weight:700;margin-bottom:6px;">Required Skills</div>
        ${renderSkillTags(job.required_skills, "matched")}
        <div class="text-sm mt-12" style="font-weight:700;margin-bottom:6px;">Preferred Skills</div>
        ${renderSkillTags(job.preferred_skills, "preferred")}
        <div class="divider"></div>
        <div class="text-sm text-muted">Minimum Experience: <strong>${job.min_experience} yrs</strong> · Education: <strong>${escapeHtml(job.education_level)}</strong></div>`;
    }

    setupDropzone("applyDropzone", "aFile", (files) => {
      document.getElementById("aFileName").textContent = `Uploaded: ${files[0].name}`;
    });

    apiFetch("/api/jobs").then((res) => {
      openJobs = (res.jobs || []).filter((j) => j.status === "Open");
      aJob.innerHTML = openJobs.map((j) => `<option value="${escapeHtml(j.job_id)}">${escapeHtml(j.title)} — ${escapeHtml(j.location)}</option>`).join("")
        || `<option value="">No open positions right now</option>`;
      renderSelectedRole();
    }).catch((err) => showToast(err.message, "error"));

    aJob.addEventListener("change", renderSelectedRole);

    document.getElementById("applyPortalForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData();
      fd.append("job_id", aJob.value);
      fd.append("full_name", document.getElementById("aName").value.trim());
      fd.append("email", document.getElementById("aEmail").value.trim());
      fd.append("phone", document.getElementById("aPhone").value.trim());
      fd.append("location", document.getElementById("aLocation").value.trim());
      fd.append("current_title", document.getElementById("aTitle").value.trim());
      fd.append("resume_text", document.getElementById("aResumeText").value.trim());
      fd.append("source", "Candidate Portal");
      const fileInput = document.getElementById("aFile");
      if (fileInput.files?.[0]) fd.append("resume_file", fileInput.files[0]);

      const btn = document.getElementById("applySubmitBtn");
      btn.disabled = true;
      btn.textContent = "Submitting…";
      successBanner.classList.add("hidden");
      try {
        const cand = await apiFetch("/api/candidates", { method: "POST", body: fd });
        successBanner.innerHTML = `
          <strong>Application received!</strong> Thank you, ${escapeHtml(cand.full_name)}.
          Reference ID: <span class="font-mono">${escapeHtml(cand.candidate_id)}</span>.
          Initial AI Screening Status: <strong>${escapeHtml(cand.fit_label)}</strong> (${Number(cand.score_total).toFixed(1)}/100).
          A confirmation alert has been sent to the recruiting team.`;
        successBanner.classList.remove("hidden");
        showToast("Application submitted successfully!", "success");
        e.target.reset();
        document.getElementById("aFileName").textContent = "Upload your resume (optional if pasting below)";
        renderSelectedRole();
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        btn.disabled = false;
        btn.textContent = "Submit Application";
      }
    });
  }

  // ---------- Bootstrap ----------
  document.addEventListener("DOMContentLoaded", () => {
    initNavigation();
    const page = document.body.dataset.page;
    const handlers = {
      dashboard: initDashboard,
      jobs: initJobsPage,
      candidates: initCandidatesPage,
      upload: initUploadPage,
      candidate_detail: initCandidateDetail,
      compare: initComparePage,
      notifications: initNotificationsPage,
      apply: initApplyPage,
    };
    if (handlers[page]) handlers[page]();
  });
})();
