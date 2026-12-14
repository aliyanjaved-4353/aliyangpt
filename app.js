(() => {
  "use strict";

  const appShell = document.getElementById("appShell");
  const sidebarToggleBtn = document.getElementById("sidebarToggleBtn");
  const sidebarCloseBtn = document.getElementById("sidebarCloseBtn");
  const sidebarBackdrop = document.getElementById("sidebarBackdrop");
  const newChatBtn = document.getElementById("newChatBtn");
  const headerNewChatBtn = document.getElementById("headerNewChatBtn");
  const clearChatBtn = document.getElementById("clearChatBtn");
  const conversationList = document.getElementById("conversationList");
  const chatTitle = document.getElementById("chatTitle");
  const chatStage = document.getElementById("chatStage");
  const messagesViewport = document.getElementById("messagesViewport");
  const messagesContainer = document.getElementById("messagesContainer");
  const chatForm = document.getElementById("chatForm");
  const messageInput = document.getElementById("messageInput");
  const sendBtn = document.getElementById("sendBtn");
  const validationBanner = document.getElementById("validationBanner");
  const apiStatusDot = document.getElementById("apiStatusDot");
  const apiStatusText = document.getElementById("apiStatusText");
  const toastEl = document.getElementById("toast");

  const state = {
    activeConversationId: null,
    conversations: [],
    messages: [],
    isGenerating: false,
    toastTimer: null,
  };

  // ============================================================================
  // Utilities: Escaping, Formatting, Clipboard, Toast
  // ============================================================================

  function escapeHtml(text) {
    return String(text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatTimestamp(isoString) {
    const date = isoString ? new Date(isoString) : new Date();
    if (Number.isNaN(date.getTime())) return "";
    return date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  }

  function formatRelativeDate(isoString) {
    const date = isoString ? new Date(isoString) : new Date();
    if (Number.isNaN(date.getTime())) return "";
    const diffMs = Date.now() - date.getTime();
    const diffMins = Math.floor(diffMs / 60000);
    if (diffMins < 1) return "Just now";
    if (diffMins < 60) return `${diffMins}m ago`;
    const diffHours = Math.floor(diffMins / 60);
    if (diffHours < 24) return `${diffHours}h ago`;
    return date.toLocaleDateString([], { month: "short", day: "numeric" });
  }

  function showToast(message) {
    if (state.toastTimer) clearTimeout(state.toastTimer);
    toastEl.textContent = message;
    toastEl.hidden = false;
    state.toastTimer = setTimeout(() => {
      toastEl.hidden = true;
    }, 2200);
  }

  async function copyToClipboard(text) {
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (_) {
        // Fallback below
      }
    }
    const helper = document.createElement("textarea");
    helper.value = text;
    helper.setAttribute("readonly", "");
    helper.style.position = "fixed";
    helper.style.opacity = "0";
    document.body.appendChild(helper);
    helper.select();
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (_) {
      ok = false;
    }
    document.body.removeChild(helper);
    return ok;
  }

  function autoResizeTextarea() {
    messageInput.style.height = "auto";
    const nextHeight = Math.min(messageInput.scrollHeight, 180);
    messageInput.style.height = `${Math.max(nextHeight, 26)}px`;
  }

  function scrollToBottom(force = false) {
    const distanceFromBottom =
      messagesViewport.scrollHeight -
      messagesViewport.scrollTop -
      messagesViewport.clientHeight;
    if (force || distanceFromBottom < 140) {
      messagesViewport.scrollTop = messagesViewport.scrollHeight;
    }
  }

  // ============================================================================
  // Safe Markdown Renderer (handles code fences, lists, headings, inline styles)
  // ============================================================================

  function renderInlineMarkdown(escapedText) {
    // Inline code placeholders so formatting doesn't run inside `code`
    const inlineCodes = [];
    let out = escapedText.replace(/`([^`\n]+)`/g, (_, code) => {
      const idx = inlineCodes.length;
      inlineCodes.push(`<code>${code}</code>`);
      return `@@INLINECODE_${idx}@@`;
    });

    // Safe links [label](https://...)
    out = out.replace(
      /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
      '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>'
    );

    // Bold and Italic
    out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    out = out.replace(/__([^_]+)__/g, "<strong>$1</strong>");
    out = out.replace(/\*([^*\n]+)\*/g, "<em>$1</em>");

    out = out.replace(/@@INLINECODE_(\d+)@@/g, (_, idx) => inlineCodes[Number(idx)]);
    return out;
  }

  function renderMarkdownBlock(rawBlock) {
    const lines = escapeHtml(rawBlock).split(/\r?\n/);
    const html = [];
    let inUl = false;
    let inOl = false;
    let paragraph = [];

    function flushParagraph() {
      if (paragraph.length > 0) {
        html.push(`<p>${renderInlineMarkdown(paragraph.join("<br />"))}</p>`);
        paragraph = [];
      }
    }

    function closeLists() {
      if (inUl) {
        html.push("</ul>");
        inUl = false;
      }
      if (inOl) {
        html.push("</ol>");
        inOl = false;
      }
    }

    for (const line of lines) {
      const trimmed = line.trim();

      if (!trimmed) {
        flushParagraph();
        closeLists();
        continue;
      }

      const headingMatch = trimmed.match(/^(#{1,3})\s+(.+)$/);
      if (headingMatch) {
        flushParagraph();
        closeLists();
        const level = headingMatch[1].length;
        html.push(`<h${level}>${renderInlineMarkdown(headingMatch[2])}</h${level}>`);
        continue;
      }

      const quoteMatch = trimmed.match(/^&gt;\s?(.*)$/);
      if (quoteMatch) {
        flushParagraph();
        closeLists();
        html.push(`<blockquote>${renderInlineMarkdown(quoteMatch[1])}</blockquote>`);
        continue;
      }

      const ulMatch = trimmed.match(/^[-*]\s+(.+)$/);
      if (ulMatch) {
        flushParagraph();
        if (inOl) {
          html.push("</ol>");
          inOl = false;
        }
        if (!inUl) {
          html.push("<ul>");
          inUl = true;
        }
        html.push(`<li>${renderInlineMarkdown(ulMatch[1])}</li>`);
        continue;
      }

      const olMatch = trimmed.match(/^\d+\.\s+(.+)$/);
      if (olMatch) {
        flushParagraph();
        if (inUl) {
          html.push("</ul>");
          inUl = false;
        }
        if (!inOl) {
          html.push("<ol>");
          inOl = true;
        }
        html.push(`<li>${renderInlineMarkdown(olMatch[1])}</li>`);
        continue;
      }

      closeLists();
      paragraph.push(line);
    }

    flushParagraph();
    closeLists();
    return html.join("");
  }

  function renderMarkdown(markdownText) {
    const source = String(markdownText || "");
    const fenceRegex = /```([a-zA-Z0-9_+-]*)\r?\n([\s\S]*?)```/g;
    const parts = [];
    let lastIndex = 0;
    let match;

    while ((match = fenceRegex.exec(source)) !== null) {
      if (match.index > lastIndex) {
        parts.push(renderMarkdownBlock(source.slice(lastIndex, match.index)));
      }
      const lang = escapeHtml(match[1] || "code");
      const code = escapeHtml(match[2].replace(/\n$/, ""));
      parts.push(
        `<div class="code-block">` +
          `<div class="code-block-header"><span>${lang}</span>` +
          `<button type="button" class="code-copy-btn">Copy</button></div>` +
          `<pre><code>${code}</code></pre>` +
        `</div>`
      );
      lastIndex = fenceRegex.lastIndex;
    }

    if (lastIndex < source.length) {
      parts.push(renderMarkdownBlock(source.slice(lastIndex)));
    }

    return parts.join("") || `<p></p>`;
  }

  // ============================================================================
  // UI Rendering Helpers
  // ============================================================================

  function updateStageMode() {
    const hasMessages = state.messages.length > 0;
    chatStage.classList.toggle("is-welcome", !hasMessages);
    clearChatBtn.disabled = !hasMessages || state.isGenerating;
  }

  function showValidationError(message) {
    validationBanner.textContent = message;
    validationBanner.hidden = false;
    chatForm.classList.remove("shake");
    void chatForm.offsetWidth;
    chatForm.classList.add("shake");
    messageInput.focus();
  }

  function clearValidationError() {
    validationBanner.hidden = true;
    validationBanner.textContent = "";
  }

  function setGenerating(active) {
    state.isGenerating = active;
    sendBtn.disabled = active;
    clearChatBtn.disabled = active || state.messages.length === 0;
  }

  function createAssistantShell(timestampIso) {
    const row = document.createElement("div");
    row.className = "message-row assistant";

    const card = document.createElement("div");
    card.className = "assistant-card";

    const avatar = document.createElement("div");
    avatar.className = "assistant-avatar";
    avatar.setAttribute("aria-hidden", "true");
    avatar.innerHTML = `
      <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
        <path d="M12 2L14.8 8.5L22 9.3L16.5 14L18.2 21L12 17.3L5.8 21L7.5 14L2 9.3L9.2 8.5L12 2Z" />
      </svg>
    `;

    const body = document.createElement("div");
    body.className = "assistant-body";

    const header = document.createElement("div");
    header.className = "assistant-header";
    header.innerHTML = `<span class="assistant-name">AliyanGPT</span>`;

    const contentEl = document.createElement("div");
    contentEl.className = "markdown-content";

    const metaEl = document.createElement("div");
    metaEl.className = "message-meta";

    const timeEl = document.createElement("span");
    timeEl.className = "message-time";
    timeEl.textContent = formatTimestamp(timestampIso);

    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "copy-answer-btn";
    copyBtn.innerHTML = `
      <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect>
        <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path>
      </svg>
      <span>Copy Answer</span>
    `;

    metaEl.appendChild(timeEl);
    metaEl.appendChild(copyBtn);

    body.appendChild(header);
    body.appendChild(contentEl);
    body.appendChild(metaEl);

    card.appendChild(avatar);
    card.appendChild(body);
    row.appendChild(card);

    return { row, contentEl, metaEl, timeEl, copyBtn };
  }

  function wireCopyAnswerButton(copyBtn, getRawText) {
    copyBtn.addEventListener("click", async () => {
      const ok = await copyToClipboard(getRawText());
      if (!ok) {
        showToast("Unable to copy to clipboard.");
        return;
      }
      copyBtn.classList.add("copied");
      const label = copyBtn.querySelector("span");
      if (label) label.textContent = "Copied!";
      showToast("Answer copied to clipboard");
      setTimeout(() => {
        copyBtn.classList.remove("copied");
        if (label) label.textContent = "Copy Answer";
      }, 2000);
    });
  }

  function appendUserMessageEl(content, timestampIso) {
    const row = document.createElement("div");
    row.className = "message-row user";

    const bubble = document.createElement("div");
    bubble.className = "user-bubble";
    bubble.textContent = content;

    const meta = document.createElement("div");
    meta.className = "message-meta";
    const time = document.createElement("span");
    time.className = "message-time";
    time.textContent = formatTimestamp(timestampIso);
    meta.appendChild(time);

    row.appendChild(bubble);
    row.appendChild(meta);
    messagesContainer.appendChild(row);
    return row;
  }

  function appendAssistantMessageEl(content, timestampIso) {
    const { row, contentEl, copyBtn } = createAssistantShell(timestampIso);
    contentEl.innerHTML = renderMarkdown(content);
    wireCopyAnswerButton(copyBtn, () => content);
    messagesContainer.appendChild(row);
    return row;
  }

  function renderAllMessages() {
    messagesContainer.innerHTML = "";
    for (const msg of state.messages) {
      if (msg.role === "user") {
        appendUserMessageEl(msg.content, msg.created_at);
      } else {
        appendAssistantMessageEl(msg.content, msg.created_at);
      }
    }
    updateStageMode();
    scrollToBottom(true);
  }

  function renderConversationList() {
    conversationList.innerHTML = "";
    if (!state.conversations.length) {
      const empty = document.createElement("div");
      empty.className = "conversation-empty";
      empty.textContent = "No previous conversations yet.";
      conversationList.appendChild(empty);
      return;
    }

    for (const conv of state.conversations) {
      const item = document.createElement("div");
      item.className = "conv-item";
      if (conv.id === state.activeConversationId) {
        item.classList.add("active");
      }
      item.setAttribute("role", "button");
      item.setAttribute("tabindex", "0");

      const main = document.createElement("div");
      main.className = "conv-item-main";

      const title = document.createElement("span");
      title.className = "conv-item-title";
      title.textContent = conv.title || "New Chat";

      const meta = document.createElement("span");
      meta.className = "conv-item-meta";
      meta.textContent = `${conv.message_count || 0} msgs • ${formatRelativeDate(conv.updated_at)}`;

      main.appendChild(title);
      main.appendChild(meta);

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "conv-delete-btn";
      delBtn.title = "Delete conversation";
      delBtn.setAttribute("aria-label", `Delete ${conv.title}`);
      delBtn.innerHTML = `
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <polyline points="3 6 5 6 21 6" />
          <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" />
        </svg>
      `;

      delBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        deleteConversation(conv.id);
      });

      item.addEventListener("click", () => {
        loadConversation(conv.id);
        closeMobileSidebar();
      });

      item.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          loadConversation(conv.id);
          closeMobileSidebar();
        }
      });

      item.appendChild(main);
      item.appendChild(delBtn);
      conversationList.appendChild(item);
    }
  }

  // ============================================================================
  // API Calls
  // ============================================================================

  async function fetchHealthStatus() {
    try {
      const res = await fetch("/api/health");
      const data = await res.json();
      if (data.configured) {
        apiStatusDot.className = "status-dot ready";
        apiStatusText.textContent = `${data.provider} • ${data.model}`;
      } else {
        apiStatusDot.className = "status-dot warn";
        apiStatusText.textContent = "API key not configured";
      }
    } catch (_) {
      apiStatusDot.className = "status-dot warn";
      apiStatusText.textContent = "Backend unreachable";
    }
  }

  async function fetchConversations() {
    try {
      const res = await fetch("/api/conversations");
      if (!res.ok) return;
      const data = await res.json();
      state.conversations = data.conversations || [];
      renderConversationList();
    } catch (_) {
      // Ignore transient load failure
    }
  }

  async function loadConversation(conversationId) {
    if (state.isGenerating) return;
    try {
      const res = await fetch(`/api/conversations/${encodeURIComponent(conversationId)}`);
      if (!res.ok) {
        showToast("Could not load conversation.");
        return;
      }
      const data = await res.json();
      const conv = data.conversation;
      state.activeConversationId = conv.id;
      state.messages = conv.messages || [];
      chatTitle.textContent = conv.title || "AliyanGPT";
      clearValidationError();
      renderAllMessages();
      renderConversationList();
    } catch (_) {
      showToast("Network error while loading conversation.");
    }
  }

  async function deleteConversation(conversationId) {
    if (state.isGenerating) return;
    try {
      const res = await fetch(`/api/conversations/${encodeURIComponent(conversationId)}`, {
        method: "DELETE",
      });
      if (!res.ok) {
        showToast("Failed to delete conversation.");
        return;
      }
      if (state.activeConversationId === conversationId) {
        startNewChat();
      }
      await fetchConversations();
      showToast("Conversation deleted");
    } catch (_) {
      showToast("Network error while deleting conversation.");
    }
  }

  async function clearCurrentChat() {
    if (state.isGenerating || state.messages.length === 0) return;

    if (state.activeConversationId) {
      try {
        const res = await fetch(
          `/api/conversations/${encodeURIComponent(state.activeConversationId)}/clear`,
          { method: "POST" }
        );
        if (!res.ok) {
          showToast("Failed to clear chat.");
          return;
        }
      } catch (_) {
        showToast("Network error while clearing chat.");
        return;
      }
    }

    state.messages = [];
    chatTitle.textContent = "AliyanGPT";
    clearValidationError();
    messageInput.value = "";
    autoResizeTextarea();
    renderAllMessages();
    await fetchConversations();
    messageInput.focus();
    showToast("Chat cleared");
  }

  function startNewChat() {
    if (state.isGenerating) return;
    state.activeConversationId = null;
    state.messages = [];
    chatTitle.textContent = "AliyanGPT";
    clearValidationError();
    messageInput.value = "";
    autoResizeTextarea();
    renderAllMessages();
    renderConversationList();
    messageInput.focus();
  }

  // ============================================================================
  // Sending Messages with Thinking Indicator + Smooth Typing Effect
  // ============================================================================

  async function sendPrompt(promptText, { appendUser = true } = {}) {
    clearValidationError();
    setGenerating(true);

    const nowIso = new Date().toISOString();
    if (appendUser) {
      state.messages.push({
        id: `temp-user-${Date.now()}`,
        role: "user",
        content: promptText,
        created_at: nowIso,
      });
      updateStageMode();
      appendUserMessageEl(promptText, nowIso);
      scrollToBottom(true);
    }

    // Create assistant shell with loading/thinking animation
    const { row, contentEl, metaEl, timeEl, copyBtn } = createAssistantShell(nowIso);
    metaEl.style.display = "none";
    contentEl.innerHTML = `
      <div class="thinking-indicator" aria-label="AI is generating a response">
        <span class="typing-dots"><span></span><span></span><span></span></span>
        <span>AliyanGPT is thinking...</span>
      </div>
    `;
    messagesContainer.appendChild(row);
    scrollToBottom(true);

    let targetText = "";
    let displayedLength = 0;
    let streamFinished = false;
    let finalizedData = null;
    let streamError = null;
    let typingRafId = null;
    let lastTick = 0;

    function renderTypedProgress(showCaret) {
      const slice = targetText.slice(0, displayedLength);
      contentEl.innerHTML = renderMarkdown(slice) + (showCaret ? '<span class="typing-caret"></span>' : "");
      scrollToBottom(false);
    }

    function stepTyping(timestamp) {
      if (streamError) return;

      if (!lastTick) lastTick = timestamp;
      const elapsed = timestamp - lastTick;

      if (targetText.length > displayedLength) {
        // Adaptive speed: smooth typewriter pace that catches up gracefully on long streams
        const backlog = targetText.length - displayedLength;
        const charsPerStep = backlog > 240 ? 12 : backlog > 80 ? 5 : backlog > 20 ? 2 : 1;
        if (elapsed >= 14) {
          displayedLength = Math.min(targetText.length, displayedLength + charsPerStep);
          renderTypedProgress(true);
          lastTick = timestamp;
        }
      }

      if (!streamFinished || displayedLength < targetText.length) {
        typingRafId = requestAnimationFrame(stepTyping);
      } else {
        finishAssistantRender();
      }
    }

    function finishAssistantRender() {
      if (typingRafId) {
        cancelAnimationFrame(typingRafId);
        typingRafId = null;
      }

      const finalText = finalizedData?.assistant_message?.content || targetText;
      const finalTime = finalizedData?.assistant_message?.created_at || nowIso;
      contentEl.innerHTML = renderMarkdown(finalText);
      timeEl.textContent = formatTimestamp(finalTime);
      metaEl.style.display = "flex";
      wireCopyAnswerButton(copyBtn, () => finalText);

      if (finalizedData) {
        state.activeConversationId = finalizedData.conversation.id;
        state.messages = finalizedData.conversation.messages;
        chatTitle.textContent = finalizedData.conversation.title || "AliyanGPT";
      }

      setGenerating(false);
      fetchConversations();
      scrollToBottom(false);
      messageInput.focus();
    }

    function showInlineError(message) {
      if (typingRafId) {
        cancelAnimationFrame(typingRafId);
        typingRafId = null;
      }
      metaEl.style.display = "none";
      contentEl.innerHTML = "";
      const errCard = document.createElement("div");
      errCard.className = "error-card";

      const msgSpan = document.createElement("span");
      msgSpan.textContent = message;

      const retryBtn = document.createElement("button");
      retryBtn.type = "button";
      retryBtn.className = "retry-btn";
      retryBtn.textContent = "Retry";
      retryBtn.addEventListener("click", () => {
        if (state.isGenerating) return;
        row.remove();
        sendPrompt(promptText, { appendUser: false });
      });

      errCard.appendChild(msgSpan);
      errCard.appendChild(retryBtn);
      contentEl.appendChild(errCard);

      setGenerating(false);
      scrollToBottom(true);
    }

    try {
      const response = await fetch("/api/chat/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: promptText,
          conversation_id: state.activeConversationId,
        }),
      });

      if (!response.ok) {
        let errDetail = `Server error (${response.status}).`;
        try {
          const errJson = await response.json();
          if (errJson.detail) errDetail = errJson.detail;
        } catch (_) {
          // ignore
        }
        streamError = errDetail;
        showInlineError(errDetail);
        return;
      }

      if (!response.body) {
        throw new Error("Streaming response body is unavailable.");
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let startedTyping = false;

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const events = buffer.split("\n\n");
        buffer = events.pop() || "";

        for (const eventChunk of events) {
          const line = eventChunk
            .split("\n")
            .find((l) => l.startsWith("data:"));
          if (!line) continue;

          let parsed;
          try {
            parsed = JSON.parse(line.slice(5).trim());
          } catch (_) {
            continue;
          }

          if (parsed.type === "delta" && parsed.content) {
            targetText += parsed.content;
            if (!startedTyping) {
              startedTyping = true;
              typingRafId = requestAnimationFrame(stepTyping);
            }
          } else if (parsed.type === "done") {
            finalizedData = parsed;
            if (!targetText && parsed.assistant_message?.content) {
              targetText = parsed.assistant_message.content;
            }
            streamFinished = true;
            if (!startedTyping) {
              startedTyping = true;
              typingRafId = requestAnimationFrame(stepTyping);
            }
          } else if (parsed.type === "error") {
            streamError = parsed.detail || "AI generation failed.";
            showInlineError(streamError);
            return;
          }
        }
      }

      streamFinished = true;
      if (!startedTyping && !streamError) {
        if (finalizedData) {
          finishAssistantRender();
        } else {
          showInlineError("No response was received from the AI service.");
        }
      }
    } catch (err) {
      streamError = err?.message || "Network error. Ensure the backend server is running.";
      showInlineError(streamError);
    }
  }

  // ============================================================================
  // Event Listeners & Sidebar Controls
  // ============================================================================

  function isMobileViewport() {
    return window.matchMedia("(max-width: 900px)").matches;
  }

  function toggleSidebar() {
    if (isMobileViewport()) {
      appShell.classList.toggle("sidebar-open");
    } else {
      appShell.classList.toggle("sidebar-collapsed");
    }
  }

  function closeMobileSidebar() {
    appShell.classList.remove("sidebar-open");
  }

  sidebarToggleBtn.addEventListener("click", toggleSidebar);
  sidebarCloseBtn.addEventListener("click", closeMobileSidebar);
  sidebarBackdrop.addEventListener("click", closeMobileSidebar);

  newChatBtn.addEventListener("click", () => {
    startNewChat();
    closeMobileSidebar();
  });
  headerNewChatBtn.addEventListener("click", startNewChat);
  clearChatBtn.addEventListener("click", clearCurrentChat);

  let suppressNextNewline = false;
  let suppressTimer = null;

  function clearStrayNewline() {
    if (!messageInput.value.trim()) {
      messageInput.value = "";
      autoResizeTextarea();
    }
  }

  function armNewlineSuppression() {
    suppressNextNewline = true;
    if (suppressTimer) clearTimeout(suppressTimer);
    suppressTimer = setTimeout(() => {
      if (suppressNextNewline) {
        clearStrayNewline();
        suppressNextNewline = false;
      }
    }, 300);
  }

  function handleSendAction() {
    if (state.isGenerating) return;

    const text = messageInput.value.trim();
    if (!text) {
      messageInput.value = "";
      autoResizeTextarea();
      showValidationError("Please enter a question or message before sending.");
      return;
    }

    messageInput.value = "";
    autoResizeTextarea();
    sendPrompt(text, { appendUser: true });
  }

  messageInput.addEventListener("beforeinput", (e) => {
    if (
      suppressNextNewline &&
      (e.inputType === "insertLineBreak" ||
        e.inputType === "insertParagraph" ||
        e.data === "\n" ||
        e.data === "\r")
    ) {
      e.preventDefault();
    }
  });

  messageInput.addEventListener("input", () => {
    if (suppressNextNewline) {
      clearStrayNewline();
    }
    autoResizeTextarea();
    if (messageInput.value.trim()) {
      clearValidationError();
    }
  });

  messageInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      armNewlineSuppression();
      handleSendAction();
    }
  });

  messageInput.addEventListener("keyup", (e) => {
    if (e.key === "Enter" && !e.shiftKey && suppressNextNewline) {
      clearStrayNewline();
      suppressNextNewline = false;
      if (suppressTimer) {
        clearTimeout(suppressTimer);
        suppressTimer = null;
      }
    }
  });

  chatForm.addEventListener("submit", (e) => {
    e.preventDefault();
    handleSendAction();
  });

  // Event delegation for code block Copy buttons
  messagesContainer.addEventListener("click", async (e) => {
    const btn = e.target.closest(".code-copy-btn");
    if (!btn) return;
    const codeEl = btn.closest(".code-block")?.querySelector("pre code");
    if (!codeEl) return;
    const ok = await copyToClipboard(codeEl.textContent || "");
    if (ok) {
      btn.textContent = "Copied!";
      setTimeout(() => {
        btn.textContent = "Copy";
      }, 1800);
    }
  });

  // Initialize
  autoResizeTextarea();
  fetchHealthStatus();
  fetchConversations();
})();
