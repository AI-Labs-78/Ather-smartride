/**
 * Phase 2 AI Scooter Assistant frontend controller.
 * Features:
 * - Multi-turn session memory persisted via SQLite REST API
 * - Safe Markdown rendering (HTML-escaped first to prevent XSS)
 * - Animated typing indicator & loading states
 * - Graceful Gemini error handling (429 rate limit, auth, timeout) with Retry / Fallback
 * - Suggested prompts & clear conversation
 */
document.addEventListener("DOMContentLoaded", () => {
  const messagesEl = document.getElementById("chatMessages");
  const form = document.getElementById("chatForm");
  const input = document.getElementById("chatInput");
  const sendBtn = document.getElementById("chatSendBtn");
  const clearBtn = document.getElementById("clearChatBtn");
  const typingRow = document.getElementById("typingIndicator");
  const typingLabel = document.getElementById("typingLabel");
  const errorBanner = document.getElementById("chatErrorBanner");
  const errorMessageEl = document.getElementById("chatErrorMessage");
  const retryBtn = document.getElementById("retryChatBtn");
  const fallbackBtn = document.getElementById("fallbackChatBtn");
  if (!messagesEl || !form || !input) return;

  const status = window.SMARTRIDE_ASSISTANT_STATUS || {};
  const sessionId = "default";
  let lastFailedPrompt = "";
  let inFlight = false;

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
  }

  function formatInline(text) {
    return text
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^*])\*(?!\s)(.+?)(?<!\s)\*(?!\*)/g, "$1<em>$2</em>");
  }

  function renderMarkdown(raw) {
    // 1. Escape raw HTML strictly first
    const escaped = escapeHtml(String(raw || ""));
    // 2. Pull out fenced code blocks so inner lines aren't transformed
    const codeBlocks = [];
    const withPlaceholders = escaped.replace(/```([\w-]*)\n([\s\S]*?)```/g, (_, lang, code) => {
      const idx = codeBlocks.length;
      const cls = lang ? ` class="lang-${lang}"` : "";
      codeBlocks.push(`<pre class="md-pre"><code${cls}>${code.trimEnd()}</code></pre>`);
      return `\n@@CODEBLOCK_${idx}@@\n`;
    });

    const lines = withPlaceholders.split("\n");
    const out = [];
    let i = 0;

    while (i < lines.length) {
      const line = lines[i].trimEnd();
      const trimmed = line.trim();

      if (!trimmed) {
        i += 1;
        continue;
      }

      // Code block placeholder
      const cbMatch = trimmed.match(/^@@CODEBLOCK_(\d+)@@$/);
      if (cbMatch) {
        out.push(codeBlocks[Number(cbMatch[1])]);
        i += 1;
        continue;
      }

      // Horizontal rule
      if (/^---+$/.test(trimmed)) {
        out.push('<hr class="md-hr">');
        i += 1;
        continue;
      }

      // Headings (### / ## / #)
      const hMatch = trimmed.match(/^(#{1,3})\s+(.+)$/);
      if (hMatch) {
        const level = Math.min(4, hMatch[1].length + 1); // keep inside card hierarchy (h2-h4)
        out.push(`<h${level} class="md-h">${formatInline(hMatch[2])}</h${level}>`);
        i += 1;
        continue;
      }

      // Blockquote
      if (trimmed.startsWith("&gt; ")) {
        const quoteLines = [];
        while (i < lines.length && lines[i].trim().startsWith("&gt; ")) {
          quoteLines.push(formatInline(lines[i].trim().slice(5)));
          i += 1;
        }
        out.push(`<blockquote class="md-quote">${quoteLines.join("<br>")}</blockquote>`);
        continue;
      }

      // Markdown table
      if (
        trimmed.startsWith("|") &&
        i + 1 < lines.length &&
        /^\|[\s:|-]+\|/.test(lines[i + 1].trim())
      ) {
        const parseRow = (rowLine) =>
          rowLine
            .trim()
            .replace(/^\|/, "")
            .replace(/\|$/, "")
            .split("|")
            .map((cell) => formatInline(cell.trim()));

        const headers = parseRow(trimmed);
        i += 2; // skip header + separator
        const bodyRows = [];
        while (i < lines.length && lines[i].trim().startsWith("|")) {
          bodyRows.push(parseRow(lines[i]));
          i += 1;
        }
        const thead = `<thead><tr>${headers.map((h) => `<th>${h}</th>`).join("")}</tr></thead>`;
        const tbody = `<tbody>${bodyRows
          .map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`)
          .join("")}</tbody>`;
        out.push(`<div class="md-table-wrap"><table class="md-table">${thead}${tbody}</table></div>`);
        continue;
      }

      // Unordered list
      if (/^[-*]\s+/.test(trimmed)) {
        const items = [];
        while (i < lines.length && /^[-*]\s+/.test(lines[i].trim())) {
          items.push(`<li>${formatInline(lines[i].trim().replace(/^[-*]\s+/, ""))}</li>`);
          i += 1;
        }
        out.push(`<ul class="md-list">${items.join("")}</ul>`);
        continue;
      }

      // Ordered list
      if (/^\d+\.\s+/.test(trimmed)) {
        const items = [];
        while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
          items.push(`<li>${formatInline(lines[i].trim().replace(/^\d+\.\s+/, ""))}</li>`);
          i += 1;
        }
        out.push(`<ol class="md-list">${items.join("")}</ol>`);
        continue;
      }

      // Paragraph
      out.push(`<p class="md-p">${formatInline(trimmed)}</p>`);
      i += 1;
    }

    return out.join("");
  }

  function scrollToBottom() {
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function renderInitialMarkdown() {
    messagesEl.querySelectorAll(".chat-content[data-raw-markdown]").forEach((node) => {
      node.innerHTML = renderMarkdown(node.getAttribute("data-raw-markdown") || "");
    });
    scrollToBottom();
  }

  function appendBubble(role, content, sourceTag, timestamp = "") {
    const row = document.createElement("div");
    row.className = `chat-bubble-row ${role} msg-enter`;

    const avatar = document.createElement("div");
    avatar.className = `chat-msg-avatar ${role}`;
    avatar.setAttribute("aria-hidden", "true");
    avatar.textContent = role === "user" ? "U" : "AI";

    const bubble = document.createElement("div");
    bubble.className = "chat-bubble";

    const body = document.createElement("div");
    body.className = "chat-content";
    body.innerHTML = renderMarkdown(content);

    const meta = document.createElement("div");
    meta.className = "chat-meta";
    meta.innerHTML = `<span>${escapeHtml(sourceTag)}</span>${
      timestamp ? `<span>· ${escapeHtml(timestamp)}</span>` : ""
    }`;

    bubble.append(body, meta);
    row.append(avatar, bubble);
    messagesEl.appendChild(row);
    scrollToBottom();
  }

  function setBusy(busy, label = "Analyzing scooter context…") {
    inFlight = busy;
    sendBtn.disabled = busy;
    input.disabled = busy;
    if (typingRow) typingRow.hidden = !busy;
    if (typingLabel) typingLabel.textContent = label;
    document.querySelectorAll(".prompt-chip").forEach((c) => {
      c.disabled = busy;
    });
    if (busy) scrollToBottom();
  }

  function hideError() {
    if (errorBanner) errorBanner.hidden = true;
    if (errorMessageEl) errorMessageEl.textContent = "";
  }

  function showError(message, prompt, showFallback = true) {
    lastFailedPrompt = prompt;
    if (errorMessageEl) errorMessageEl.textContent = message;
    if (fallbackBtn) fallbackBtn.hidden = !showFallback;
    if (errorBanner) errorBanner.hidden = false;
  }

  async function sendMessage(rawText, { useFallback = false, skipUserBubble = false } = {}) {
    if (inFlight) return;
    const prompt = String(rawText || "").trim();
    if (!prompt) {
      window.SmartRide.showToast("Please type a question first.", "error");
      input.focus();
      return;
    }

    hideError();
    if (!skipUserBubble) {
      appendBubble("user", prompt, "User");
      input.value = "";
    }

    const label = useFallback
      ? "Running Local Demo Analyzer…"
      : status.gemini_configured
        ? "Asking Gemini API with scooter context…"
        : "Running Local Demo Analyzer…";
    setBusy(true, label);

    try {
      const response = await fetch("/api/assistant/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: prompt,
          session_id: sessionId,
          use_fallback: useFallback,
        }),
      });
      const data = await response.json().catch(() => ({}));

      if (!response.ok) {
        const msg =
          data.error ||
          (response.status === 429
            ? "Rate limit reached. Please wait a moment and retry."
            : `Assistant request failed (${response.status}).`);
        showError(msg, prompt, Boolean(data.fallback_available));
        window.SmartRide.showToast(msg, "error");
        return;
      }

      const reply = data.reply;
      const modeBadge = document.getElementById("assistantModeBadge");
      const engineSub = document.getElementById("assistantEngineSubtitle");
      if (data.mode === "gemini") {
        if (modeBadge) {
          modeBadge.className = "badge badge-teal";
          modeBadge.innerHTML = `<span class="badge-dot"></span>Using Gemini (${escapeHtml(data.model || status.model || "")})`;
        }
        if (engineSub) {
          engineSub.textContent = `Gemini API (${data.model || status.model || ""}) · Grounded in local DEMO DATA`;
        }
      } else if (data.mode === "local_fallback") {
        if (modeBadge) {
          modeBadge.className = "badge badge-demo";
          modeBadge.innerHTML = '<span class="badge-dot"></span>Using Local Demo Analyzer';
        }
        if (engineSub) {
          engineSub.textContent = "Local Demo Analyzer · Grounded in local DEMO DATA";
        }
      }
      appendBubble("assistant", reply.content, reply.source_tag, reply.created_at || "");
    } catch (err) {
      const msg = "Network error while contacting the SmartRide backend. Please check that Flask is running.";
      showError(msg, prompt, true);
      window.SmartRide.showToast(msg, "error");
    } finally {
      setBusy(false);
      input.focus();
    }
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    sendMessage(input.value);
  });

  document.querySelectorAll(".prompt-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      const prompt = chip.getAttribute("data-prompt") || "";
      sendMessage(prompt);
    });
  });

  retryBtn?.addEventListener("click", () => {
    if (lastFailedPrompt) {
      sendMessage(lastFailedPrompt, { skipUserBubble: true });
    }
  });

  fallbackBtn?.addEventListener("click", () => {
    if (lastFailedPrompt) {
      sendMessage(lastFailedPrompt, { useFallback: true, skipUserBubble: true });
    }
  });

  clearBtn?.addEventListener("click", async () => {
    if (inFlight) return;
    const ok = window.confirm("Clear the current assistant conversation history?");
    if (!ok) return;
    hideError();
    try {
      const data = await window.SmartRide.apiRequest("/api/assistant/clear", {
        method: "POST",
        body: JSON.stringify({ session_id: sessionId }),
      });
      messagesEl.innerHTML = "";
      (data.messages || []).forEach((m) =>
        appendBubble(m.role, m.content, m.source_tag, m.created_at || "")
      );
      window.SmartRide.showToast("Conversation cleared.");
    } catch (err) {
      window.SmartRide.showToast(err.message, "error");
    }
  });

  renderInitialMarkdown();
});
