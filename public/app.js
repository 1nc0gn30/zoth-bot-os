(() => {
  'use strict';

  const DEFAULT_TAILSCALE_URL = 'https://zothos.tailb0828c.ts.net:8190';
  const SOLANA_TIP_ADDRESS = 'GG2eQbVh8ut1BK6j1A2tz7pSySdLpD38BgyEhGcxdXoK';
  const CHAT_STORAGE_KEY = 'zoth_bot_chat_history_v1';
  const CHAT_DRAFT_KEY = 'zoth_bot_composer_draft_v1';
  const ACTIVE_THREAD_KEY = 'zoth_bot_active_thread_id_v1';
  const ACTIVE_JOB_KEY = 'zoth_bot_active_job_v1';
  const SNIPPETS_STORAGE_KEY = 'zoth_bot_snippets_v1';
  const MAX_PERSISTED_MESSAGES = 60;

  const state = {
    tab: 'chat',
    theme: localStorage.getItem('zoth_bot_theme') || 'dark',
    engine: 'hermes',
    model: '',
    modelsByEngine: {},
    defaultModels: {},
    allModelGroups: [],
    modelProviderMap: {},
    effort: 'auto',
    agyMode: '',
    agyCwd: '',
    agySandbox: false,
    agyAutoApprove: true,
    sessionId: null,
    sessionIdsByEngine: { hermes: null, agy: null, muse: null, cove: null },
    threads: [],
    activeThreadId: localStorage.getItem(ACTIVE_THREAD_KEY) || '',
    attachments: [],
    messages: [],
    activeJobId: null,
    eventSource: null,
    speechRecognition: null,
    isRecordingVoice: false,
    voiceBaseText: '',
    convoFamily: 'all',
    convoSearch: '',
    convos: [],
    continuity: [],
    selectedConvo: null,
    socialProfiles: [],
    xConnector: null,
    playbooks: [],
    selectedPlaybook: null,
    editingSteps: [],
    playbookDirty: false,
    playbookMediaPath: '',
    recording: null,
    socialRuns: [],
    scheduledPosts: [],
    activeRunId: null,
    runPollTimer: null,
    coveSites: [],
    comfyStatus: null,
    activeMacroId: null,
    pendingHostAction: null,
    tailscaleUrl: DEFAULT_TAILSCALE_URL,
    bots: [],
    activeBotId: localStorage.getItem('zoth_bot_active_bot_id_v1') || '',
    selectedBotDetail: null,
    autoBotEnabled: true,
    boltStatus: null,
    boltSites: [],
    appVersionInfo: null,
    boltPreviewSite: null,
    boltPreviewMode: 'desktop',
    nativePrefs: {},
    nativeCaps: null,
    usingNativeVoice: false,
    voiceHudOpen: false,
    voiceAutoLoop: true,
    voicePhase: 'idle',
    artifactCode: '',
    artifactLang: 'html',
    findMatches: [],
    findIdx: -1,
    lastHostLogsText: '',
    lastHostLogsUnit: 'zoth-bot-os',
    hudOverview: null,
    hudFilter: 'all',
    hudSearch: '',
    hudSelectedUid: '',
    hudAutoPoll: true,
    hudPollTimer: null,
    hudLoading: false,
    hudBrowserDrive: '',
    hudBrowserPath: ''
  };

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  // --------------------------------------------------------------------------
  // Utilities & Safe Rendering
  // --------------------------------------------------------------------------

  function escapeHtml(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function formatInlineMarkdown(escapedLine) {
    const inlineCode = [];
    let out = escapedLine.replace(/`([^`\n]+)`/g, (_, code) => {
      const idx = inlineCode.length;
      inlineCode.push(`<code>${code}</code>`);
      return `@@INLINECODE_${idx}@@`;
    });

    const mdLinks = [];
    out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, label, url) => {
      const idx = mdLinks.length;
      mdLinks.push(`<a href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`);
      return `@@MDLINK_${idx}@@`;
    });

    out = out
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/~~([^~]+)~~/g, '<del>$1</del>')
      .replace(/(^|[\s(])\*([^*\n]+)\*(?=[\s).,!?:;]|$)/g, '$1<em>$2</em>')
      .replace(/(https?:\/\/[^\s<]+)/g, '<a href="$1" target="_blank" rel="noopener noreferrer">$1</a>');

    mdLinks.forEach((snippet, idx) => {
      out = out.replace(`@@MDLINK_${idx}@@`, snippet);
    });
    inlineCode.forEach((snippet, idx) => {
      out = out.replace(`@@INLINECODE_${idx}@@`, snippet);
    });
    return out;
  }

  function parseTableRowCells(line) {
    return line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim());
  }

  function renderMarkdown(raw) {
    const text = String(raw || '').replace(/\r\n/g, '\n');
    const codeBlocks = [];

    const withPlaceholders = text.replace(/```([\w.+-]*)\n?([\s\S]*?)```/g, (_, lang, code) => {
      const idx = codeBlocks.length;
      const rawLang = (lang || 'code').trim().toLowerCase() || 'code';
      const safeLang = escapeHtml(rawLang);
      const safeCode = escapeHtml(code.replace(/\n$/, ''));
      const canPreview = rawLang === 'html' || rawLang === 'htm' || rawLang === 'svg';
      codeBlocks.push(
        `<div class="code-block" data-code-lang="${safeLang}">` +
          `<div class="code-block-head">` +
            `<span class="code-lang">${safeLang}</span>` +
            `<span class="code-block-actions">` +
              (canPreview ? `<button class="code-preview-btn" type="button">▶ Preview</button>` : '') +
              `<button class="code-save-btn" type="button">↓ Save</button>` +
              `<button class="code-copy-btn" type="button">Copy</button>` +
            `</span>` +
          `</div>` +
          `<pre><code>${safeCode}</code></pre>` +
        `</div>`
      );
      return `\n@@CODEBLOCK_${idx}@@\n`;
    });

    const lines = escapeHtml(withPlaceholders).split('\n');
    const parts = [];
    let listType = null;
    let paraLines = [];

    const flushPara = () => {
      if (!paraLines.length) return;
      parts.push(`<p class="md-p">${paraLines.map(formatInlineMarkdown).join('<br>')}</p>`);
      paraLines = [];
    };

    const closeList = () => {
      if (!listType) return;
      parts.push(listType === 'ol' ? '</ol>' : '</ul>');
      listType = null;
    };

    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      const trimmed = line.trim();

      if (/^@@CODEBLOCK_\d+@@$/.test(trimmed)) {
        flushPara();
        closeList();
        parts.push(trimmed);
        continue;
      }

      if (!trimmed) {
        flushPara();
        closeList();
        continue;
      }

      // Horizontal rule
      if (/^([-*_]){3,}$/.test(trimmed)) {
        flushPara();
        closeList();
        parts.push('<hr class="md-hr">');
        continue;
      }

      // GFM Pipe Table (header row + separator row)
      if (trimmed.includes('|') && i + 1 < lines.length && /^\|?[\s:-]+\|[\s|:-]+$/.test(lines[i + 1].trim())) {
        flushPara();
        closeList();
        const headers = parseTableRowCells(trimmed);
        i += 2;
        const rows = [];
        while (i < lines.length && lines[i].trim().includes('|')) {
          rows.push(parseTableRowCells(lines[i]));
          i++;
        }
        i--;
        const thead = `<thead><tr>${headers.map((h) => `<th>${formatInlineMarkdown(h)}</th>`).join('')}</tr></thead>`;
        const tbody = rows.length
          ? `<tbody>${rows.map((r) => `<tr>${headers.map((_, ci) => `<td>${formatInlineMarkdown(r[ci] || '')}</td>`).join('')}</tr>`).join('')}</tbody>`
          : '';
        parts.push(`<div class="md-table-wrap"><table class="md-table">${thead}${tbody}</table></div>`);
        continue;
      }

      // Blockquote (escaped > is &gt;)
      if (/^&gt;\s?/.test(trimmed)) {
        flushPara();
        closeList();
        const qLines = [];
        while (i < lines.length && /^&gt;\s?/.test(lines[i].trim())) {
          qLines.push(lines[i].trim().replace(/^&gt;\s?/, ''));
          i++;
        }
        i--;
        parts.push(`<blockquote class="md-quote">${qLines.map(formatInlineMarkdown).join('<br>')}</blockquote>`);
        continue;
      }

      const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
      if (headingMatch) {
        flushPara();
        closeList();
        const level = Math.min(headingMatch[1].length, 3);
        parts.push(`<h${level + 2} class="md-h${level}">${formatInlineMarkdown(headingMatch[2])}</h${level + 2}>`);
        continue;
      }

      // Task list item (- [x] or - [ ])
      const taskMatch = trimmed.match(/^[-*]\s+\[([ xX])\]\s+(.+)$/);
      if (taskMatch) {
        flushPara();
        if (listType !== 'ul') {
          closeList();
          parts.push('<ul class="md-list">');
          listType = 'ul';
        }
        const checked = taskMatch[1].toLowerCase() === 'x';
        parts.push(`<li class="md-task"><span class="md-task-box">${checked ? '☑' : '☐'}</span>${formatInlineMarkdown(taskMatch[2])}</li>`);
        continue;
      }

      const ulMatch = trimmed.match(/^[-*•]\s+(.+)$/);
      if (ulMatch) {
        flushPara();
        if (listType !== 'ul') {
          closeList();
          parts.push('<ul class="md-list">');
          listType = 'ul';
        }
        parts.push(`<li>${formatInlineMarkdown(ulMatch[1])}</li>`);
        continue;
      }

      const olMatch = trimmed.match(/^\d+\.\s+(.+)$/);
      if (olMatch) {
        flushPara();
        if (listType !== 'ol') {
          closeList();
          parts.push('<ol class="md-list">');
          listType = 'ol';
        }
        parts.push(`<li>${formatInlineMarkdown(olMatch[1])}</li>`);
        continue;
      }

      closeList();
      paraLines.push(line);
    }

    flushPara();
    closeList();

    let html = parts.join('');
    codeBlocks.forEach((block, idx) => {
      html = html.replace(`@@CODEBLOCK_${idx}@@`, block);
    });
    return html;
  }

  const renderMarkdownLite = renderMarkdown;

  function toast(message) {
    const region = $('#toast-region');
    if (!region) return;
    const el = document.createElement('div');
    el.className = 'toast';
    el.textContent = message;
    region.appendChild(el);
    setTimeout(() => {
      el.remove();
    }, 3200);
  }

  async function apiJson(url, options = {}) {
    const opts = { ...options };
    if (opts.body && !(opts.body instanceof FormData) && typeof opts.body === 'object') {
      opts.headers = { 'Content-Type': 'application/json', ...(opts.headers || {}) };
      opts.body = JSON.stringify(opts.body);
    }
    const res = await fetch(url, opts);
    const contentType = res.headers.get('content-type') || '';
    const data = contentType.includes('application/json') ? await res.json() : await res.text();
    if (!res.ok) {
      const msg = (data && (data.error || data.message || data.detail)) || `HTTP ${res.status}`;
      throw new Error(msg);
    }
    return data;
  }

  async function copyText(text, label = 'Copied to clipboard') {
    try {
      if (window.ZothNative && typeof window.ZothNative.copyToClipboard === 'function') {
        if (window.ZothNative.copyToClipboard(String(text ?? ''))) {
          toast(label);
          return;
        }
      }
    } catch {}
    try {
      await navigator.clipboard.writeText(text);
      toast(label);
    } catch {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
      toast(label);
    }
  }

  function saveOrDownloadTextFile(filename, content, mimeType = 'text/markdown') {
    try {
      if (window.ZothNative && typeof window.ZothNative.saveTextFile === 'function') {
        const raw = window.ZothNative.saveTextFile(filename, content, mimeType);
        const res = raw ? JSON.parse(raw) : null;
        if (res && res.ok) {
          haptic('confirm');
          toast(`Saved ${res.path || filename}`);
          return true;
        }
      }
    } catch {}
    const blob = new Blob([content], { type: `${mimeType};charset=utf-8` });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast(`Exported ${filename}`);
    return true;
  }

  function formatTime(ts) {
    if (!ts) return '';
    try {
      const d = new Date(ts);
      if (Number.isNaN(d.getTime())) return String(ts);
      return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
    } catch {
      return String(ts);
    }
  }

  // --------------------------------------------------------------------------
  // Theme & Navigation
  // --------------------------------------------------------------------------

  function haptic(kind = 'tick') {
    try {
      if (window.ZothNative && typeof window.ZothNative.haptic === 'function') {
        window.ZothNative.haptic(kind);
      } else if (navigator.vibrate) {
        navigator.vibrate(kind === 'confirm' ? 18 : 10);
      }
    } catch {}
  }

  function applyTheme(theme) {
    state.theme = theme === 'light' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', state.theme);
    localStorage.setItem('zoth_bot_theme', state.theme);
    const metaTheme = $('#meta-theme-color');
    if (metaTheme) metaTheme.setAttribute('content', state.theme === 'light' ? '#faf9f5' : '#0b0c10');
    const label = $('#desktop-theme-label');
    if (label) label.textContent = state.theme === 'light' ? 'Obsidian Dark' : 'Ivory Light';
    try {
      window.ZothNative?.setSystemBarTheme?.(state.theme === 'light');
    } catch {}
  }

  function switchTab(tabName) {
    if (state.tab !== tabName) haptic('tick');
    state.tab = tabName;
    $$('.view').forEach((v) => v.classList.toggle('is-active', v.id === `view-${tabName}`));
    $$('[data-tab]').forEach((btn) => {
      const active = btn.dataset.tab === tabName;
      btn.classList.toggle('is-active', active);
      btn.setAttribute('aria-selected', active ? 'true' : 'false');
    });

    if (tabName === 'hud') {
      loadFleetHud(false);
      startHudAutoPoll();
    } else {
      stopHudAutoPoll();
    }
    if (tabName === 'bots') {
      loadBots();
      loadAutoBotGovernor(false);
    }
    if (tabName === 'bolt') loadBolt();
    if (tabName === 'convos') loadConvos();
    if (tabName === 'social') loadSocial();
    if (tabName === 'cove') loadCove();
    if (tabName === 'system') {
      loadSystemStatus();
      renderNativeShellCard();
      loadHostLogs();
    }
    try {
      window.ZothNative?.setPullToRefreshEnabled?.(tabName !== 'chat');
    } catch {}
  }

  // --------------------------------------------------------------------------
  // 01 · CHAT (Hermes + AGY + Cove)
  // --------------------------------------------------------------------------

  function setEngine(engine) {
    state.engine = engine;
    $$('#engine-switcher .seg-btn').forEach((btn) => {
      btn.classList.toggle('is-active', btn.dataset.engine === engine);
    });
    const agyBar = $('#agy-options-bar');
    if (agyBar) agyBar.classList.toggle('is-hidden', engine !== 'agy');
    const reasoningGroup = $('#reasoning-group');
    if (reasoningGroup && !agyBar) reasoningGroup.classList.toggle('is-hidden', engine !== 'agy');

    const input = $('#chat-input');
    if (input) {
      const names = { hermes: 'Hermes', agy: 'AGY', muse: 'Muse', cove: 'Cove' };
      input.placeholder = `Message ${names[engine] || engine}…`;
    }
    const mobileChip = $('#mobile-status-text');
    if (mobileChip) mobileChip.textContent = engine.toUpperCase();

    // Isolate session IDs per engine so switching Hermes <-> AGY <-> Cove never leaks invalid IDs
    const engSid = state.sessionIdsByEngine?.[engine] || null;
    state.sessionId = engSid;
    const badge = $('#session-badge');
    const text = $('#session-id-text');
    if (badge && text) {
      badge.classList.toggle('is-hidden', !engSid);
      text.textContent = engSid || '';
    }

    populateModelSelect();
  }

  function setSessionId(id, engineOverride = null) {
    const eng = engineOverride || state.engine || 'hermes';
    const cleanId = id || null;
    if (!state.sessionIdsByEngine) state.sessionIdsByEngine = { hermes: null, agy: null, cove: null };
    state.sessionIdsByEngine[eng] = cleanId;
    if (eng === state.engine) {
      state.sessionId = cleanId;
      const badge = $('#session-badge');
      const text = $('#session-id-text');
      if (badge && text) {
        badge.classList.toggle('is-hidden', !state.sessionId);
        text.textContent = state.sessionId || '';
      }
    }
  }

  async function loadModels(forceRefresh = false) {
    try {
      const data = await apiJson(forceRefresh ? '/api/models?refresh=1' : '/api/models');
      state.defaultModels = {
        hermes: data.default_hermes || '',
        agy: data.default_agy || '',
        muse: data.default_muse || 'muse-spark-1.3',
        cove: data.default_cove || ''
      };
      state.modelProviderMap = {};
      if (data.providers && typeof data.providers === 'object') {
        Object.entries(data.providers).forEach(([prov, list]) => {
          (list || []).forEach((m) => {
            const id = typeof m === 'string' ? m : m.id;
            // First provider wins so default working provider (e.g. google-ai-ultra) is never overwritten by custom
            if (id && !state.modelProviderMap[id]) state.modelProviderMap[id] = prov;
          });
        });
      }
      if (data.default_hermes && data.default_hermes_provider) {
        state.modelProviderMap[data.default_hermes] = data.default_hermes_provider;
      }
      const groups = normalizeModelGroups(data);
      state.allModelGroups = groups;
      populateModelSelect();
      if (forceRefresh) {
        toast(`Loaded ${data.agy_count || (data.agy || []).length} AGY + ${(data.hermes || []).length} Hermes models`);
      }
    } catch (err) {
      const sel = $('#model-select');
      if (sel) sel.innerHTML = `<option value="">Default (${escapeHtml(state.engine)})</option>`;
    }
  }

  function normalizeModelGroups(data) {
    // Supports Zoth Bot OS unified payload: { hermes, agy, agy_families, cove, providers }
    if (!data) return [];
    if (Array.isArray(data.hermes) || Array.isArray(data.agy) || Array.isArray(data.cove)) {
      const groups = [];
      if (data.providers && typeof data.providers === 'object' && Object.keys(data.providers).length) {
        Object.entries(data.providers).forEach(([prov, models]) => {
          if (!Array.isArray(models) || !models.length) return;
          const label = models[0]?.provider_label || prov;
          groups.push({ label, provider: prov, engine: 'hermes', models });
        });
      } else if (Array.isArray(data.hermes) && data.hermes.length) {
        groups.push({ label: 'Hermes Models', engine: 'hermes', models: data.hermes });
      }
      if (data.agy_families && typeof data.agy_families === 'object' && Object.keys(data.agy_families).length) {
        Object.entries(data.agy_families).forEach(([fam, models]) => {
          if (!Array.isArray(models) || !models.length) return;
          groups.push({ label: `AGY · ${fam}`, provider: 'agy', engine: 'agy', models });
        });
      } else if (Array.isArray(data.agy) && data.agy.length) {
        groups.push({ label: 'Antigravity (AGY)', engine: 'agy', models: data.agy });
      }
      if (Array.isArray(data.muse) && data.muse.length) {
        groups.push({ label: 'Meta Muse Code', provider: 'meta', engine: 'muse', models: data.muse });
      }
      if (Array.isArray(data.cove) && data.cove.length) {
        groups.push({ label: 'Cove Netlify Guide', engine: 'cove', models: data.cove });
      }
      return groups;
    }
    if (Array.isArray(data.groups)) return data.groups;
    if (data.providers && typeof data.providers === 'object') {
      return Object.entries(data.providers).map(([label, models]) => ({
        label,
        models: Array.isArray(models) ? models : []
      }));
    }
    const list = Array.isArray(data) ? data : (Array.isArray(data.models) ? data.models : []);
    const byGroup = new Map();
    list.forEach((m) => {
      const obj = typeof m === 'string' ? { id: m, name: m, group: 'Models' } : m;
      const groupName = obj.group || obj.provider || obj.source || 'Models';
      if (!byGroup.has(groupName)) byGroup.set(groupName, []);
      byGroup.get(groupName).push(obj);
    });
    return Array.from(byGroup.entries()).map(([label, models]) => ({ label, models }));
  }

  function populateModelSelect() {
    const sel = $('#model-select');
    if (!sel) return;

    const groups = state.allModelGroups || [];
    if (!groups.length) {
      sel.innerHTML = `<option value="">Default (${escapeHtml(state.engine)})</option>`;
      state.model = '';
      return;
    }

    const filtered = groups.filter((g) => {
      if (!g.engine) return true;
      return String(g.engine).toLowerCase() === state.engine;
    });
    const useGroups = filtered.length ? filtered : groups;

    sel.innerHTML = '';
    let firstValue = '';
    useGroups.forEach((g) => {
      const optgroup = document.createElement('optgroup');
      optgroup.label = g.label || g.provider || 'Models';
      (g.models || []).forEach((m) => {
        const id = typeof m === 'string' ? m : (m.id || m.model || m.value || m.name);
        const label = typeof m === 'string' ? m : (m.label || m.name || m.id);
        if (!id) return;
        const opt = document.createElement('option');
        opt.value = id;
        opt.textContent = label;
        if (!firstValue) firstValue = id;
        optgroup.appendChild(opt);
      });
      if (optgroup.children.length) sel.appendChild(optgroup);
    });

    const preferred = state.defaultModels?.[state.engine] || '';
    if (state.model && sel.querySelector(`option[value="${CSS.escape(state.model)}"]`)) {
      sel.value = state.model;
    } else if (preferred && sel.querySelector(`option[value="${CSS.escape(preferred)}"]`)) {
      sel.value = preferred;
      state.model = preferred;
    } else if (firstValue) {
      sel.value = firstValue;
      state.model = firstValue;
    }
  }

  function renderAttachmentsBar() {
    const bar = $('#chat-attachments');
    if (!bar) return;
    bar.classList.toggle('is-hidden', state.attachments.length === 0);
    bar.innerHTML = state.attachments.map((att, idx) => {
      const label = att.name || att.filename || 'file';
      const url = att.url || '';
      const isImg = Boolean(
        url && (
          String(att.mime || '').startsWith('image/') ||
          /\.(png|jpe?g|webp|gif|bmp|avif)$/i.test(label)
        )
      );
      if (isImg) {
        return `
          <span class="attach-chip attach-chip--img">
            <img class="attach-thumb" src="${escapeHtml(url)}" alt="${escapeHtml(label)}">
            <span>${escapeHtml(label)}</span>
            <button type="button" data-remove-att="${idx}" aria-label="Remove attachment">×</button>
          </span>
        `;
      }
      return `
        <span class="attach-chip">
          <span>📎 ${escapeHtml(label)}</span>
          <button type="button" data-remove-att="${idx}" aria-label="Remove attachment">×</button>
        </span>
      `;
    }).join('');
  }

  async function uploadFile(file) {
    const fd = new FormData();
    fd.append('file', file);
    const res = await fetch('/api/uploads', { method: 'POST', body: fd });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `Upload failed (${res.status})`);
    return data;
  }

  function renderChatFeed() {
    const feed = $('#chat-feed');
    const empty = $('#chat-empty');
    if (!feed) return;
    if (empty) empty.classList.toggle('is-hidden', state.messages.length > 0);

    // Keep empty node, replace rendered messages
    Array.from(feed.querySelectorAll('.msg')).forEach((n) => n.remove());
    state.messages.forEach((m) => {
      feed.appendChild(createMessageNode(m));
    });
    feed.scrollTop = feed.scrollHeight;
  }

  function saveChatHistory() {
    try {
      const persisted = state.messages.slice(-MAX_PERSISTED_MESSAGES).map((m) => ({
        id: m.id,
        role: m.role,
        engine: m.engine,
        model: m.model,
        text: m.text || '',
        tools: Array.isArray(m.tools) ? m.tools : [],
        attachments: Array.isArray(m.attachments) ? m.attachments : [],
        streaming: false
      }));
      localStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify({
        engine: state.engine,
        sessionId: state.sessionId,
        sessionIdsByEngine: state.sessionIdsByEngine,
        messages: persisted
      }));
      syncOfflineBriefingToNative();
    } catch {
      // Ignore storage quota errors
    }
  }

  function restoreChatHistory() {
    try {
      const raw = localStorage.getItem(CHAT_STORAGE_KEY);
      if (!raw) return;
      const parsed = JSON.parse(raw);
      if (parsed && Array.isArray(parsed.messages) && parsed.messages.length) {
        state.messages = parsed.messages.slice(-MAX_PERSISTED_MESSAGES).map((m) => ({
          ...m,
          streaming: false
        }));
      }
      if (parsed?.engine && ['hermes', 'agy', 'muse', 'cove'].includes(parsed.engine)) {
        state.engine = parsed.engine;
      }
      if (parsed?.sessionIdsByEngine && typeof parsed.sessionIdsByEngine === 'object') {
        state.sessionIdsByEngine = {
          hermes: parsed.sessionIdsByEngine.hermes || null,
          agy: parsed.sessionIdsByEngine.agy || null,
          muse: parsed.sessionIdsByEngine.muse || null,
          cove: parsed.sessionIdsByEngine.cove || null
        };
      }
      if (parsed?.sessionId) {
        setSessionId(parsed.sessionId, state.engine);
      }
    } catch {
      // Ignore corrupt storage
    }
  }

  function setActiveThreadId(threadId) {
    state.activeThreadId = threadId || '';
    try {
      if (state.activeThreadId) {
        localStorage.setItem(ACTIVE_THREAD_KEY, state.activeThreadId);
      } else {
        localStorage.removeItem(ACTIVE_THREAD_KEY);
      }
    } catch {}
    renderThreadsBar();
  }

  function renderThreadsBar() {
    const sel = $('#thread-select');
    const delBtn = $('#thread-delete-btn');
    if (!sel) return;

    const opts = ['<option value="">New unsaved thread</option>'];
    (state.threads || []).forEach((t) => {
      const count = Number(t.message_count || 0);
      const eng = (t.engine || 'hermes').toUpperCase();
      const title = String(t.title || 'Untitled Thread');
      const pinPrefix = t.pinned ? '★ ' : '';
      const label = `${pinPrefix}${title} · ${eng} (${count})`;
      const selected = t.id === state.activeThreadId ? ' selected' : '';
      opts.push(`<option value="${escapeHtml(t.id)}"${selected}>${escapeHtml(label)}</option>`);
    });
    sel.innerHTML = opts.join('');
    if (state.activeThreadId && sel.querySelector(`option[value="${CSS.escape(state.activeThreadId)}"]`)) {
      sel.value = state.activeThreadId;
    } else {
      sel.value = '';
    }
    if (delBtn) delBtn.disabled = !state.activeThreadId;
  }

  async function loadThreads(autoRestoreIfEmpty = false) {
    try {
      const data = await apiJson('/api/threads');
      state.threads = Array.isArray(data.threads) ? data.threads : [];
      if (state.activeThreadId && !state.threads.some((t) => t.id === state.activeThreadId)) {
        setActiveThreadId('');
      } else {
        renderThreadsBar();
      }
      if (autoRestoreIfEmpty && !state.messages.length && state.activeThreadId) {
        await selectThread(state.activeThreadId, true);
      }
    } catch {
      renderThreadsBar();
    }
  }

  async function selectThread(threadId, silent = false) {
    if (!threadId) {
      startNewThread(silent);
      return;
    }
    stopActiveChat();
    try {
      const data = await apiJson(`/api/threads/${encodeURIComponent(threadId)}`);
      const t = data.thread;
      if (!t) return;
      state.messages = Array.isArray(t.messages)
        ? t.messages.map((m) => ({ ...m, streaming: false }))
        : [];
      if (t.engine && ['hermes', 'agy', 'cove'].includes(t.engine)) {
        setEngine(t.engine);
      }
      if (t.model) {
        state.model = t.model;
        populateModelSelect();
      }
      setSessionId(null);
      setActiveThreadId(t.id);
      saveChatHistory();
      renderChatFeed();
      if (!silent) toast(`Loaded thread: ${t.title}`);
    } catch (err) {
      if (!silent) toast(`Failed to load thread: ${err.message}`);
    }
  }

  async function syncActiveThread() {
    if (!state.messages.length) return;
    const cleanMessages = state.messages.slice(-MAX_PERSISTED_MESSAGES).map((m) => ({
      id: m.id,
      role: m.role,
      engine: m.engine || state.engine,
      model: m.model || state.model,
      text: m.text || '',
      tools: Array.isArray(m.tools) ? m.tools : [],
      attachments: Array.isArray(m.attachments) ? m.attachments : [],
      streaming: false
    }));

    const existing = state.threads.find((t) => t.id === state.activeThreadId);
    const firstUser = cleanMessages.find((m) => m.role === 'user' && m.text.trim());
    const derivedTitle = existing?.title
      || (firstUser ? firstUser.text.trim().replace(/\s+/g, ' ').slice(0, 60) : 'Synced Thread');

    try {
      const res = await apiJson('/api/threads', {
        method: 'POST',
        body: {
          id: state.activeThreadId || undefined,
          title: derivedTitle,
          engine: state.engine,
          model: state.model || '',
          bot_id: state.activeBotId || '',
          messages: cleanMessages
        }
      });
      if (res?.thread?.id) {
        state.activeThreadId = res.thread.id;
        try {
          localStorage.setItem(ACTIVE_THREAD_KEY, state.activeThreadId);
        } catch {}
        const summary = {
          id: res.thread.id,
          title: res.thread.title,
          engine: res.thread.engine,
          model: res.thread.model,
          updated_at: res.thread.updated_at,
          message_count: res.thread.message_count
        };
        state.threads = [summary, ...state.threads.filter((t) => t.id !== summary.id)];
        renderThreadsBar();
      }
    } catch {
      // Non-fatal: localStorage still retains messages if backend unreachable
    }
  }

  function startNewThread(silent = false) {
    stopActiveChat();
    state.messages = [];
    setSessionId(null);
    setActiveThreadId('');
    try {
      localStorage.removeItem(CHAT_STORAGE_KEY);
    } catch {}
    renderChatFeed();
    if (!silent) toast('Started new synced thread');
  }

  async function deleteActiveThread() {
    if (!state.activeThreadId) {
      toast('No saved thread selected');
      return;
    }
    const targetId = state.activeThreadId;
    try {
      await apiJson(`/api/threads/${encodeURIComponent(targetId)}`, { method: 'DELETE' });
      state.threads = state.threads.filter((t) => t.id !== targetId);
      startNewThread(true);
      toast('Synced thread deleted');
    } catch (err) {
      toast(`Delete failed: ${err.message}`);
    }
  }

  function clearChatHistory() {
    startNewThread(true);
    toast('Chat history cleared');
  }

  function exportChatMarkdown() {
    if (!state.messages.length) {
      toast('No chat messages to export yet');
      return;
    }

    const now = new Date();
    const pad = (n) => String(n).padStart(2, '0');
    const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}`;
    const header = [
      '# Zoth Bot OS — Chat Export',
      '',
      `- **Exported**: ${now.toLocaleString()}`,
      `- **Engine**: ${(state.engine || 'hermes').toUpperCase()}`,
      state.model ? `- **Model**: \`${state.model}\`` : null,
      state.sessionId ? `- **Session**: \`${state.sessionId}\`` : null,
      '',
      '---',
      ''
    ].filter((line) => line !== null);

    const body = state.messages.map((m) => {
      const roleLabel = m.role === 'user'
        ? `## You (${(m.engine || state.engine || 'hermes').toUpperCase()})`
        : `## ${(m.engine || state.engine || 'hermes').toUpperCase()}${m.model ? ` · ${m.model}` : ''}`;
      const lines = [roleLabel, ''];
      if (Array.isArray(m.attachments) && m.attachments.length) {
        lines.push(`> Attachments: ${m.attachments.map((a) => a.name || a.filename || a.path || 'file').join(', ')}`, '');
      }
      if (Array.isArray(m.tools) && m.tools.length) {
        lines.push(`> Tools: ${m.tools.join(', ')}`, '');
      }
      lines.push(m.text || '_Empty message_', '', '---', '');
      return lines.join('\n');
    });

    const md = `${header.join('\n')}${body.join('\n')}`;
    saveOrDownloadTextFile(`zoth-bot-chat-${stamp}.md`, md, 'text/markdown');
  }

  function applyShareSheetParams() {
    const params = new URLSearchParams(window.location.search);
    const shareTitle = (params.get('share_title') || params.get('title') || '').trim();
    const shareText = (params.get('share_text') || params.get('text') || '').trim();
    const shareUrl = (params.get('share_url') || params.get('url') || '').trim();
    const rawTab = (params.get('tab') || '').trim().toLowerCase();
    const rawEngine = (params.get('engine') || '').trim().toLowerCase();
    const rawBot = (params.get('bot') || '').trim();
    const wantVoice = params.get('voice') === '1' || params.get('voice') === 'true';
    const wantVoiceLoop = params.get('voice_loop') === '1' || params.get('voice_loop') === 'true';
    const wantReadLast = params.get('read_last') === '1' || params.get('read_last') === 'true';
    const validTabs = ['chat', 'bots', 'bolt', 'convos', 'social', 'cove', 'system'];
    const targetTab = validTabs.includes(rawTab) ? rawTab : '';

    const combinedParts = [shareTitle, shareText, shareUrl].filter(Boolean);
    const combined = combinedParts.join('\n\n');

    if (rawBot) {
      setActiveBotId(rawBot, false);
    }
    if (['hermes', 'agy', 'cove'].includes(rawEngine)) {
      setEngine(rawEngine);
    }
    if (targetTab) {
      switchTab(targetTab);
    }

    if (combined) {
      if (targetTab === 'social') {
        const xInput = $('#x-direct-text');
        if (xInput) {
          xInput.value = combined;
          xInput.dispatchEvent(new Event('input', { bubbles: true }));
        }
        const pbTitle = $('#pb-param-title');
        if (pbTitle && shareTitle) pbTitle.value = shareTitle;
        const pbCaption = $('#pb-param-caption');
        if (pbCaption) pbCaption.value = [shareText, shareUrl].filter(Boolean).join('\n') || combined;
        toast('Shared content loaded into Social');
      } else {
        if (!targetTab) switchTab('chat');
        const chatInput = $('#chat-input');
        if (chatInput) {
          chatInput.value = combined;
          chatInput.style.height = 'auto';
          chatInput.style.height = `${Math.min(chatInput.scrollHeight, 150)}px`;
          chatInput.focus();
        }
        toast('Shared content ready in Chat');
      }
    }

    if (wantVoiceLoop) {
      switchTab('chat');
      setTimeout(() => openVoiceHud(true), 320);
    } else if (wantVoice) {
      switchTab('chat');
      setTimeout(() => toggleVoiceInput(true), 320);
    }

    if (wantReadLast) {
      switchTab('chat');
      setTimeout(() => window.__zothReadLastReply?.(), 420);
    }

    if (shareTitle || shareText || shareUrl || targetTab || rawEngine || rawBot || wantVoice || wantVoiceLoop || wantReadLast) {
      try {
        window.history.replaceState({}, document.title, window.location.pathname + window.location.hash);
      } catch {}
    }
  }

  let toggleVoiceInput = () => {};

  function updateVoiceRmsBars(level) {
    const clamped = Math.max(0, Math.min(1, Number(level) || 0));
    const bars = $$('#voice-bars .voice-bar');
    const weights = [0.55, 0.9, 1.0, 0.85, 0.5];
    bars.forEach((bar, i) => {
      const h = Math.round(5 + clamped * weights[i % weights.length] * 15);
      bar.style.height = `${h}px`;
    });
    const orbBars = $$('#voice-orb-bars .voice-orb-bar');
    const orbWeights = [0.4, 0.72, 0.95, 1.0, 0.92, 0.68, 0.42];
    orbBars.forEach((bar, i) => {
      const h = Math.round(10 + clamped * orbWeights[i % orbWeights.length] * 34);
      bar.style.height = `${h}px`;
    });
  }

  function updateVoiceHudPhase(phase, transcriptText = null) {
    state.voicePhase = phase;
    const orb = $('#voice-orb');
    const phaseEl = $('#voice-hud-phase');
    const engEl = $('#voice-hud-engine');
    const trEl = $('#voice-hud-transcript');
    if (orb) {
      orb.classList.toggle('is-listening', phase === 'listening');
      orb.classList.toggle('is-speaking', phase === 'speaking');
    }
    const labels = {
      idle: 'TAP SPEAK TO START',
      listening: 'LISTENING…',
      thinking: 'THINKING…',
      speaking: 'SPEAKING REPLY…'
    };
    if (phaseEl) phaseEl.textContent = labels[phase] || 'READY';
    if (engEl) engEl.textContent = `${(state.engine || 'agy').toUpperCase()}${state.model ? ` · ${state.model}` : ''}`;
    if (trEl && transcriptText !== null) trEl.textContent = transcriptText;
  }

  function openVoiceHud(autoStartMic = true) {
    const bd = $('#voice-hud-backdrop');
    if (!bd) return;
    state.voiceHudOpen = true;
    bd.classList.remove('is-hidden');
    updateVoiceHudPhase('idle', 'Speak naturally — your prompt sends automatically and replies are read aloud.');
    haptic('tap');
    if (autoStartMic) {
      stopSpeakingNow();
      setTimeout(() => toggleVoiceInput(true), 180);
    }
  }

  function closeVoiceHud() {
    state.voiceHudOpen = false;
    $('#voice-hud-backdrop')?.classList.add('is-hidden');
    if (state.isRecordingVoice) toggleVoiceInput(false);
    stopSpeakingNow();
    updateVoiceHudPhase('idle');
  }

  function initVoiceInput() {
    const btn = $('#chat-voice-btn');
    if (!btn) return;

    const setVoiceState = (recording, label = '') => {
      state.isRecordingVoice = Boolean(recording);
      btn.classList.toggle('is-recording', state.isRecordingVoice);
      btn.setAttribute('aria-pressed', state.isRecordingVoice ? 'true' : 'false');
      btn.title = state.isRecordingVoice ? 'Stop voice dictation' : 'Dictate prompt with voice';
      const liveBar = $('#voice-live-bar');
      if (liveBar) liveBar.classList.toggle('is-hidden', !state.isRecordingVoice);
      const liveLabel = $('#voice-live-label');
      if (liveLabel && label) liveLabel.textContent = label;
      if (!state.isRecordingVoice) updateVoiceRmsBars(0);
    };

    const applyVoiceTranscript = (transcript) => {
      const input = $('#chat-input');
      if (!input) return;
      const combined = [state.voiceBaseText, String(transcript || '').trim()].filter(Boolean).join(' ');
      input.value = combined;
      input.style.height = 'auto';
      input.style.height = `${Math.min(input.scrollHeight, 140)}px`;
      try { localStorage.setItem(CHAT_DRAFT_KEY, combined); } catch {}
    };

    // Priority 1: Native Android SpeechRecognizer bridge (works in Android WebView!)
    const hasNativeVoice = Boolean(
      window.ZothNative &&
      typeof window.ZothNative.startVoiceInput === 'function' &&
      (typeof window.ZothNative.hasNativeVoice !== 'function' || window.ZothNative.hasNativeVoice())
    );

    if (hasNativeVoice) {
      state.usingNativeVoice = true;
      btn.classList.remove('is-unsupported');
      btn.title = 'Dictate prompt with Android Voice';

      window.__zothVoiceState = (listening, msg) => {
        setVoiceState(Boolean(listening), listening ? (msg || 'Listening… speak your prompt') : '');
        if (state.voiceHudOpen) {
          if (listening) updateVoiceHudPhase('listening');
          else if (state.voicePhase === 'listening') updateVoiceHudPhase('idle');
        }
        if (!listening && msg && !msg.startsWith('Processing')) toast(msg);
      };

      window.__zothVoiceResult = (transcript, isFinal) => {
        const clean = String(transcript || '').trim();
        if (state.voiceHudOpen && clean) {
          updateVoiceHudPhase(isFinal ? 'thinking' : 'listening', clean);
          if (isFinal) {
            state.voiceBaseText = '';
            const input = $('#chat-input');
            if (input) {
              input.value = '';
              input.style.height = 'auto';
            }
            haptic('confirm');
            sendChatMessage(clean);
            return;
          }
        }
        applyVoiceTranscript(transcript);
        if (isFinal) {
          const input = $('#chat-input');
          state.voiceBaseText = input ? input.value.trim() : '';
          haptic('confirm');
        }
      };

      window.__zothVoiceRms = (level) => {
        if (state.isRecordingVoice || state.voiceHudOpen) updateVoiceRmsBars(level);
      };

      toggleVoiceInput = (forceStart = false) => {
        if (state.isRecordingVoice && !forceStart) {
          try { window.ZothNative.stopVoiceInput(); } catch {}
          setVoiceState(false);
        } else {
          const input = $('#chat-input');
          state.voiceBaseText = input ? input.value.trim() : '';
          try { window.ZothNative.startVoiceInput(); } catch {
            toast('Unable to start Android voice recognition');
          }
        }
      };

      btn.addEventListener('click', () => toggleVoiceInput(false));
      return;
    }

    // Priority 2: Standard Web Speech API (Desktop / Mobile Chrome)
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      btn.classList.add('is-unsupported');
      btn.title = 'Voice input not supported in this browser';
      toggleVoiceInput = () => toast('Voice input is not supported in this browser');
      btn.addEventListener('click', () => toggleVoiceInput(false));
      return;
    }

    const rec = new SpeechRec();
    rec.continuous = true;
    rec.interimResults = true;
    rec.lang = navigator.language || 'en-US';
    state.speechRecognition = rec;

    rec.onstart = () => {
      const input = $('#chat-input');
      state.voiceBaseText = input ? input.value.trim() : '';
      setVoiceState(true);
      toast('Listening… speak your prompt');
    };

    rec.onresult = (event) => {
      let transcript = '';
      for (let i = 0; i < event.results.length; i++) {
        transcript += event.results[i][0].transcript;
      }
      applyVoiceTranscript(transcript);
    };

    rec.onerror = (event) => {
      setVoiceState(false);
      if (event.error && event.error !== 'no-speech' && event.error !== 'aborted') {
        toast(`Voice input error: ${event.error}`);
      }
    };

    rec.onend = () => {
      setVoiceState(false);
    };

    toggleVoiceInput = (forceStart = false) => {
      if (state.isRecordingVoice && !forceStart) {
        try { rec.stop(); } catch {}
      } else if (!state.isRecordingVoice) {
        try { rec.start(); } catch {
          toast('Unable to start microphone');
        }
      }
    };

    btn.addEventListener('click', () => toggleVoiceInput(false));
  }

  function handleCodeCopyClick(e) {
    const prevBtn = e.target.closest('.code-preview-btn');
    if (prevBtn) {
      const block = prevBtn.closest('.code-block');
      const codeEl = block?.querySelector('pre code');
      if (codeEl) openArtifactPreview(block.dataset.codeLang || 'html', codeEl.textContent || '');
      return;
    }
    const saveBtn = e.target.closest('.code-save-btn');
    if (saveBtn) {
      const block = saveBtn.closest('.code-block');
      const codeEl = block?.querySelector('pre code');
      if (codeEl) {
        const lang = (block.dataset.codeLang || 'txt').toLowerCase();
        const extMap = { javascript: 'js', typescript: 'ts', python: 'py', bash: 'sh', shell: 'sh', markdown: 'md', yaml: 'yml' };
        const ext = extMap[lang] || (lang === 'code' ? 'txt' : lang.replace(/[^a-z0-9]/g, '') || 'txt');
        const mime = ext === 'html' || ext === 'htm' ? 'text/html' : ext === 'svg' ? 'image/svg+xml' : 'text/plain';
        saveOrDownloadTextFile(`zoth-snippet-${Date.now()}.${ext}`, codeEl.textContent || '', mime);
      }
      return;
    }
    const btn = e.target.closest('.code-copy-btn');
    if (!btn) return;
    const block = btn.closest('.code-block');
    const codeEl = block?.querySelector('pre code');
    if (!codeEl) return;
    copyText(codeEl.textContent || '', 'Code copied');
    const prev = btn.textContent;
    btn.textContent = 'Copied';
    setTimeout(() => {
      btn.textContent = prev;
    }, 1500);
  }

  function openArtifactPreview(lang, code) {
    const bd = $('#artifact-preview-backdrop');
    const frame = $('#artifact-preview-iframe');
    const title = $('#artifact-preview-title');
    if (!bd || !frame) return;
    state.artifactLang = (lang || 'html').toLowerCase();
    state.artifactCode = String(code || '');
    const isSvg = state.artifactLang === 'svg' || state.artifactCode.trim().startsWith('<svg');
    const srcdoc = isSvg
      ? `<!doctype html><html><body style="margin:0;min-height:100vh;display:grid;place-items:center;background:#0b0c10;">${state.artifactCode}</body></html>`
      : state.artifactCode;
    frame.srcdoc = srcdoc;
    frame.classList.remove('is-mobile');
    $('#artifact-mode-desktop')?.classList.add('is-active');
    $('#artifact-mode-mobile')?.classList.remove('is-active');
    if (title) title.textContent = isSvg ? 'SVG Sandbox Preview' : 'HTML Sandbox Preview';
    bd.classList.remove('is-hidden');
    haptic('tap');
  }

  function closeArtifactPreview() {
    const bd = $('#artifact-preview-backdrop');
    const frame = $('#artifact-preview-iframe');
    if (bd) bd.classList.add('is-hidden');
    if (frame) frame.srcdoc = '';
  }

  function openChatFind() {
    switchTab('chat');
    const bar = $('#chat-find-bar');
    const inp = $('#chat-find-input');
    if (!bar || !inp) return;
    bar.classList.remove('is-hidden');
    inp.focus();
    inp.select();
    runChatFind(inp.value || '');
  }

  function closeChatFind() {
    $('#chat-find-bar')?.classList.add('is-hidden');
    state.findMatches = [];
    state.findIdx = -1;
    $$('#chat-feed .msg').forEach((n) => n.classList.remove('is-find-match', 'is-find-current'));
    if ($('#chat-find-count')) $('#chat-find-count').textContent = '0/0';
  }

  function runChatFind(query) {
    const q = String(query || '').trim().toLowerCase();
    const nodes = $$('#chat-feed .msg');
    nodes.forEach((n) => n.classList.remove('is-find-match', 'is-find-current'));
    state.findMatches = [];
    state.findIdx = -1;
    if (q) {
      nodes.forEach((n) => {
        if ((n.textContent || '').toLowerCase().includes(q)) {
          n.classList.add('is-find-match');
          state.findMatches.push(n);
        }
      });
    }
    if (state.findMatches.length) {
      state.findIdx = state.findMatches.length - 1;
      focusCurrentFindMatch();
    } else if ($('#chat-find-count')) {
      $('#chat-find-count').textContent = '0/0';
    }
  }

  function stepChatFind(delta) {
    if (!state.findMatches.length) return;
    state.findIdx = (state.findIdx + delta + state.findMatches.length) % state.findMatches.length;
    focusCurrentFindMatch();
  }

  function focusCurrentFindMatch() {
    state.findMatches.forEach((n, idx) => n.classList.toggle('is-find-current', idx === state.findIdx));
    const current = state.findMatches[state.findIdx];
    current?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    if ($('#chat-find-count')) {
      $('#chat-find-count').textContent = `${state.findIdx + 1}/${state.findMatches.length}`;
    }
  }

  async function loadHostLogs() {
    const unit = $('#host-logs-unit')?.value || 'zoth-bot-os';
    const lines = Number($('#host-logs-lines')?.value || 80);
    const q = ($('#host-logs-filter')?.value || '').trim();
    const out = $('#host-logs-output');
    const countEl = $('#host-logs-count');
    if (!out) return;
    state.lastHostLogsUnit = unit;
    try {
      const qs = new URLSearchParams({ unit, lines: String(lines) });
      if (q) qs.set('q', q);
      const data = await apiJson(`/api/system/logs?${qs.toString()}`);
      const rows = Array.isArray(data.lines) ? data.lines : [];
      state.lastHostLogsText = rows.join('\n');
      if (countEl) countEl.textContent = `${rows.length} lines`;
      out.textContent = rows.length ? state.lastHostLogsText : `No log lines matched for ${unit}.service.`;
      out.scrollTop = out.scrollHeight;
    } catch (err) {
      if (countEl) countEl.textContent = 'ERR';
      out.textContent = `Unable to read logs for ${unit}: ${err.message}`;
    }
  }

  function diagnoseHostLogsInChat() {
    const tail = (state.lastHostLogsText || '').split('\n').slice(-30).join('\n').trim();
    if (!tail) {
      toast('Tap Tail first to load daemon logs');
      return;
    }
    const unit = state.lastHostLogsUnit || 'zoth-bot-os';
    switchTab('chat');
    const prompt = `Diagnose these recent \`${unit}.service\` logs and give concrete fixes for any warnings or errors:\n\n\`\`\`log\n${tail}\n\`\`\``;
    sendChatMessage(prompt);
    toast(`Sent ${unit} logs to ${(state.engine || 'agent').toUpperCase()}`);
  }

  function createMessageNode(m) {
    const wrap = document.createElement('article');
    wrap.className = `msg msg--${m.role === 'user' ? 'user' : 'assistant'}`;
    if (m.id) wrap.dataset.msgId = m.id;

    const meta = document.createElement('div');
    meta.className = 'msg-meta';
    meta.textContent = m.role === 'user'
      ? `YOU · ${m.engine ? m.engine.toUpperCase() : state.engine.toUpperCase()}`
      : `${(m.engine || state.engine).toUpperCase()}${m.model ? ` · ${m.model}` : ''}`;
    wrap.appendChild(meta);

    if (m.attachments && m.attachments.length) {
      const attRow = document.createElement('div');
      attRow.className = 'msg-attachments';
      attRow.innerHTML = m.attachments.map((a) => {
        const label = a.name || a.filename || a.path || 'file';
        const url = a.url || '';
        const isImg = Boolean(
          url && (
            String(a.mime || '').startsWith('image/') ||
            /\.(png|jpe?g|webp|gif|bmp|avif|svg)$/i.test(label)
          )
        );
        if (isImg) {
          return `<button type="button" class="msg-att-img-btn" data-lightbox-src="${escapeHtml(url)}" data-lightbox-title="${escapeHtml(label)}">` +
            `<img class="msg-att-img" src="${escapeHtml(url)}" alt="${escapeHtml(label)}">` +
            `<span class="msg-att-img-cap">${escapeHtml(label)}</span>` +
          `</button>`;
        }
        return `<span class="attach-chip">📎 ${escapeHtml(label)}</span>`;
      }).join('');
      wrap.appendChild(attRow);
    }

    if (m.tools && m.tools.length) {
      const toolsRow = document.createElement('div');
      toolsRow.className = 'msg-tools';
      toolsRow.innerHTML = m.tools.map((t) => `<span class="tool-badge">⚙ ${escapeHtml(t)}</span>`).join('');
      wrap.appendChild(toolsRow);
    }

    const bubble = document.createElement('div');
    bubble.className = 'msg-bubble';
    bubble.innerHTML = m.text ? renderMarkdown(m.text) : (m.streaming ? '<em>Thinking…</em>' : '');
    wrap.appendChild(bubble);

    if (m.role === 'user' && m.text) {
      const uActions = document.createElement('div');
      uActions.className = 'msg-actions';
      uActions.innerHTML = `
        <button type="button" class="ghost-btn ghost-btn--sm" data-msg-edit="${escapeHtml(m.id || '')}">✎ Edit</button>
        <button type="button" class="ghost-btn ghost-btn--sm" data-msg-copy="${escapeHtml(m.id || '')}">Copy</button>
      `;
      wrap.appendChild(uActions);
    }

    if (m.role !== 'user' && !m.streaming && m.text) {
      const actions = document.createElement('div');
      actions.className = 'msg-actions';
      const usageParts = [];
      if (m.duration_sec != null) usageParts.push(`${m.duration_sec}s`);
      const outTok = m.usage?.output_tokens ?? m.usage?.output;
      const totTok = m.usage?.total_tokens ?? m.usage?.total;
      if (outTok) usageParts.push(`${outTok} out`);
      else if (totTok) usageParts.push(`${totTok} tok`);
      actions.innerHTML = `
        <button type="button" class="ghost-btn ghost-btn--sm" data-msg-copy="${escapeHtml(m.id || '')}">Copy</button>
        <button type="button" class="ghost-btn ghost-btn--sm" data-msg-retry="${escapeHtml(m.id || '')}">↻ Retry</button>
        <button type="button" class="ghost-btn ghost-btn--sm" data-msg-speak="${escapeHtml(m.id || '')}">🔊 Listen</button>
        <button type="button" class="ghost-btn ghost-btn--sm" data-msg-share="${escapeHtml(m.id || '')}">Share</button>
        <button type="button" class="ghost-btn ghost-btn--sm" data-msg-signal="${escapeHtml(m.id || '')}">Signal</button>
        ${state.activeBotId ? `<button type="button" class="ghost-btn ghost-btn--sm" data-msg-save-mem="${escapeHtml(m.id || '')}">Pin Mem</button>` : ''}
        ${usageParts.length ? `<span class="msg-usage-pill">${escapeHtml(usageParts.join(' · '))}</span>` : ''}
      `;
      wrap.appendChild(actions);
    }

    return wrap;
  }

  function updateStreamingNode(msg) {
    const feed = $('#chat-feed');
    if (!feed) return;
    const node = feed.querySelector(`[data-msg-id="${CSS.escape(msg.id)}"]`);
    if (!node) {
      renderChatFeed();
      return;
    }
    const fresh = createMessageNode(msg);
    node.replaceWith(fresh);
    feed.scrollTop = feed.scrollHeight;
  }

  function setStreamingUi(isStreaming, promptLabel = '', jobId = '') {
    $('#chat-stop-btn')?.classList.toggle('is-hidden', !isStreaming);
    const sendBtn = $('#chat-send-btn');
    if (sendBtn) sendBtn.disabled = isStreaming;
    try {
      window.ZothNative?.setKeepScreenOn?.(Boolean(isStreaming));
      if (window.ZothNative && typeof window.ZothNative.setActiveJobNotificationWithId === 'function') {
        window.ZothNative.setActiveJobNotificationWithId(
          Boolean(isStreaming),
          state.engine || 'agent',
          promptLabel ? String(promptLabel).slice(0, 80) : '',
          jobId || state.activeJobId || ''
        );
      } else {
        window.ZothNative?.setActiveJobNotification?.(
          Boolean(isStreaming),
          state.engine || 'agent',
          promptLabel ? String(promptLabel).slice(0, 80) : ''
        );
      }
    } catch {}
  }

  function saveActiveJobPointer(jobId, msgId, engine, model) {
    try {
      if (jobId) {
        localStorage.setItem(ACTIVE_JOB_KEY, JSON.stringify({ jobId, msgId, engine, model, ts: Date.now() }));
      } else {
        localStorage.removeItem(ACTIVE_JOB_KEY);
      }
    } catch {}
  }

  function readActiveJobPointer() {
    try {
      const raw = localStorage.getItem(ACTIVE_JOB_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (parsed && parsed.jobId && Date.now() - (parsed.ts || 0) < 30 * 60 * 1000) {
        return parsed;
      }
    } catch {}
    return null;
  }

  function attachToJobStream(jobId, assistantMsg, promptLabel = '') {
    if (!jobId || !assistantMsg) return;
    if (state.eventSource) {
      try { state.eventSource.close(); } catch {}
      state.eventSource = null;
    }
    state.activeJobId = jobId;
    saveActiveJobPointer(jobId, assistantMsg.id, assistantMsg.engine || state.engine, assistantMsg.model || state.model);
    setStreamingUi(true, promptLabel, jobId);

    const es = new EventSource(`/api/chat/stream/${encodeURIComponent(jobId)}`);
    state.eventSource = es;
    // Track replayed vs incremental stream cleanly
    let replayedBuffer = '';

    const handleEventPayload = (rawData) => {
      if (!rawData) return;
      let evt = null;
      try {
        evt = JSON.parse(rawData);
      } catch {
        replayedBuffer += rawData;
        assistantMsg.text = replayedBuffer;
        updateStreamingNode(assistantMsg);
        return;
      }

      const type = evt.type || evt.event || '';
      if (evt.session_id || evt.sessionId) setSessionId(evt.session_id || evt.sessionId);

      if (type === 'tool_call' || type === 'tool' || evt.tool || evt.tool_name) {
        const toolName = evt.tool || evt.tool_name || evt.name || 'tool';
        if (!assistantMsg.tools.includes(toolName)) assistantMsg.tools.push(toolName);
        updateStreamingNode(assistantMsg);
        return;
      }

      if (type === 'error' || evt.error) {
        assistantMsg.text = `${replayedBuffer || assistantMsg.text || ''}\n\n**Error:** ${evt.error || evt.message || 'Stream error'}`.trim();
        assistantMsg.streaming = false;
        saveActiveJobPointer(null);
        saveChatHistory();
        syncActiveThread();
        updateStreamingNode(assistantMsg);
        stopActiveChat(false);
        handleAssistantCompletion(assistantMsg, true);
        recoverOrPollActiveJobs(false);
        return;
      }

      if (type === 'done' || type === 'complete' || evt.done === true) {
        if (evt.text && !replayedBuffer && !assistantMsg.text) assistantMsg.text = evt.text;
        if (evt.usage && typeof evt.usage === 'object') assistantMsg.usage = evt.usage;
        if (evt.duration_sec != null) assistantMsg.duration_sec = evt.duration_sec;
        assistantMsg.streaming = false;
        saveActiveJobPointer(null);
        saveChatHistory();
        syncActiveThread();
        updateStreamingNode(assistantMsg);
        stopActiveChat(false);
        handleAssistantCompletion(assistantMsg, false);
        recoverOrPollActiveJobs(false);
        return;
      }

      const chunk = evt.delta ?? evt.token ?? evt.chunk ?? evt.text ?? evt.content ?? '';
      if (chunk) {
        replayedBuffer += chunk;
        assistantMsg.text = replayedBuffer;
        updateStreamingNode(assistantMsg);
      }
    };

    es.onmessage = (e) => handleEventPayload(e.data);
    ['chunk', 'text', 'token', 'delta', 'tool', 'tool_call', 'done', 'complete', 'session', 'error'].forEach((evtName) => {
      es.addEventListener(evtName, (e) => {
        if (e.data) {
          try {
            const parsed = JSON.parse(e.data);
            handleEventPayload(JSON.stringify({ type: evtName, ...parsed }));
          } catch {
            handleEventPayload(JSON.stringify({ type: evtName, text: e.data }));
          }
        } else if (evtName === 'done' || evtName === 'complete') {
          assistantMsg.streaming = false;
          saveActiveJobPointer(null);
          saveChatHistory();
          syncActiveThread();
          updateStreamingNode(assistantMsg);
          stopActiveChat(false);
          handleAssistantCompletion(assistantMsg, false);
        }
      });
    });

    es.onerror = () => {
      if (state.eventSource === es) {
        try { es.close(); } catch {}
        state.eventSource = null;
      }
      // Check server job snapshot instead of silently losing the reply when Android sleeps!
      if (assistantMsg.streaming && state.activeJobId === jobId) {
        setTimeout(() => recoverOrPollActiveJobs(true), 1200);
      }
    };
  }

  async function recoverOrPollActiveJobs(autoRecoverSaved = false) {
    try {
      const data = await apiJson('/api/chat/jobs');
      const jobs = Array.isArray(data.jobs) ? data.jobs : [];
      const running = jobs.filter((j) => j.status === 'running' || j.status === 'queued');

      const bar = $('#active-jobs-bar');
      if (bar) {
        if (!running.length) {
          bar.classList.add('is-hidden');
          bar.innerHTML = '';
        } else {
          const top = running[0];
          const elapsed = Math.max(0, Math.round(Date.now() / 1000 - (top.created_at || Date.now() / 1000)));
          const isAttached = state.activeJobId === top.job_id && Boolean(state.eventSource);
          bar.classList.remove('is-hidden');
          bar.innerHTML = `
            <span class="active-job-meta">
              <span class="status-dot is-ok" aria-hidden="true"></span>
              <span>${running.length} active · ${escapeHtml((top.engine || 'agent').toUpperCase())} · ${elapsed}s${top.prompt_preview ? ` · ${escapeHtml(top.prompt_preview.slice(0, 38))}` : ''}</span>
            </span>
            <span class="active-job-actions">
              ${!isAttached ? `<button type="button" class="btn-primary ghost-btn--sm" data-attach-job="${escapeHtml(top.job_id)}">Attach</button>` : ''}
              <button type="button" class="btn-danger ghost-btn--sm" data-stop-job="${escapeHtml(top.job_id)}">Stop</button>
            </span>
          `;
        }
      }

      if (!autoRecoverSaved) return;
      const saved = readActiveJobPointer();
      if (!saved || !saved.jobId) return;
      if (state.activeJobId === saved.jobId && state.eventSource) return;

      const snapRes = await apiJson(`/api/chat/jobs/${encodeURIComponent(saved.jobId)}`);
      const snap = snapRes?.job;
      if (!snap) {
        saveActiveJobPointer(null);
        return;
      }

      let targetMsg = state.messages.find((m) => m.id === saved.msgId);
      if (!targetMsg) {
        targetMsg = {
          id: saved.msgId || `a-${Date.now()}`,
          role: 'assistant',
          engine: snap.engine || saved.engine || state.engine,
          model: snap.model || saved.model || state.model,
          text: snap.text || '',
          tools: Array.isArray(snap.tools) ? snap.tools : [],
          streaming: snap.status === 'running' || snap.status === 'queued'
        };
        state.messages.push(targetMsg);
        renderChatFeed();
      }

      if (snap.status === 'running' || snap.status === 'queued') {
        targetMsg.text = snap.text || targetMsg.text || '';
        targetMsg.tools = Array.isArray(snap.tools) ? snap.tools : targetMsg.tools;
        targetMsg.streaming = true;
        updateStreamingNode(targetMsg);
        attachToJobStream(snap.job_id, targetMsg, snap.prompt_preview || '');
        toast(`Reattached to live ${(snap.engine || 'agent').toUpperCase()} stream`);
      } else {
        targetMsg.text = snap.text || targetMsg.text || (snap.error ? `**Error:** ${snap.error}` : '_Completed._');
        targetMsg.tools = Array.isArray(snap.tools) ? snap.tools : targetMsg.tools;
        if (snap.usage && Object.keys(snap.usage).length) targetMsg.usage = snap.usage;
        if (snap.duration_sec != null) targetMsg.duration_sec = snap.duration_sec;
        if (snap.session_id) setSessionId(snap.session_id);
        targetMsg.streaming = false;
        saveActiveJobPointer(null);
        saveChatHistory();
        syncActiveThread();
        updateStreamingNode(targetMsg);
        setStreamingUi(false);
        toast(`Recovered ${(snap.engine || 'agent').toUpperCase()} reply`);
      }
    } catch {}
  }

  function handleAssistantCompletion(assistantMsg, isError = false) {
    if (!assistantMsg) return;
    const engLabel = (assistantMsg.engine || state.engine || 'agent').toUpperCase();
    const preview = String(assistantMsg.text || '')
      .replace(/```[\s\S]*?```/g, '[code]')
      .replace(/[*#`_>]/g, ' ')
      .replace(/\s+/g, ' ')
      .trim()
      .slice(0, 260);
    try {
      window.ZothNative?.notifyAgentComplete?.(
        isError ? `${engLabel} run failed` : `${engLabel} reply ready`,
        preview || 'Tap to view response in Zoth Bot OS.',
        'chat'
      );
    } catch {}
    if (!isError && (state.voiceHudOpen || state.nativePrefs?.auto_read_replies) && preview) {
      if (state.voiceHudOpen) {
        updateVoiceHudPhase('speaking', preview);
      }
      speakReplyText(assistantMsg.id, assistantMsg.text, null);
    } else if (state.voiceHudOpen) {
      updateVoiceHudPhase('idle', preview || 'Done.');
    }
  }

  async function stopActiveChat(notifyServer = true) {
    if (state.eventSource) {
      state.eventSource.close();
      state.eventSource = null;
    }
    const jobId = state.activeJobId;
    state.activeJobId = null;
    saveActiveJobPointer(null);
    setStreamingUi(false);
    if (notifyServer && jobId) {
      fetch(`/api/chat/stop/${encodeURIComponent(jobId)}`, { method: 'POST' }).catch(() => {});
    }
  }

  async function sendChatMessage(text) {
    const trimmed = text.trim();
    if (!trimmed && state.attachments.length === 0) return;

    const attachmentsSnapshot = [...state.attachments];
    state.attachments = [];
    renderAttachmentsBar();

    const userMsg = {
      id: `u-${Date.now()}`,
      role: 'user',
      engine: state.engine,
      text: trimmed,
      attachments: attachmentsSnapshot
    };
    const assistantMsg = {
      id: `a-${Date.now() + 1}`,
      role: 'assistant',
      engine: state.engine,
      model: state.model,
      text: '',
      tools: [],
      streaming: true
    };
    state.messages.push(userMsg, assistantMsg);
    saveChatHistory();
    syncActiveThread();
    renderChatFeed();
    setStreamingUi(true, trimmed);

    try {
      const resolvedProvider = state.engine === 'hermes'
        ? (state.modelProviderMap?.[state.model] || undefined)
        : undefined;
      const payload = {
        engine: state.engine,
        model: state.model || undefined,
        provider: resolvedProvider,
        message: trimmed,
        prompt: trimmed,
        bot_id: state.activeBotId || undefined,
        auto_bot: state.autoBotEnabled,
        history: state.messages.slice(-8).map((m) => ({ role: m.role, text: m.text || '' })),
        session_id: state.sessionId || undefined,
        effort: state.engine === 'agy' && state.effort !== 'auto' ? state.effort : undefined,
        mode: state.engine === 'agy' && state.agyMode ? state.agyMode : undefined,
        cwd: state.engine === 'agy' && state.agyCwd ? state.agyCwd : undefined,
        sandbox: state.engine === 'agy' ? Boolean(state.agySandbox) : undefined,
        auto_approve: state.engine === 'agy' ? Boolean(state.agyAutoApprove) : undefined,
        attachments: attachmentsSnapshot.map((a) => a.path || a.url || a.id)
      };

      const res = await apiJson('/api/chat/run', { method: 'POST', body: payload });
      const jobId = res.job_id || res.jobId || res.id;
      if (res.session_id || res.sessionId) setSessionId(res.session_id || res.sessionId);

      // Handle Auto-Bot creation or routing event
      if (res.auto_bot_event && res.auto_bot_event.bot) {
        const evtBot = res.auto_bot_event.bot;
        setActiveBotId(evtBot.id, true);
        loadBots(false);
        const notice = $('#chat-autobot-notice');
        if (notice) {
          const verb = res.auto_bot_event.event === 'auto_created' ? 'Auto-created Project Bot' : 'Auto-routed to Project Bot';
          notice.classList.remove('is-hidden');
          notice.innerHTML = `<span>🤖 ${escapeHtml(verb)}: <strong>${escapeHtml(evtBot.name)}</strong> · memories tagged <code>${escapeHtml(evtBot.memory_tag)}</code></span><button type="button" class="ghost-btn ghost-btn--sm" data-inspect-bot="${escapeHtml(evtBot.id)}">Memories</button>`;
        }
        toast(`${res.auto_bot_event.event === 'auto_created' ? 'Created' : 'Routed to'} ${evtBot.name} (${evtBot.memory_tag})`);
      }

      // Handle immediate synchronous response if backend didn't stream
      if (!jobId && (res.reply || res.response || res.text)) {
        assistantMsg.text = res.reply || res.response || res.text;
        assistantMsg.streaming = false;
        saveChatHistory();
        syncActiveThread();
        updateStreamingNode(assistantMsg);
        setStreamingUi(false);
        handleAssistantCompletion(assistantMsg, false);
        return;
      }

      if (!jobId) throw new Error('Backend did not return a job_id');
      attachToJobStream(jobId, assistantMsg, trimmed);
      recoverOrPollActiveJobs(false);
    } catch (err) {
      assistantMsg.text = `**Request failed:** ${err.message}`;
      assistantMsg.streaming = false;
      saveChatHistory();
      syncActiveThread();
      updateStreamingNode(assistantMsg);
      setStreamingUi(false);
    }
  }

  // --------------------------------------------------------------------------
  // 02 · CONVOS (Chronicle Vault Live)
  // --------------------------------------------------------------------------

  async function loadConvos() {
    const params = new URLSearchParams();
    if (state.convoSearch.trim()) params.set('q', state.convoSearch.trim());
    if (state.convoFamily !== 'all') params.set('family', state.convoFamily);

    try {
      const [convosData, continuityData] = await Promise.all([
        apiJson(`/api/convos${params.toString() ? `?${params}` : ''}`),
        apiJson('/api/continuity').catch(() => null)
      ]);

      const convos = Array.isArray(convosData)
        ? convosData
        : (convosData.conversations || convosData.convos || convosData.items || convosData.sessions || []);
      const continuity = Array.isArray(continuityData)
        ? continuityData
        : (continuityData?.open_items || continuityData?.items || continuityData?.continuity || convosData.continuity || []);

      state.convos = convos;
      state.continuity = continuity.filter((c) => !c.resolved && c.status !== 'resolved');
      renderContinuity();
      renderConvosList();
    } catch (err) {
      $('#convos-list').innerHTML = `<div class="empty-inline">Failed to load Chronicle Vault: ${escapeHtml(err.message)}</div>`;
    }
  }

  function renderContinuity() {
    const list = $('#continuity-list');
    const count = $('#continuity-count');
    if (count) count.textContent = String(state.continuity.length);
    if (!list) return;

    if (!state.continuity.length) {
      list.innerHTML = '<div class="empty-inline">All continuity items resolved.</div>';
      return;
    }

    list.innerHTML = state.continuity.map((item) => {
      const id = item.id || item.item_id || item.key || '';
      const text = item.title || item.summary || item.text || item.description || 'Open continuity item';
      const meta = [item.repo || item.topic, item.family].filter(Boolean).join(' · ');
      return `
        <div class="continuity-card">
          <div class="continuity-text">
            <div>${escapeHtml(text)}</div>
            ${meta ? `<div class="continuity-meta">${escapeHtml(meta)}</div>` : ''}
          </div>
          <div class="continuity-actions">
            <button class="ghost-btn ghost-btn--sm" type="button" data-ask-continuity="${escapeHtml(text)}" data-ask-family="${escapeHtml(item.family || '')}">Ask Agent</button>
            <button class="ghost-btn ghost-btn--sm" type="button" data-resolve-continuity="${escapeHtml(id)}">Mark Resolved</button>
          </div>
        </div>
      `;
    }).join('');
  }

  function renderConvosList() {
    const list = $('#convos-list');
    const count = $('#convos-count');
    if (count) count.textContent = String(state.convos.length);
    if (!list) return;

    if (!state.convos.length) {
      list.innerHTML = '<div class="empty-inline">No matching conversations found.</div>';
      return;
    }

    list.innerHTML = state.convos.map((c) => {
      const id = c.id || c.session_id || c.conversation_id;
      const family = (c.family || c.engine || c.source || 'hermes').toLowerCase();
      const title = c.title || c.summary || c.first_message || id;
      const preview = c.preview || c.snippet || c.last_message || '';
      const time = formatTime(c.updated_at || c.created_at || c.timestamp);
      const selected = state.selectedConvo && (state.selectedConvo.id === id);
      return `
        <button class="list-card ${selected ? 'is-selected' : ''}" type="button" data-convo-id="${escapeHtml(id)}">
          <div class="list-card-top">
            <span class="list-card-title">${escapeHtml(title)}</span>
            <span class="count-pill">${escapeHtml(family.toUpperCase())}</span>
          </div>
          ${preview ? `<div class="list-card-sub">${escapeHtml(preview)}</div>` : ''}
          ${time ? `<div class="daemon-meta">${escapeHtml(time)}</div>` : ''}
        </button>
      `;
    }).join('');
  }

  async function openConvoDetail(id) {
    const pane = $('#convo-detail-pane');
    const body = $('#convo-thread-body');
    const resumeBtn = $('#resume-in-chat-btn');
    if (pane) pane.classList.add('is-mobile-open');
    if (body) body.innerHTML = '<div class="empty-inline">Loading transcript…</div>';

    try {
      const data = await apiJson(`/api/convos/${encodeURIComponent(id)}`);
      const convo = data.convo || data.session || data;
      const messages = data.messages || convo.messages || data.turns || [];
      const listMatch = state.convos.find((c) => (c.id || c.session_id || c.conversation_id) === id);
      const inferredFamily = String(id).startsWith('agy:') ? 'agy' : (String(id).startsWith('cove:') ? 'cove' : 'hermes');
      const family = (convo.family || convo.engine || listMatch?.family || listMatch?.engine || inferredFamily).toLowerCase();
      state.selectedConvo = { id, family, title: convo.title || listMatch?.title || id, session_id: convo.session_id || id };

      $('#convo-detail-meta').textContent = `${family.toUpperCase()} · ${state.selectedConvo.session_id}`;
      $('#convo-detail-title').textContent = state.selectedConvo.title;
      if (resumeBtn) resumeBtn.classList.remove('is-hidden');
      $('#resume-in-agy-btn')?.classList.remove('is-hidden');
      $('#convo-promote-bot-btn')?.classList.remove('is-hidden');

      renderConvosList();

      if (!messages.length) {
        body.innerHTML = '<div class="empty-inline">No transcript turns recorded for this session.</div>';
        return;
      }

      body.innerHTML = messages.map((m) => {
        const role = (m.role || m.sender || 'assistant').toLowerCase();
        const content = m.content || m.text || m.message || '';
        return `
          <div class="thread-msg ${role === 'user' ? 'thread-msg--user' : ''}">
            <div class="thread-role">${escapeHtml(role)}</div>
            <div>${renderMarkdownLite(content)}</div>
          </div>
        `;
      }).join('');
    } catch (err) {
      if (body) body.innerHTML = `<div class="empty-inline">Error loading thread: ${escapeHtml(err.message)}</div>`;
    }
  }

  async function resolveContinuityItem(id) {
    try {
      await apiJson('/api/continuity/resolve', { method: 'POST', body: { id } });
      state.continuity = state.continuity.filter((c) => (c.id || c.item_id || c.key) !== id);
      renderContinuity();
      toast('Continuity item marked resolved');
    } catch (err) {
      toast(`Resolve failed: ${err.message}`);
    }
  }

  // --------------------------------------------------------------------------
  // 03 · SOCIAL (Instagram, YouTube, X Teach-by-Recording Studio)
  // --------------------------------------------------------------------------

  async function loadSocial() {
    try {
      const [profilesData, playbooksData, runsData, scheduleData] = await Promise.all([
        apiJson('/api/social/profiles').catch(() => null),
        apiJson('/api/social/playbooks').catch(() => null),
        apiJson('/api/social/runs').catch(() => null),
        apiJson('/api/social/schedule').catch(() => null)
      ]);

      let rawProfiles = [];
      if (Array.isArray(profilesData)) {
        rawProfiles = profilesData;
      } else if (Array.isArray(profilesData?.profiles)) {
        rawProfiles = profilesData.profiles;
      } else if (profilesData?.profiles && typeof profilesData.profiles === 'object') {
        rawProfiles = Object.entries(profilesData.profiles).map(([key, val]) => ({
          platform: key,
          ...(typeof val === 'object' && val ? val : {})
        }));
      } else if (Array.isArray(profilesData?.platforms)) {
        rawProfiles = profilesData.platforms;
      }

      state.socialProfiles = rawProfiles.length ? rawProfiles : [
        { platform: 'instagram', name: 'Instagram', logged_in: false },
        { platform: 'youtube', name: 'YouTube', logged_in: false },
        { platform: 'x', name: 'X', logged_in: false }
      ];

      state.xConnector = profilesData?.x_connector || null;
      renderXConnectorStatus();

      state.playbooks = Array.isArray(playbooksData)
        ? playbooksData
        : (playbooksData?.playbooks || playbooksData?.items || []);

      state.socialRuns = Array.isArray(runsData)
        ? runsData
        : (runsData?.runs || runsData?.items || []);

      state.scheduledPosts = normalizeScheduledPosts(scheduleData);

      renderSocialProfiles();
      renderPlaybooksList();
      renderScheduledQueue();
      renderSocialRuns();
    } catch (err) {
      toast(`Social load error: ${err.message}`);
    }
  }

  function normalizeScheduledPosts(data) {
    if (!data || typeof data === 'string') return [];
    if (Array.isArray(data)) return data;
    return data.scheduled || data.schedules || data.jobs || data.queue || data.items || [];
  }

  async function loadScheduledQueue() {
    try {
      const data = await apiJson('/api/social/schedule');
      state.scheduledPosts = normalizeScheduledPosts(data);
    } catch {
      state.scheduledPosts = [];
    }
    renderScheduledQueue();
  }

  function renderScheduledQueue() {
    const list = $('#social-schedule-list');
    const count = $('#social-schedule-count');
    const items = state.scheduledPosts || [];
    if (count) count.textContent = String(items.length);
    if (!list) return;

    if (!items.length) {
      list.innerHTML = '<div class="empty-inline">No upcoming scheduled posts. Pick a playbook and set a time to queue one.</div>';
      return;
    }

    list.innerHTML = items.map((item) => {
      const id = item.id || item.job_id || item.schedule_id || '';
      const name = item.playbook_name || item.name || item.slug || item.playbook_slug || 'Scheduled Playbook';
      const platform = (item.platform || 'WEB').toUpperCase();
      const when = formatTime(item.run_at || item.scheduled_at || item.scheduled_for || item.time);
      const st = String(item.status || 'scheduled').toLowerCase();
      const pillClass = ['completed', 'done', 'success', 'sent'].includes(st)
        ? 'is-ok'
        : (['failed', 'error', 'cancelled', 'canceled'].includes(st) ? 'is-err' : 'is-warn');
      const caption = item.caption || item.params?.caption || item.vars?.caption || item.title || item.params?.title || '';
      const cancellable = id && !['completed', 'done', 'cancelled', 'canceled'].includes(st);
      return `
        <article class="schedule-item">
          <div class="schedule-item-top">
            <div class="head-inline">
              <strong class="list-card-title">${escapeHtml(name)}</strong>
              <span class="count-pill">${escapeHtml(platform)}</span>
            </div>
            <div class="head-inline">
              <span class="status-pill ${pillClass}">${escapeHtml(st.toUpperCase())}</span>
              ${cancellable ? `<button class="ghost-btn ghost-btn--sm" type="button" data-cancel-schedule="${escapeHtml(id)}">Cancel</button>` : ''}
            </div>
          </div>
          <div class="schedule-item-meta">Scheduled: ${escapeHtml(when || 'Pending')}${id ? ` · ${escapeHtml(id)}` : ''}</div>
          ${caption ? `<div class="schedule-item-caption">${escapeHtml(caption)}</div>` : ''}
        </article>
      `;
    }).join('');
  }

  function defaultScheduleInputValue() {
    const dt = new Date(Date.now() + 60 * 60 * 1000);
    const pad = (n) => String(n).padStart(2, '0');
    return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}T${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
  }

  async function scheduleSelectedPlaybook() {
    if (!state.selectedPlaybook) {
      toast('Select a playbook to schedule');
      return;
    }
    const atInput = $('#pb-schedule-at');
    const rawWhen = (atInput?.value || '').trim();
    if (!rawWhen) {
      toast('Choose a date & time to schedule');
      atInput?.focus();
      return;
    }
    const parsedDate = new Date(rawWhen);
    if (Number.isNaN(parsedDate.getTime())) {
      toast('Invalid schedule date/time');
      return;
    }

    const pb = state.selectedPlaybook;
    const slug = pb.slug;
    const params = {
      title: $('#pb-param-title').value.trim(),
      caption: $('#pb-param-caption').value.trim(),
      media_path: state.playbookMediaPath || undefined
    };
    $$('.pb-extra-input').forEach((inp) => {
      if (inp.dataset.paramName) params[inp.dataset.paramName] = inp.value.trim();
    });

    const isoTime = parsedDate.toISOString();
    const btn = $('#pb-schedule-btn');
    if (btn) btn.disabled = true;
    try {
      await apiJson('/api/social/schedule', {
        method: 'POST',
        body: {
          slug,
          playbook_slug: slug,
          playbook_name: pb.name || slug,
          platform: pb.platform || 'x',
          run_at: isoTime,
          scheduled_at: isoTime,
          scheduled_for: isoTime,
          params,
          vars: params,
          ...params
        }
      });
      toast(`Scheduled "${pb.name || slug}" for ${formatTime(isoTime)}`);
      await loadScheduledQueue();
    } catch (err) {
      toast(`Schedule failed: ${err.message}`);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function cancelScheduledPost(id) {
    if (!id) return;
    try {
      await apiJson(`/api/social/schedule/${encodeURIComponent(id)}`, { method: 'DELETE' });
      state.scheduledPosts = state.scheduledPosts.filter((item) => (item.id || item.job_id || item.schedule_id) !== id);
      renderScheduledQueue();
      toast('Scheduled post cancelled');
    } catch (err) {
      toast(`Cancel failed: ${err.message}`);
    }
  }

  async function loadSocialRuns() {
    try {
      const runsData = await apiJson('/api/social/runs');
      state.socialRuns = Array.isArray(runsData)
        ? runsData
        : (runsData?.runs || runsData?.items || []);
      renderSocialRuns();
    } catch {
      // Ignore transient polling errors
    }
  }

  function renderXConnectorStatus() {
    const pill = $('#x-connector-pill');
    const datalist = $('#x-connected-handles');
    const accountEl = $('#x-direct-account');
    const xc = state.xConnector;

    if (datalist && Array.isArray(xc?.connected_accounts)) {
      datalist.innerHTML = xc.connected_accounts
        .map((a) => (typeof a === 'string' ? a : a?.handle))
        .filter(Boolean)
        .map((h) => `<option value="@${escapeHtml(String(h).replace(/^@/, ''))}"></option>`)
        .join('');
      if (accountEl && !accountEl.value.trim() && xc.connected_accounts.length) {
        const first = xc.connected_accounts[0];
        const firstHandle = typeof first === 'string' ? first : first?.handle;
        if (firstHandle) accountEl.value = `@${String(firstHandle).replace(/^@/, '')}`;
      }
    }

    if (!pill) return;
    if (!xc) {
      pill.textContent = 'STANDBY';
      pill.className = 'status-pill is-warn';
      return;
    }
    if (xc.online) {
      const count = Number(xc.connected_count || 0);
      pill.textContent = count > 0 ? `ONLINE · ${count} ACCT${count === 1 ? '' : 'S'}` : 'ONLINE';
      pill.className = 'status-pill is-ok';
    } else {
      pill.textContent = 'OFFLINE';
      pill.className = 'status-pill is-err';
    }
  }

  function renderSocialRuns() {
    const list = $('#social-runs-list');
    const count = $('#social-runs-count');
    if (count) count.textContent = String(state.socialRuns.length);
    if (!list) return;

    if (!state.socialRuns.length) {
      list.innerHTML = '<div class="empty-inline">No recent playbook runs recorded yet.</div>';
      return;
    }

    list.innerHTML = state.socialRuns.slice(0, 15).map((r) => {
      const st = String(r.status || 'unknown').toLowerCase();
      const pillClass = ['completed', 'done', 'success'].includes(st)
        ? 'is-ok'
        : (['failed', 'error'].includes(st) ? 'is-err' : 'is-warn');
      const total = r.total_steps ?? (Array.isArray(r.steps_log) ? r.steps_log.length : 0);
      const done = r.completed_steps ?? total;
      const shotUrl = r.screenshot_url || (r.screenshot_filename ? `/screenshots/${encodeURIComponent(r.screenshot_filename)}` : '');
      const started = formatTime(r.started_at || r.finished_at);
      return `
        <article class="run-history-item">
          <div class="run-history-top">
            <div class="head-inline">
              <strong class="list-card-title">${escapeHtml(r.playbook_name || r.slug || r.run_id || 'Run')}</strong>
              <span class="count-pill">${escapeHtml((r.platform || 'WEB').toUpperCase())}</span>
            </div>
            <div class="head-inline">
              <span class="count-pill">${done}/${total} steps</span>
              <span class="status-pill ${pillClass}">${escapeHtml(st.toUpperCase())}</span>
            </div>
          </div>
          <div class="run-history-meta">${escapeHtml(r.run_id || '')}${started ? ` · ${escapeHtml(started)}` : ''}${r.error ? ` · ${escapeHtml(r.error)}` : ''}</div>
          ${shotUrl ? `
            <details class="run-shot-details">
              <summary>View Confirmation Screenshot</summary>
              <img src="${escapeHtml(shotUrl)}" alt="Confirmation screenshot for ${escapeHtml(r.playbook_name || r.slug || 'run')}" loading="lazy">
            </details>
          ` : ''}
        </article>
      `;
    }).join('');
  }

  function renderSocialProfiles() {
    const grid = $('#social-platforms-grid');
    if (!grid) return;

    grid.innerHTML = state.socialProfiles.map((p) => {
      const slug = (p.platform || p.id || p.slug || p.name || '').toLowerCase();
      const name = p.name || p.label || (slug === 'x' ? 'X' : slug.charAt(0).toUpperCase() + slug.slice(1));
      const authed = Boolean(p.logged_in || p.authenticated || p.status === 'ready' || p.status === 'logged_in');
      const statusText = p.status || (authed ? 'SESSION READY' : 'LOGIN NEEDED');
      return `
        <article class="platform-card">
          <div class="platform-top">
            <div class="platform-name">${escapeHtml(name)}</div>
            <span class="status-pill ${authed ? 'is-ok' : 'is-warn'}">${escapeHtml(String(statusText).toUpperCase())}</span>
          </div>
          <div class="platform-actions">
            <button class="ghost-btn" type="button" data-social-login="${escapeHtml(slug)}">Open Login Browser</button>
            <button class="btn-primary" type="button" data-social-record="${escapeHtml(slug)}">● Record New Flow</button>
          </div>
        </article>
      `;
    }).join('');
  }

  function renderPlaybooksList() {
    const list = $('#playbooks-list');
    const count = $('#playbooks-count');
    if (count) count.textContent = String(state.playbooks.length);
    if (!list) return;

    if (!state.playbooks.length) {
      list.innerHTML = '<div class="empty-inline">No playbooks recorded yet. Click ● Record New Flow on any platform above.</div>';
      return;
    }

    list.innerHTML = state.playbooks.map((pb) => {
      const slug = pb.slug || pb.id || pb.name;
      const selected = state.selectedPlaybook && (state.selectedPlaybook.slug === slug);
      const stepCount = Array.isArray(pb.steps) ? pb.steps.length : (pb.step_count || 0);
      return `
        <button class="list-card ${selected ? 'is-selected' : ''}" type="button" data-playbook-slug="${escapeHtml(slug)}">
          <div class="list-card-top">
            <span class="list-card-title">${escapeHtml(pb.name || slug)}</span>
            <span class="count-pill">${escapeHtml((pb.platform || 'WEB').toUpperCase())}</span>
          </div>
          <div class="daemon-meta">${stepCount} steps · ${escapeHtml(slug)}</div>
        </button>
      `;
    }).join('');
  }

  const STEP_ACTIONS = ['goto', 'click', 'fill', 'upload', 'press', 'wait'];

  function setPlaybookDirty(dirty) {
    state.playbookDirty = Boolean(dirty);
    $('#pb-dirty-pill')?.classList.toggle('is-hidden', !state.playbookDirty);
  }

  function normalizeStepForEdit(s) {
    const action = STEP_ACTIONS.includes(String(s?.action || '').toLowerCase())
      ? String(s.action).toLowerCase()
      : 'click';
    return {
      ...s,
      action,
      selector: action === 'goto' ? (s.url || s.selector || '') : (s.selector || ''),
      value: action === 'press'
        ? (s.key ?? s.value ?? 'Enter')
        : (action === 'wait' ? String(s.ms ?? s.value ?? 1000) : (s.value ?? s.file_path ?? '')),
      optional: Boolean(s?.optional)
    };
  }

  function renderStepEditor() {
    const list = $('#pb-steps-list');
    const count = $('#pb-steps-count');
    const steps = state.editingSteps || [];
    if (count) count.textContent = String(steps.length);
    if (!list) return;

    if (!steps.length) {
      list.innerHTML = '<div class="empty-inline">No steps yet. Tap <strong>+ Add Step</strong> to build a workflow.</div>';
      return;
    }

    list.innerHTML = steps.map((s, idx) => {
      const action = s.action || 'click';
      const selPlaceholder = action === 'goto'
        ? 'Target URL (e.g. https://x.com/compose/post)'
        : (action === 'wait' ? 'Optional label' : 'CSS / Playwright selector');
      const valPlaceholder = action === 'fill'
        ? 'Value or {{caption}} / {{title}}'
        : (action === 'upload'
          ? '{{media_path}}'
          : (action === 'press'
            ? 'Key (e.g. Enter, Control+Enter)'
            : (action === 'wait' ? 'Duration in ms (e.g. 1200)' : 'Optional value')));
      const hideVal = action === 'goto' || action === 'click';
      const optionsHtml = STEP_ACTIONS.map((a) =>
        `<option value="${a}" ${action === a ? 'selected' : ''}>${a.toUpperCase()}</option>`
      ).join('');

      return `
        <div class="step-editor-card" data-step-index="${idx}">
          <div class="step-editor-top">
            <span class="step-index-badge">STEP ${String(idx + 1).padStart(2, '0')}</span>
            <div class="step-editor-actions">
              <button class="step-btn" type="button" data-step-move="-1" ${idx === 0 ? 'disabled' : ''} aria-label="Move step up" title="Move up">↑</button>
              <button class="step-btn" type="button" data-step-move="1" ${idx === steps.length - 1 ? 'disabled' : ''} aria-label="Move step down" title="Move down">↓</button>
              <button class="step-btn step-btn--danger" type="button" data-step-delete aria-label="Delete step" title="Delete step">×</button>
            </div>
          </div>
          <div class="step-editor-row">
            <select class="select-control step-select" data-step-field="action" aria-label="Step action">${optionsHtml}</select>
            <label class="toggle-check">
              <input type="checkbox" data-step-field="optional" ${s.optional ? 'checked' : ''}>
              <span>Optional</span>
            </label>
          </div>
          <div class="step-editor-fields">
            <input type="text" class="text-input text-input--sm" data-step-field="selector" value="${escapeHtml(s.selector || '')}" placeholder="${escapeHtml(selPlaceholder)}" aria-label="Step selector or URL">
            ${hideVal ? '' : `<input type="text" class="text-input text-input--sm" data-step-field="value" value="${escapeHtml(s.value ?? '')}" placeholder="${escapeHtml(valPlaceholder)}" aria-label="Step value">`}
          </div>
        </div>
      `;
    }).join('');
  }

  async function saveSelectedPlaybook() {
    if (!state.selectedPlaybook) return;
    const pb = state.selectedPlaybook;
    const cleanedSteps = state.editingSteps.map((s) => {
      const action = s.action || 'click';
      const out = { action };
      if (s.optional) out.optional = true;
      if (s.label) out.label = s.label;
      if (s.contenteditable) out.contenteditable = true;

      if (action === 'goto') {
        out.url = String(s.selector || '').trim();
      } else if (action === 'wait') {
        const ms = parseInt(String(s.value || '1000'), 10);
        out.ms = Number.isFinite(ms) && ms > 0 ? ms : 1000;
        if (s.selector) out.label = String(s.selector).trim();
      } else if (action === 'press') {
        out.key = String(s.value || 'Enter').trim() || 'Enter';
        if (s.selector) out.selector = String(s.selector).trim();
      } else if (action === 'upload') {
        out.selector = String(s.selector || 'input[type="file"]').trim();
        out.value = String(s.value || '{{media_path}}').trim();
      } else if (action === 'fill') {
        out.selector = String(s.selector || '').trim();
        out.value = String(s.value ?? '');
      } else {
        out.selector = String(s.selector || '').trim();
      }
      return out;
    });

    const saveBtn = $('#pb-save-btn');
    if (saveBtn) saveBtn.disabled = true;
    try {
      const res = await apiJson('/api/social/playbooks', {
        method: 'POST',
        body: {
          slug: pb.slug,
          name: pb.name || pb.slug,
          platform: pb.platform || 'x',
          description: pb.description || '',
          steps: cleanedSteps
        }
      });
      const updated = res.playbook || { ...pb, steps: cleanedSteps };
      state.selectedPlaybook = { ...updated, slug: updated.slug || pb.slug };
      state.playbooks = state.playbooks.map((item) =>
        (item.slug || item.id || item.name) === pb.slug ? state.selectedPlaybook : item
      );
      state.editingSteps = (state.selectedPlaybook.steps || []).map(normalizeStepForEdit);
      setPlaybookDirty(false);
      renderPlaybooksList();
      renderStepEditor();
      toast(`Saved playbook "${state.selectedPlaybook.name || pb.slug}"`);
    } catch (err) {
      toast(`Save failed: ${err.message}`);
    } finally {
      if (saveBtn) saveBtn.disabled = false;
    }
  }

  async function submitDirectXPost() {
    const textEl = $('#x-direct-text');
    const accountEl = $('#x-direct-account');
    const dryRunEl = $('#x-direct-dry-run');
    const btn = $('#x-direct-submit-btn');
    const resultEl = $('#x-direct-result');

    const text = (textEl?.value || '').trim();
    if (!text) {
      toast('Enter post text before dispatching');
      textEl?.focus();
      return;
    }

    const dryRun = Boolean(dryRunEl?.checked);
    const defaultConnected = state.xConnector?.connected_accounts?.[0];
    const fallbackHandle = typeof defaultConnected === 'string' ? defaultConnected : (defaultConnected?.handle || '');
    const rawHandle = (accountEl?.value || '').trim() || fallbackHandle;
    const handle = rawHandle.replace(/^@/, '').trim();
    if (btn) btn.disabled = true;
    if (resultEl) {
      resultEl.className = 'inline-result';
      resultEl.textContent = dryRun ? 'Running dry-run preview…' : 'Posting to X…';
    }

    try {
      const res = await apiJson('/api/social/x-direct', {
        method: 'POST',
        body: {
          text,
          handle: handle || undefined,
          account: handle || undefined,
          dry_run: dryRun
        }
      });
      if (resultEl) {
        resultEl.className = 'inline-result is-ok';
        const summary = res.message || (dryRun ? 'Dry-run preview validated.' : 'Posted to X.');
        resultEl.innerHTML = `<strong>${escapeHtml(summary)}</strong><pre>${escapeHtml(JSON.stringify(res, null, 2))}</pre>`;
      }
      toast(dryRun ? 'X dry-run preview ready' : 'Posted to X');
    } catch (err) {
      if (resultEl) {
        resultEl.className = 'inline-result is-err';
        resultEl.textContent = `X Direct dispatch failed: ${err.message}`;
      }
      toast(`X dispatch failed: ${err.message}`);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function selectPlaybook(slug) {
    const pb = state.playbooks.find((p) => (p.slug || p.id || p.name) === slug);
    if (!pb) return;
    state.selectedPlaybook = { ...pb, slug };
    state.playbookMediaPath = '';
    state.editingSteps = (Array.isArray(pb.steps) ? pb.steps : []).map(normalizeStepForEdit);
    setPlaybookDirty(false);
    renderPlaybooksList();

    $('#playbook-empty-state')?.classList.add('is-hidden');
    $('#playbook-workspace')?.classList.remove('is-hidden');
    $('#pb-platform-badge').textContent = `${(pb.platform || 'SOCIAL').toUpperCase()} · ${slug}`;
    $('#pb-title').textContent = pb.name || slug;
    $('#pb-media-status').textContent = 'No file attached';
    const schedInput = $('#pb-schedule-at');
    if (schedInput && !schedInput.value) schedInput.value = defaultScheduleInputValue();

    renderStepEditor();

    // Render any extra parameters beyond title/caption/media
    const extraWrap = $('#pb-extra-params');
    const extras = (pb.variables || pb.params || pb.parameters || []).filter((k) => {
      const name = typeof k === 'string' ? k : k.name;
      return name && !['title', 'caption', 'media', 'media_path', 'file'].includes(name.toLowerCase());
    });
    extraWrap.innerHTML = extras.map((k) => {
      const name = typeof k === 'string' ? k : k.name;
      return `
        <label class="field-label">
          <span>${escapeHtml(name)}</span>
          <input type="text" class="text-input pb-extra-input" data-param-name="${escapeHtml(name)}" placeholder="Enter ${escapeHtml(name)}…">
        </label>
      `;
    }).join('');
  }

  async function startSocialLogin(platform) {
    try {
      toast(`Opening ${platform} login browser…`);
      await apiJson('/api/social/login', { method: 'POST', body: { platform } });
      toast(`${platform} login browser launched`);
    } catch (err) {
      toast(`Login launch failed: ${err.message}`);
    }
  }

  async function startSocialRecording(platform) {
    try {
      const res = await apiJson('/api/social/record/start', { method: 'POST', body: { platform } });
      state.recording = { platform, id: res.session_id || res.recording_id || res.id || null };
      $('#rec-platform-label').textContent = platform.toUpperCase();
      $('#rec-name-input').value = `${platform}-flow-${new Date().toISOString().slice(5, 10)}`;
      $('#recording-banner')?.classList.remove('is-hidden');
      toast(`Recording started on ${platform}`);
    } catch (err) {
      toast(`Record start failed: ${err.message}`);
    }
  }

  async function stopSocialRecording() {
    if (!state.recording) return;
    const name = $('#rec-name-input').value.trim() || `${state.recording.platform}-flow`;
    try {
      await apiJson('/api/social/record/stop', {
        method: 'POST',
        body: {
          platform: state.recording.platform,
          recording_id: state.recording.id,
          name
        }
      });
      state.recording = null;
      $('#recording-banner')?.classList.add('is-hidden');
      toast(`Saved playbook "${name}"`);
      await loadSocial();
    } catch (err) {
      toast(`Stop recording failed: ${err.message}`);
    }
  }

  async function runSelectedPlaybook() {
    if (!state.selectedPlaybook) return;
    const slug = state.selectedPlaybook.slug;
    const params = {
      title: $('#pb-param-title').value.trim(),
      caption: $('#pb-param-caption').value.trim(),
      media_path: state.playbookMediaPath || undefined
    };
    $$('.pb-extra-input').forEach((inp) => {
      if (inp.dataset.paramName) params[inp.dataset.paramName] = inp.value.trim();
    });

    const panel = $('#pb-run-panel');
    const statusPill = $('#pb-run-status');
    const stepsWrap = $('#pb-run-steps');
    const shotWrap = $('#pb-run-screenshot-wrap');
    panel?.classList.remove('is-hidden');
    shotWrap?.classList.add('is-hidden');
    statusPill.textContent = 'STARTING';
    statusPill.className = 'status-pill is-warn';
    stepsWrap.innerHTML = '<div class="empty-inline">Dispatching playbook run…</div>';

    try {
      const res = await apiJson(`/api/social/playbooks/${encodeURIComponent(slug)}/run`, {
        method: 'POST',
        body: { ...params, params }
      });
      const runId = res.run_id || res.runId || res.id;
      if (!runId) {
        renderRunStatus(res);
        return;
      }
      state.activeRunId = runId;
      pollPlaybookRun(runId);
    } catch (err) {
      statusPill.textContent = 'FAILED';
      statusPill.className = 'status-pill is-err';
      stepsWrap.innerHTML = `<div class="empty-inline">${escapeHtml(err.message)}</div>`;
    }
  }

  function pollPlaybookRun(runId) {
    if (state.runPollTimer) clearInterval(state.runPollTimer);
    const tick = async () => {
      try {
        const data = await apiJson(`/api/social/runs/${encodeURIComponent(runId)}`);
        renderRunStatus(data);
        const runObj = data.run || data;
        const st = String(runObj.status || '').toLowerCase();
        if (['completed', 'done', 'success', 'failed', 'error', 'cancelled'].includes(st)) {
          clearInterval(state.runPollTimer);
          state.runPollTimer = null;
          loadSocialRuns();
        }
      } catch (err) {
        clearInterval(state.runPollTimer);
        state.runPollTimer = null;
      }
    };
    tick();
    state.runPollTimer = setInterval(tick, 1200);
  }

  function renderRunStatus(data) {
    const run = data?.run || data || {};
    const statusPill = $('#pb-run-status');
    const stepsWrap = $('#pb-run-steps');
    const shotWrap = $('#pb-run-screenshot-wrap');
    const shotImg = $('#pb-run-screenshot');

    const st = String(run.status || 'running').toLowerCase();
    statusPill.textContent = st.toUpperCase();
    statusPill.className = `status-pill ${['completed', 'done', 'success'].includes(st) ? 'is-ok' : (['failed', 'error'].includes(st) ? 'is-err' : 'is-warn')}`;

    const steps = run.steps_log || run.steps || run.progress || run.logs || [];
    if (steps.length) {
      stepsWrap.innerHTML = steps.map((s, i) => {
        const label = typeof s === 'string' ? s : (s.label || s.action || s.message || `Step ${i + 1}`);
        const detail = typeof s === 'string' ? '' : (s.detail || s.error || '');
        const stepStatus = typeof s === 'string' ? '' : (s.status || '');
        return `
          <div class="run-step-row">
            <span>${i + 1}. ${escapeHtml(label)}${detail ? ` — ${escapeHtml(detail)}` : ''}</span>
            ${stepStatus ? `<span class="count-pill">${escapeHtml(stepStatus)}</span>` : ''}
          </div>
        `;
      }).join('');
    }

    const shotUrl = run.screenshot_url
      || (run.screenshot_filename ? `/screenshots/${encodeURIComponent(run.screenshot_filename)}` : '')
      || run.screenshot
      || run.confirmation_screenshot;
    if (shotUrl && shotImg && shotWrap) {
      shotImg.src = shotUrl;
      shotWrap.classList.remove('is-hidden');
    }
  }

  // --------------------------------------------------------------------------
  // 04 · COVE (Netlify Cove Agent)
  // --------------------------------------------------------------------------

  async function loadCove() {
    const statusPromise = apiJson('/api/cove/status?sites=0')
      .then((statusData) => {
        const online = statusData.ok || statusData.online || statusData.status === 'ok' || statusData.status === 'online';
        $('#cove-engine-state').textContent = online ? 'ONLINE' : String(statusData.status || 'STANDBY').toUpperCase();
        $('#cove-kb-count').textContent = String(statusData.knowledge?.doc_count ?? statusData.kb_docs ?? statusData.documents ?? statusData.indexed ?? 'Ready');
      })
      .catch(() => {
        $('#cove-engine-state').textContent = 'OFFLINE';
      });

    const sitesPromise = apiJson('/api/cove/sites')
      .then((sitesData) => {
        const sites = Array.isArray(sitesData) ? sitesData : (sitesData.sites || sitesData.items || []);
        state.coveSites = sites;
        $('#cove-sites-count').textContent = String(sites.length);

        const list = $('#cove-sites-list');
        if (!sites.length) {
          list.innerHTML = '<div class="empty-inline">No Netlify sites returned by Cove.</div>';
          return;
        }

        list.innerHTML = sites.map((s) => {
          const name = s.name || s.subdomain || s.id;
          const url = s.ssl_url || s.url || (s.custom_domain ? `https://${s.custom_domain}` : '');
          return `
            <div class="site-card">
              <div class="site-info">
                <div class="site-name">${escapeHtml(name)}</div>
                ${url ? `<a class="site-url" href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(url)}</a>` : ''}
              </div>
              <div class="site-card-actions">
                ${url ? `<button class="ghost-btn ghost-btn--sm" type="button" data-ping-cove-url="${escapeHtml(url)}">Ping</button>` : ''}
                <button class="ghost-btn ghost-btn--sm" type="button" data-ask-cove-site="${escapeHtml(name)}">Ask</button>
              </div>
            </div>
          `;
        }).join('');
      })
      .catch((err) => {
        $('#cove-sites-count').textContent = '0';
        const list = $('#cove-sites-list');
        if (list) list.innerHTML = `<div class="empty-inline">Sites unavailable: ${escapeHtml(err.message)}</div>`;
      });

    await Promise.allSettled([statusPromise, sitesPromise]);
  }

  async function searchCoveKb(query) {
    const q = query.trim();
    const out = $('#cove-search-results');
    if (!q) return;
    out.innerHTML = '<div class="empty-inline">Searching Cove Knowledge Base…</div>';
    try {
      const data = await apiJson(`/api/cove/search?q=${encodeURIComponent(q)}`);
      const results = Array.isArray(data) ? data : (data.results || data.hits || data.items || []);
      if (!results.length) {
        out.innerHTML = `<div class="empty-inline">No KB matches for "${escapeHtml(q)}".</div>`;
        return;
      }
      out.innerHTML = results.map((r) => `
        <article class="list-card">
          <div class="list-card-top">
            <span class="list-card-title">${escapeHtml(r.title || r.path || r.id || 'Document')}</span>
            ${r.score != null ? `<span class="count-pill">${Number(r.score).toFixed(2)}</span>` : ''}
          </div>
          <div class="list-card-sub">${escapeHtml(r.snippet || r.content || r.summary || '')}</div>
        </article>
      `).join('');
    } catch (err) {
      out.innerHTML = `<div class="empty-inline">Search failed: ${escapeHtml(err.message)}</div>`;
    }
  }

  // --------------------------------------------------------------------------
  // 05 · SYSTEM (Phone Pairing, Pure-JS SVG QR, Daemon Fleet, zoth-comfy)
  // --------------------------------------------------------------------------

  async function loadSystemStatus() {
    try {
      const data = await apiJson('/api/system/status');
      const daemons = normalizeDaemons(data);
      const onlineCount = daemons.filter((d) => d.online).length;

      const tailscaleUrl = data.tailscale_url || data.phone_url || DEFAULT_TAILSCALE_URL;
      state.tailscaleUrl = tailscaleUrl;
      $('#tailscale-url-text').textContent = tailscaleUrl;
      $('#open-tailscale-link').href = tailscaleUrl;
      renderQrCode('#tailscale-qr', tailscaleUrl);

      // Update global status dots
      const allGood = onlineCount > 0;
      $('#rail-status-dot')?.classList.toggle('is-ok', allGood);
      $('#mobile-status-dot')?.classList.toggle('is-ok', allGood);
      const railText = $('#rail-status-text');
      if (railText) railText.textContent = `${onlineCount}/${daemons.length} daemons live`;
      try {
        window.ZothNative?.updateWidgetStatus?.(`${onlineCount}/${daemons.length} LIVE`);
      } catch {}
      const fleetPill = $('#fleet-online-pill');
      if (fleetPill) fleetPill.textContent = `${onlineCount}/${daemons.length} ONLINE`;

      // zoth-comfy dedicated status (+ live /api/comfy/status probe) & live host telemetry
      const fallbackComfy = data.zoth_comfy || data.comfy || daemons.find((d) => /comfy/i.test(d.name));
      loadComfyStatus(fallbackComfy);
      loadSystemTelemetry();

      const grid = $('#daemon-grid');
      grid.innerHTML = daemons.length
        ? daemons.map((d) => `
            <div class="daemon-tile">
              <div>
                <div class="daemon-name">${escapeHtml(d.name)}</div>
                <div class="daemon-meta">${escapeHtml(d.meta || (d.port ? `:${d.port}` : ''))}</div>
              </div>
              <span class="status-pill ${d.online ? 'is-ok' : 'is-err'}">${d.online ? 'LIVE' : 'DOWN'}</span>
            </div>
          `).join('')
        : '<div class="empty-inline">No daemon telemetry reported.</div>';

      renderToolsLaunchpad(daemons);
    } catch (err) {
      renderQrCode('#tailscale-qr', state.tailscaleUrl);
      const railText = $('#rail-status-text');
      if (railText) railText.textContent = 'Backend offline';
      $('#rail-status-dot')?.classList.add('is-err');
      $('#mobile-status-dot')?.classList.add('is-err');
      const grid = $('#daemon-grid');
      if (grid) grid.innerHTML = `<div class="empty-inline">Unable to reach /api/system/status (${escapeHtml(err.message)})</div>`;
    }
  }

  async function loadSystemTelemetry() {
    const cpuEl = $('#tel-cpu-temp');
    const cpuSub = $('#tel-cpu-sub');
    const ramEl = $('#tel-ram');
    const ramSub = $('#tel-ram-sub');
    const nvmeEl = $('#tel-nvme');
    const nvmeSub = $('#tel-nvme-sub');
    const gpuEl = $('#tel-gpu');
    const gpuSub = $('#tel-gpu-sub');
    if (!cpuEl) return;

    try {
      const data = await apiJson('/api/system/telemetry');
      if (!data || typeof data !== 'object') {
        throw new Error('Telemetry standby');
      }

      // CPU Temp
      const rawCpu = data.cpu_temp_c ?? data.cpu?.temp_c ?? data.cpu_temp ?? data.thermal?.cpu_c;
      if (rawCpu != null && rawCpu !== '') {
        cpuEl.textContent = typeof rawCpu === 'number' ? `${rawCpu.toFixed(1)}°C` : String(rawCpu);
        const load = data.load_avg ?? data.cpu?.load_1m ?? data.cpu_percent;
        cpuSub.textContent = load != null
          ? (data.cpu_percent != null ? `Load ${data.cpu_percent}%` : `Load ${Array.isArray(load) ? load[0] : load}`)
          : (data.cpu?.label || 'CPU Package');
      } else {
        cpuEl.textContent = '—';
        cpuSub.textContent = 'Sensor standby';
      }

      // RAM Used / Total (supports GB or MB fields)
      const ramObj = data.ram || data.memory || {};
      const ramUsedGb = data.ram_used_gb ?? ramObj.used_gb ?? (ramObj.used_mb != null ? Number(ramObj.used_mb) / 1024 : null);
      const ramTotalGb = data.ram_total_gb ?? ramObj.total_gb ?? (ramObj.total_mb != null ? Number(ramObj.total_mb) / 1024 : null);
      const ramPct = data.ram_percent ?? ramObj.used_pct ?? ramObj.percent;
      if (ramUsedGb != null && ramTotalGb != null) {
        ramEl.textContent = `${Number(ramUsedGb).toFixed(1)} / ${Number(ramTotalGb).toFixed(0)} GB`;
        ramSub.textContent = ramPct != null ? `${Math.round(Number(ramPct))}% utilized` : 'Host memory';
      } else if (data.ram_summary || data.memory_summary) {
        ramEl.textContent = String(data.ram_summary || data.memory_summary);
        ramSub.textContent = 'Host memory';
      } else {
        ramEl.textContent = '—';
        ramSub.textContent = 'Memory standby';
      }

      // NVMe Free
      const nvmeFree = data.nvme_free_gb ?? data.disk?.free_gb ?? data.storage?.free_gb ?? data.nvme?.free_gb ?? data.disk_free_gb;
      const nvmeTotal = data.nvme_total_gb ?? data.disk?.total_gb ?? data.storage?.total_gb ?? data.nvme?.total_gb ?? data.disk_total_gb;
      const nvmePct = data.nvme_used_percent ?? data.disk?.used_pct ?? data.disk?.used_percent ?? data.storage?.used_percent;
      if (nvmeFree != null) {
        nvmeEl.textContent = `${Number(nvmeFree).toFixed(1)} GB`;
        nvmeSub.textContent = nvmeTotal != null
          ? `of ${Number(nvmeTotal).toFixed(0)} GB${nvmePct != null ? ` · ${Math.round(Number(nvmePct))}% used` : ''}`
          : 'Root NVMe free';
      } else if (data.nvme_summary) {
        nvmeEl.textContent = String(data.nvme_summary);
        nvmeSub.textContent = 'Root storage';
      } else {
        nvmeEl.textContent = '—';
        nvmeSub.textContent = 'Storage standby';
      }

      // Quadro P1000 VRAM / Temp (compact GB + temp in subline to prevent mobile truncation)
      const gpuObj = data.gpu || data.nvidia || {};
      const vramUsed = data.gpu_vram_used_mb ?? gpuObj.vram_used_mb ?? gpuObj.memory_used_mb;
      const vramTotal = data.gpu_vram_total_mb ?? gpuObj.vram_total_mb ?? gpuObj.memory_total_mb;
      const gpuTemp = data.gpu_temp_c ?? gpuObj.temp_c ?? gpuObj.temperature_c;
      const gpuName = gpuObj.name || data.gpu_name || 'Quadro P1000';
      if (vramUsed != null || gpuTemp != null) {
        if (vramUsed != null && vramTotal != null) {
          gpuEl.textContent = `${(Number(vramUsed) / 1024).toFixed(1)} / ${(Number(vramTotal) / 1024).toFixed(1)} GB`;
        } else if (vramUsed != null) {
          gpuEl.textContent = `${Math.round(Number(vramUsed))} MB`;
        } else {
          gpuEl.textContent = `${Math.round(Number(gpuTemp))}°C`;
        }
        const tempLabel = gpuTemp != null ? `${Math.round(Number(gpuTemp))}°C` : '';
        gpuSub.textContent = [tempLabel, gpuName].filter(Boolean).join(' · ');
      } else if (data.gpu_summary) {
        gpuEl.textContent = String(data.gpu_summary);
        gpuSub.textContent = gpuName;
      } else {
        gpuEl.textContent = '—';
        gpuSub.textContent = 'GPU telemetry standby';
      }

      const telParts = [];
      if (rawCpu != null && rawCpu !== '') telParts.push(`CPU ${Number(rawCpu).toFixed(0)}°C`);
      if (ramPct != null) telParts.push(`RAM ${Math.round(Number(ramPct))}%`);
      if (gpuTemp != null) telParts.push(`GPU ${Math.round(Number(gpuTemp))}°C`);
      state.lastTelemetryLabel = telParts.join(' · ');
      if (Array.isArray(data.history)) {
        renderTelemetrySparklines(data.history);
      }
      syncOfflineBriefingToNative();
    } catch {
      cpuEl.textContent = '—';
      cpuSub.textContent = 'Telemetry standby';
      ramEl.textContent = '—';
      ramSub.textContent = 'Telemetry standby';
      nvmeEl.textContent = '—';
      nvmeSub.textContent = 'Telemetry standby';
      gpuEl.textContent = '—';
      gpuSub.textContent = 'Telemetry standby';
    }
  }

  async function runQuickMacro(macroId) {
    const pill = $('#macros-status-pill');
    const out = $('#macro-output');
    const buttons = $$('.macro-btn');
    state.activeMacroId = macroId;

    buttons.forEach((b) => {
      b.disabled = true;
      b.classList.toggle('is-active', b.dataset.macroId === macroId);
    });
    if (pill) {
      pill.textContent = 'RUNNING';
      pill.className = 'status-pill is-warn';
    }
    if (out) {
      out.className = 'macro-output';
      out.innerHTML = `<p class="macro-summary">Running <strong>${escapeHtml(macroId)}</strong>…</p>`;
    }

    try {
      const res = await apiJson('/api/macros/run', {
        method: 'POST',
        body: { id: macroId }
      });
      if (pill) {
        pill.textContent = res.ok ? 'OK' : 'WARN';
        pill.className = `status-pill ${res.ok ? 'is-ok' : 'is-warn'}`;
      }
      renderMacroOutput(res);
      toast(`${res.name || macroId} complete (${res.duration_ms ?? 0} ms)`);
    } catch (err) {
      if (pill) {
        pill.textContent = 'ERROR';
        pill.className = 'status-pill is-err';
      }
      if (out) {
        out.className = 'macro-output is-err';
        out.innerHTML = `<p class="macro-summary">Macro failed: ${escapeHtml(err.message)}</p>`;
      }
      toast(`Macro failed: ${err.message}`);
    } finally {
      buttons.forEach((b) => { b.disabled = false; });
    }
  }

  function renderMacroOutput(res) {
    const out = $('#macro-output');
    if (!out || !res) return;

    const metrics = Array.isArray(res.metrics) ? res.metrics : [];
    const metricsHtml = metrics.length
      ? `<div class="macro-metrics-grid">${metrics.map((m) => `
          <div class="macro-metric-tile">
            <div class="macro-metric-label">${escapeHtml(m.label)}</div>
            <div class="macro-metric-value" title="${escapeHtml(m.value)}">${escapeHtml(m.value)}</div>
          </div>
        `).join('')}</div>`
      : '';

    const detailRows = [];
    const data = res.data || {};
    if (res.macro_id === 'fleet-health' && Array.isArray(data.services)) {
      data.services.forEach((s) => {
        detailRows.push(`
          <div class="macro-detail-row">
            <span class="macro-detail-key">${escapeHtml(s.name)} <span class="macro-detail-val">:${escapeHtml(s.port)}</span></span>
            <span class="status-pill ${s.online ? 'is-ok' : 'is-err'}">${s.online ? 'LIVE' : 'DOWN'}</span>
          </div>
        `);
      });
    } else if (res.macro_id === 'cove-summary' && Array.isArray(data.recent_sites) && data.recent_sites.length) {
      data.recent_sites.forEach((site) => {
        detailRows.push(`
          <div class="macro-detail-row">
            <span class="macro-detail-key">${escapeHtml(site.name || 'site')}</span>
            <span class="macro-detail-val">${escapeHtml(site.custom_domain || site.url || '')}</span>
          </div>
        `);
      });
    } else if (res.macro_id === 'social-queue' && data.next_due) {
      detailRows.push(`
        <div class="macro-detail-row">
          <span class="macro-detail-key">Next: ${escapeHtml(data.next_due.slug || data.next_due.mode)} (${escapeHtml((data.next_due.platform || '').toUpperCase())})</span>
          <span class="macro-detail-val">${escapeHtml(formatTime(data.next_due.run_at_iso))}</span>
        </div>
      `);
    } else if (res.macro_id === 'comfy-status' && Array.isArray(data.presets) && data.presets.length) {
      detailRows.push(`
        <div class="macro-detail-row">
          <span class="macro-detail-key">Presets</span>
          <span class="macro-detail-val">${escapeHtml(data.presets.join(', '))}</span>
        </div>
      `);
    }

    const detailsHtml = detailRows.length ? `<div class="macro-details-list">${detailRows.join('')}</div>` : '';

    out.className = `macro-output${res.ok ? '' : ' is-err'}`;
    out.innerHTML = `
      <div class="macro-output-head">
        <span class="macro-output-title">${escapeHtml(res.name || res.macro_id)}</span>
        <span class="count-pill">${escapeHtml(res.duration_ms != null ? `${res.duration_ms} ms` : 'LIVE')}</span>
      </div>
      <p class="macro-summary">${escapeHtml(res.summary || '')}</p>
      ${metricsHtml}
      ${detailsHtml}
    `;
  }

  async function executeHostAction(actionId) {
    const pill = $('#host-action-pill');
    const out = $('#host-action-result');
    const buttons = $$('.host-action-btn');
    const confirmBar = $('#host-action-confirm');

    confirmBar?.classList.add('is-hidden');
    state.pendingHostAction = null;
    buttons.forEach((b) => { b.disabled = true; });
    if (pill) {
      pill.textContent = 'RUNNING';
      pill.className = 'status-pill is-warn';
    }
    if (out) {
      out.className = 'inline-result';
      out.textContent = `Executing ${actionId.replace(/_/g, ' ')}…`;
    }

    try {
      const res = await apiJson('/api/system/action', {
        method: 'POST',
        body: { action: actionId, target: actionId }
      });
      if (pill) {
        pill.textContent = 'OK';
        pill.className = 'status-pill is-ok';
      }
      const msg = res?.message || res?.summary || res?.detail || `Action "${actionId}" completed.`;
      if (out) {
        out.className = 'inline-result is-ok';
        out.textContent = `✓ ${msg}`;
      }
      toast(msg);
      setTimeout(loadSystemStatus, 1200);
    } catch (err) {
      if (pill) {
        pill.textContent = 'ERROR';
        pill.className = 'status-pill is-err';
      }
      if (out) {
        out.className = 'inline-result is-err';
        out.textContent = `Action failed: ${err.message}`;
      }
      toast(`Host action failed: ${err.message}`);
    } finally {
      buttons.forEach((b) => { b.disabled = false; });
    }
  }

  async function loadComfyStatus(fallbackComfy = null) {
    const comfyPill = $('#comfy-status-pill');
    const comfyDetail = $('#comfy-status-detail');
    const presetSel = $('#comfy-preset-select');

    let comfy = null;
    try {
      comfy = await apiJson('/api/comfy/status');
    } catch {
      comfy = fallbackComfy;
    }
    state.comfyStatus = comfy;

    if (comfy && comfyPill && comfyDetail) {
      const isUp = Boolean(comfy.online || comfy.available || comfy.ok || comfy.status === 'online' || comfy.status === 'running' || comfy.status === 'ready');
      comfyPill.textContent = isUp ? 'ONLINE' : 'OFFLINE';
      comfyPill.className = `status-pill ${isUp ? 'is-ok' : 'is-warn'}`;
      const defaultMsg = isUp
        ? (comfy.configured ? 'Comfy Cloud Asset Foundry ready (API key active)' : 'Comfy Cloud ready (Dry-Run mode; set COMFY_API_KEY for live renders)')
        : 'Comfy bridge offline';
      comfyDetail.textContent = comfy.detail || comfy.message || defaultMsg;

      let presetItems = [];
      if (Array.isArray(comfy.presets)) {
        presetItems = comfy.presets.map((p) => ({
          val: typeof p === 'string' ? p : (p.id || p.slug || p.name),
          label: typeof p === 'string' ? p : (p.label || p.name || p.id)
        }));
      } else if (comfy.presets && typeof comfy.presets === 'object') {
        presetItems = Object.entries(comfy.presets).map(([key, meta]) => {
          const shortDesc = meta?.desc ? String(meta.desc).split('(')[0].trim().slice(0, 42) : '';
          return { val: key, label: shortDesc ? `${key} — ${shortDesc}` : key };
        });
      } else if (Array.isArray(comfy.preset_names)) {
        presetItems = comfy.preset_names.map((name) => ({ val: name, label: name }));
      }

      if (presetItems.length && presetSel) {
        const current = presetSel.value;
        presetSel.innerHTML = presetItems
          .map((p) => `<option value="${escapeHtml(p.val)}">${escapeHtml(p.label)}</option>`)
          .join('');
        if (current && presetSel.querySelector(`option[value="${CSS.escape(current)}"]`)) {
          presetSel.value = current;
        }
      }
    } else if (comfyPill && comfyDetail) {
      comfyPill.textContent = 'STANDBY';
      comfyPill.className = 'status-pill is-warn';
      comfyDetail.textContent = 'Comfy Cloud status unavailable.';
    }
  }

  async function syncChronicleVault() {
    const btn = $('#sync-vault-btn');
    const statusEl = $('#sync-vault-status');
    if (btn) {
      btn.disabled = true;
      btn.textContent = 'Syncing Vault…';
    }
    if (statusEl) {
      statusEl.className = 'inline-result';
      statusEl.textContent = 'Syncing Chronicle Vault index…';
    }
    try {
      const res = await apiJson('/api/system/sync-vault', { method: 'POST', body: {} });
      const msg = res.message || res.summary || `Vault synced at ${new Date().toLocaleTimeString()}`;
      if (statusEl) {
        statusEl.className = 'inline-result is-ok';
        statusEl.textContent = `✓ ${msg}`;
      }
      toast('Chronicle Vault synced');
    } catch (err) {
      if (statusEl) {
        statusEl.className = 'inline-result is-err';
        statusEl.textContent = `Sync failed: ${err.message}`;
      }
      toast(`Vault sync failed: ${err.message}`);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = 'Sync Chronicle Vault';
      }
    }
  }

  async function submitComfyRender() {
    const preset = $('#comfy-preset-select')?.value || 'hero-specimen';
    const rawPrompt = ($('#comfy-prompt-input')?.value || '').trim();
    const prompt = rawPrompt || 'Obsidian glass monolith with warm antique gold rim lighting, studio render';
    const dryRun = Boolean($('#comfy-dry-run')?.checked);
    const btn = $('#comfy-render-btn');
    const out = $('#comfy-render-result');

    if (btn) btn.disabled = true;
    if (out) {
      out.className = 'inline-result';
      out.textContent = dryRun ? `Preparing dry-run for ${preset}…` : `Dispatching Comfy render (${preset})…`;
    }

    try {
      const res = await apiJson('/api/comfy/render', {
        method: 'POST',
        body: {
          workflow: preset,
          preset,
          prompt,
          dry_run: dryRun
        }
      });
      if (out) {
        out.className = 'inline-result is-ok';
        const title = res.message || (dryRun ? `Dry-run ready (${preset})` : `Render queued (${preset})`);
        out.innerHTML = `<strong>${escapeHtml(title)}</strong><pre>${escapeHtml(JSON.stringify(res, null, 2))}</pre>`;
      }
      toast(dryRun ? 'Comfy dry-run ready' : 'Comfy render dispatched');
    } catch (err) {
      if (out) {
        out.className = 'inline-result is-err';
        out.textContent = `Comfy render failed: ${err.message}`;
      }
      toast(`Comfy render failed: ${err.message}`);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function isRemoteTailnet() {
    const h = window.location.hostname || '';
    return h.endsWith('.ts.net') || (h !== '127.0.0.1' && h !== 'localhost' && h !== '');
  }

  function renderToolsLaunchpad(daemons) {
    const grid = $('#tools-launchpad-grid');
    if (!grid) return;
    const remote = isRemoteTailnet();
    const modePill = $('#launchpad-mode-pill');
    if (modePill) modePill.textContent = remote ? 'TAILNET HTTPS' : 'LOCALHOST';

    const byId = new Map((daemons || []).map((d) => [d.id, d]));
    const tools = [
      {
        id: 'zoth-autobot',
        name: 'Zoth AutoBot Governor',
        desc: 'AGY, Hermes & Meta Muse Code 5-axis context-window governor & cross-agent handoffs.',
        localUrl: 'http://127.0.0.1:8192',
        tailUrl: '',
        actionTab: 'bots'
      },
      {
        id: 'zoth-bolt',
        name: 'Zoth Bolt (bolt.diy)',
        desc: 'Real bolt.diy AI web architect + Local Business 1-Shot Factory.',
        localUrl: 'http://127.0.0.1:5173',
        tailUrl: 'https://zothos.tailb0828c.ts.net:5173',
        actionTab: 'bolt'
      },
      {
        id: 'azoth-local-agent',
        name: 'aZoth Cockpit',
        desc: 'Local sovereign agent cockpit & live telemetry workstation.',
        localUrl: 'http://127.0.0.1:8136',
        tailUrl: 'https://zothos.tailb0828c.ts.net:8136'
      },
      {
        id: 'zoth-agent-hub',
        name: 'Zoth Orchestrator / Comfy',
        desc: 'Multi-agent orchestrator & Comfy Cloud visual asset bridge.',
        localUrl: 'http://127.0.0.1:8181',
        tailUrl: 'https://zothos.tailb0828c.ts.net:8181'
      },
      {
        id: 'zoth-studio',
        name: 'Zoth Studio v2',
        desc: 'Full ZothOS tool arsenal & interactive sovereign workstation.',
        localUrl: 'http://127.0.0.1:3000',
        tailUrl: ''
      },
      {
        id: 'chronicle-vault',
        name: 'Chronicle Vault',
        desc: 'Hermes + AGY transcripts, continuity recall & bot memory notes.',
        localUrl: 'http://127.0.0.1:8161',
        tailUrl: '',
        actionTab: 'convos'
      }
    ];

    grid.innerHTML = tools.map((t) => {
      const probe = byId.get(t.id);
      const online = probe ? Boolean(probe.online) : false;
      const href = remote ? (t.tailUrl || '') : t.localUrl;
      return `
        <article class="tool-launch-tile">
          <div class="tool-launch-head">
            <span class="tool-launch-title">${escapeHtml(t.name)}</span>
            <span class="status-pill ${online ? 'is-ok' : 'is-err'}">${online ? 'LIVE' : 'OFF'}</span>
          </div>
          <div class="tool-launch-desc">${escapeHtml(t.desc)}</div>
          <div class="tool-launch-foot">
            <span class="daemon-meta">${escapeHtml(href ? (remote ? 'Tailnet HTTPS' : t.localUrl.replace('http://', '')) : 'In-App Tab')}</span>
            <div style="display:flex;gap:6px;">
              ${t.actionTab ? `<button type="button" class="ghost-btn ghost-btn--sm" data-launch-tab="${escapeHtml(t.actionTab)}">Open Tab</button>` : ''}
              ${href ? `<a class="btn-primary" style="padding:5px 11px;font-size:12px;" href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer">Launch &rarr;</a>` : ''}
            </div>
          </div>
        </article>
      `;
    }).join('');
  }

  function normalizeDaemons(data) {
    if (!data) return [];
    const raw = Array.isArray(data.daemons)
      ? data.daemons
      : (Array.isArray(data.services) ? data.services : (data.daemons && typeof data.daemons === 'object'
        ? Object.entries(data.daemons).map(([name, val]) => ({ name, ...(typeof val === 'object' ? val : { online: Boolean(val) }) }))
        : []));
    return raw.map((d) => ({
      id: d.id || '',
      name: d.name || d.service || d.id || 'service',
      port: d.port || '',
      tailscale_url: d.tailscale_url || '',
      meta: d.detail || d.url || (d.port ? `127.0.0.1:${d.port}` : ''),
      online: Boolean(d.online || d.ok || d.healthy || d.status === 'online' || d.status === 'up' || d.status === 'running')
    }));
  }

  // --------------------------------------------------------------------------
  // Pure-JS Spec-Compliant QR Code Generator (Byte Mode, ECC-L, Ver 2–6)
  // --------------------------------------------------------------------------

  const QR_VERSIONS = [
    null,
    { size: 21, dataBytes: 19, ecBytes: 7, align: [] },
    { size: 25, dataBytes: 34, ecBytes: 10, align: [6, 18] },
    { size: 29, dataBytes: 55, ecBytes: 15, align: [6, 22] },
    { size: 33, dataBytes: 80, ecBytes: 20, align: [6, 26] },
    { size: 37, dataBytes: 108, ecBytes: 26, align: [6, 30] },
    { size: 41, dataBytes: 136, ecBytes: 18, blocks: 2, align: [6, 34] }
  ];

  const GF_EXP = new Uint8Array(512);
  const GF_LOG = new Uint8Array(256);
  (() => {
    let x = 1;
    for (let i = 0; i < 255; i++) {
      GF_EXP[i] = x;
      GF_LOG[x] = i;
      x <<= 1;
      if (x & 0x100) x ^= 0x11d;
    }
    for (let i = 255; i < 512; i++) GF_EXP[i] = GF_EXP[i - 255];
  })();

  function gfMul(a, b) {
    if (a === 0 || b === 0) return 0;
    return GF_EXP[GF_LOG[a] + GF_LOG[b]];
  }

  function rsEncode(data, ecCount) {
    let gen = [1];
    for (let i = 0; i < ecCount; i++) {
      const next = new Array(gen.length + 1).fill(0);
      for (let j = 0; j < gen.length; j++) {
        next[j] ^= gen[j];
        next[j + 1] ^= gfMul(gen[j], GF_EXP[i]);
      }
      gen = next;
    }
    const rem = new Array(ecCount).fill(0);
    for (let i = 0; i < data.length; i++) {
      const factor = data[i] ^ rem.shift();
      rem.push(0);
      if (factor !== 0) {
        for (let j = 0; j < ecCount; j++) {
          rem[j] ^= gfMul(gen[j + 1], factor);
        }
      }
    }
    return rem;
  }

  function generateQrMatrix(text) {
    const bytes = Array.from(new TextEncoder().encode(text));
    let ver = 1;
    while (ver <= 5 && QR_VERSIONS[ver].dataBytes < bytes.length + 3) ver++;
    const spec = QR_VERSIONS[ver];
    const size = spec.size;

    // Build bit stream: Byte mode (0100), 8-bit length, payload, terminator, pad
    const bits = [];
    const pushBits = (val, len) => {
      for (let i = len - 1; i >= 0; i--) bits.push((val >>> i) & 1);
    };
    pushBits(0b0100, 4);
    pushBits(bytes.length, 8);
    bytes.forEach((b) => pushBits(b, 8));
    pushBits(0, Math.min(4, spec.dataBytes * 8 - bits.length));
    while (bits.length % 8 !== 0) bits.push(0);

    const codewords = [];
    for (let i = 0; i < bits.length; i += 8) {
      let b = 0;
      for (let j = 0; j < 8; j++) b = (b << 1) | bits[i + j];
      codewords.push(b);
    }
    const pads = [0xec, 0x11];
    let p = 0;
    while (codewords.length < spec.dataBytes) {
      codewords.push(pads[p++ % 2]);
    }
    const ec = rsEncode(codewords, spec.ecBytes);
    const full = codewords.concat(ec);
    const stream = [];
    full.forEach((b) => {
      for (let i = 7; i >= 0; i--) stream.push((b >>> i) & 1);
    });

    const grid = Array.from({ length: size }, () => new Int8Array(size).fill(-1));
    const isFunc = Array.from({ length: size }, () => new Uint8Array(size));

    const setMod = (r, c, val, fn = true) => {
      if (r < 0 || c < 0 || r >= size || c >= size) return;
      grid[r][c] = val ? 1 : 0;
      if (fn) isFunc[r][c] = 1;
    };

    const drawFinder = (r0, c0) => {
      for (let r = -1; r <= 7; r++) {
        for (let c = -1; c <= 7; c++) {
          const on = (r >= 0 && r <= 6 && c >= 0 && c <= 6) &&
            (r === 0 || r === 6 || c === 0 || c === 6 || (r >= 2 && r <= 4 && c >= 2 && c <= 4));
          setMod(r0 + r, c0 + c, on, true);
        }
      }
    };

    drawFinder(0, 0);
    drawFinder(0, size - 7);
    drawFinder(size - 7, 0);

    // Alignment pattern
    if (spec.align.length) {
      const a = spec.align[1];
      for (let r = -2; r <= 2; r++) {
        for (let c = -2; c <= 2; c++) {
          const on = Math.max(Math.abs(r), Math.abs(c)) !== 1;
          setMod(a + r, a + c, on, true);
        }
      }
    }

    // Timing patterns
    for (let i = 8; i < size - 8; i++) {
      setMod(6, i, i % 2 === 0, true);
      setMod(i, 6, i % 2 === 0, true);
    }

    // Dark module & reserve format info
    setMod(size - 8, 8, true, true);
    for (let i = 0; i < 9; i++) {
      if (!isFunc[8][i]) isFunc[8][i] = 1;
      if (!isFunc[i][8]) isFunc[i][8] = 1;
    }
    for (let i = 0; i < 8; i++) {
      isFunc[8][size - 1 - i] = 1;
      isFunc[size - 1 - i][8] = 1;
    }

    // Place data bits (mask 0: (r + c) % 2 === 0)
    let bitIdx = 0;
    let upward = true;
    for (let col = size - 1; col > 0; col -= 2) {
      if (col === 6) col--;
      for (let i = 0; i < size; i++) {
        const r = upward ? size - 1 - i : i;
        for (let dx = 0; dx < 2; dx++) {
          const c = col - dx;
          if (isFunc[r][c]) continue;
          const bit = bitIdx < stream.length ? stream[bitIdx++] : 0;
          const masked = ((r + c) % 2 === 0) ? (bit ^ 1) : bit;
          grid[r][c] = masked;
        }
      }
      upward = !upward;
    }

    // Format string for ECC-L (01) + Mask 0 (000) => 111011111000100 (0x77C4)
    const formatBits = 0b111011111000100;
    const fBit = (i) => (formatBits >>> i) & 1;
    const coords1 = [
      [8, 0], [8, 1], [8, 2], [8, 3], [8, 4], [8, 5], [8, 7], [8, 8],
      [7, 8], [5, 8], [4, 8], [3, 8], [2, 8], [1, 8], [0, 8]
    ];
    for (let i = 0; i < 15; i++) {
      const [r, c] = coords1[i];
      grid[r][c] = fBit(14 - i);
    }
    for (let i = 0; i < 8; i++) grid[8][size - 1 - i] = fBit(i);
    for (let i = 0; i < 7; i++) grid[size - 7 + i][8] = fBit(14 - i);

    return grid;
  }

  function renderQrCode(selector, text) {
    const host = $(selector);
    if (!host) return;
    try {
      const matrix = generateQrMatrix(text);
      const n = matrix.length;
      const quiet = 2;
      const total = n + quiet * 2;
      let path = '';
      for (let r = 0; r < n; r++) {
        for (let c = 0; c < n; c++) {
          if (matrix[r][c] === 1) {
            path += `M${c + quiet},${r + quiet}h1v1h-1z`;
          }
        }
      }
      host.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${total} ${total}" shape-rendering="crispEdges" role="img" aria-label="QR code for ${escapeHtml(text)}"><rect width="${total}" height="${total}" fill="#ffffff"/><path d="${path}" fill="#0b0c10"/></svg>`;
    } catch {
      host.innerHTML = '<div class="empty-inline">QR unavailable</div>';
    }
  }

  // --------------------------------------------------------------------------
  // Event Bindings & Bootstrap
  // --------------------------------------------------------------------------

  function bindEvents() {
    // Theme toggles
    const toggleTheme = () => applyTheme(state.theme === 'dark' ? 'light' : 'dark');
    $('#desktop-theme-toggle')?.addEventListener('click', toggleTheme);
    $('#mobile-theme-toggle')?.addEventListener('click', toggleTheme);

    // Tab navigation (desktop rail + mobile bottom bar)
    $$('[data-tab]').forEach((btn) => {
      btn.addEventListener('click', () => switchTab(btn.dataset.tab));
    });

    // SOL tip copy buttons
    $$('.support-copy-sol').forEach((btn) => {
      btn.addEventListener('click', () => copyText(btn.dataset.copySol || SOLANA_TIP_ADDRESS, 'Solana tip address copied'));
    });

    // Chat engine switcher & model select
    $$('#engine-switcher .seg-btn').forEach((btn) => {
      btn.addEventListener('click', () => setEngine(btn.dataset.engine));
    });

    $('#model-select')?.addEventListener('change', (e) => {
      state.model = e.target.value;
    });

    $$('#reasoning-group .pill-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.effort = btn.dataset.effort;
        $$('#reasoning-group .pill-btn').forEach((b) => b.classList.toggle('is-active', b === btn));
      });
    });

    $('#clear-session-btn')?.addEventListener('click', () => {
      setSessionId(null);
      toast('Detached from previous session');
    });

    $('#export-chat-btn')?.addEventListener('click', exportChatMarkdown);
    $('#new-chat-btn')?.addEventListener('click', clearChatHistory);

    // Synced Threads Bar
    $('#thread-select')?.addEventListener('change', (e) => {
      selectThread(e.target.value);
    });
    $('#thread-new-btn')?.addEventListener('click', () => startNewThread(false));
    $('#thread-delete-btn')?.addEventListener('click', deleteActiveThread);

    // Code block 1-tap copy & message action delegation (Chat + Convos)
    $('#chat-feed')?.addEventListener('click', (e) => {
      handleCodeCopyClick(e);
      handleChatMessageAction(e);
    });
    $('#convo-thread-body')?.addEventListener('click', handleCodeCopyClick);

    // Mobile Deck Drawer toggle, Slash Command Bottom Sheet, Scroll Pill & Swipe Gestures
    $('#mobile-deck-toggle')?.addEventListener('click', () => toggleMobileDeckDrawer());
    $('#mobile-status-chip')?.addEventListener('click', () => cycleActiveEngine());
    $('#chat-slash-btn')?.addEventListener('click', openSlashSheet);
    $('#slash-sheet-close')?.addEventListener('click', closeSlashSheet);
    $('#slash-sheet-backdrop')?.addEventListener('click', (e) => {
      if (e.target === $('#slash-sheet-backdrop')) closeSlashSheet();
    });
    $('#slash-sheet')?.addEventListener('click', handleSlashSheetClick);
    $('#chat-scroll-bottom-btn')?.addEventListener('click', () => {
      const feed = $('#chat-feed');
      if (feed) feed.scrollTo({ top: feed.scrollHeight, behavior: 'smooth' });
      haptic('tick');
    });
    $('#chat-feed')?.addEventListener('scroll', () => {
      const feed = $('#chat-feed');
      const pill = $('#chat-scroll-bottom-btn');
      if (!feed || !pill) return;
      const distFromBottom = feed.scrollHeight - feed.scrollTop - feed.clientHeight;
      pill.classList.toggle('is-hidden', distFromBottom < 140);
    }, { passive: true });

    // Refresh models & AGY execution options
    $('#refresh-models-btn')?.addEventListener('click', () => loadModels(true));
    $('#agy-mode-select')?.addEventListener('change', (e) => { state.agyMode = e.target.value || ''; });
    $('#agy-cwd-select')?.addEventListener('change', (e) => { state.agyCwd = e.target.value || ''; });
    $('#agy-auto-approve-toggle')?.addEventListener('click', (e) => {
      state.agyAutoApprove = !state.agyAutoApprove;
      e.currentTarget.classList.toggle('is-active', state.agyAutoApprove);
      e.currentTarget.setAttribute('aria-pressed', state.agyAutoApprove ? 'true' : 'false');
    });
    $('#agy-sandbox-toggle')?.addEventListener('click', (e) => {
      state.agySandbox = !state.agySandbox;
      e.currentTarget.classList.toggle('is-active', state.agySandbox);
      e.currentTarget.setAttribute('aria-pressed', state.agySandbox ? 'true' : 'false');
    });

    // Voice-to-text mic button + live equalizer bar + Hands-Free Voice Loop HUD + camera snap
    initVoiceInput();
    $('#voice-bar-hud')?.addEventListener('click', () => openVoiceHud(false));
    $('#voice-bar-stop')?.addEventListener('click', () => toggleVoiceInput(false));
    $('#voice-bar-send')?.addEventListener('click', () => {
      if (state.isRecordingVoice) toggleVoiceInput(false);
      $('#chat-form')?.requestSubmit();
    });
    $('#voice-hud-close')?.addEventListener('click', closeVoiceHud);
    $('#voice-hud-backdrop')?.addEventListener('click', (e) => {
      if (e.target === $('#voice-hud-backdrop')) closeVoiceHud();
    });
    $('#voice-hud-mic-btn')?.addEventListener('click', () => {
      stopSpeakingNow();
      toggleVoiceInput(false);
    });
    $('#voice-hud-autoloop-btn')?.addEventListener('click', (e) => {
      state.voiceAutoLoop = !state.voiceAutoLoop;
      e.currentTarget.textContent = `Auto-Loop: ${state.voiceAutoLoop ? 'ON' : 'OFF'}`;
      e.currentTarget.setAttribute('aria-pressed', state.voiceAutoLoop ? 'true' : 'false');
      haptic('tap');
    });
    // Multi-Engine Split Compare Modal (v2.1.0)
    $('#chat-compare-toggle-btn')?.addEventListener('click', () => openCompareModal());
    $('#compare-close-btn')?.addEventListener('click', closeCompareModal);
    $('#compare-backdrop')?.addEventListener('click', (e) => {
      if (e.target === e.currentTarget) closeCompareModal();
    });
    $('#compare-prompt-form')?.addEventListener('submit', (e) => {
      e.preventDefault();
      runCompareRace();
    });
    $('#compare-stop-btn')?.addEventListener('click', stopCompareRace);
    $$('[data-compare-copy]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const eng = btn.dataset.compareCopy;
        const txt = compareState.panes[eng]?.text || '';
        if (!txt.trim()) {
          toast(`No ${eng.toUpperCase()} reply to copy yet`);
          return;
        }
        copyTextToClipboard(txt, `${eng.toUpperCase()} reply copied`);
      });
    });
    $$('[data-compare-adopt]').forEach((btn) => {
      btn.addEventListener('click', () => adoptCompareResult(btn.dataset.compareAdopt));
    });
    // In-Chat Find Bar
    $('#chat-find-toggle-btn')?.addEventListener('click', openChatFind);
    $('#chat-find-close')?.addEventListener('click', closeChatFind);
    $('#chat-find-input')?.addEventListener('input', (e) => runChatFind(e.target.value));
    $('#chat-find-input')?.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        stepChatFind(e.shiftKey ? -1 : 1);
      }
    });
    $('#chat-find-prev')?.addEventListener('click', () => stepChatFind(-1));
    $('#chat-find-next')?.addEventListener('click', () => stepChatFind(1));
    // Sandboxed Code Artifact Preview Modal
    $('#artifact-preview-close')?.addEventListener('click', closeArtifactPreview);
    $('#artifact-preview-backdrop')?.addEventListener('click', (e) => {
      if (e.target === $('#artifact-preview-backdrop')) closeArtifactPreview();
    });
    $('#artifact-mode-desktop')?.addEventListener('click', () => {
      $('#artifact-preview-iframe')?.classList.remove('is-mobile');
      $('#artifact-mode-desktop')?.classList.add('is-active');
      $('#artifact-mode-mobile')?.classList.remove('is-active');
    });
    $('#artifact-mode-mobile')?.addEventListener('click', () => {
      $('#artifact-preview-iframe')?.classList.add('is-mobile');
      $('#artifact-mode-mobile')?.classList.add('is-active');
      $('#artifact-mode-desktop')?.classList.remove('is-active');
    });
    $('#artifact-save-btn')?.addEventListener('click', () => {
      if (!state.artifactCode) return;
      const ext = state.artifactLang === 'svg' ? 'svg' : 'html';
      const mime = ext === 'svg' ? 'image/svg+xml' : 'text/html';
      saveOrDownloadTextFile(`zoth-artifact-${Date.now()}.${ext}`, state.artifactCode, mime);
    });
    // Live Host Daemon Log Viewer
    $('#host-logs-refresh-btn')?.addEventListener('click', loadHostLogs);
    $('#host-logs-unit')?.addEventListener('change', loadHostLogs);
    $('#host-logs-lines')?.addEventListener('change', loadHostLogs);
    let hostLogsFilterTimer = null;
    $('#host-logs-filter')?.addEventListener('input', () => {
      clearTimeout(hostLogsFilterTimer);
      hostLogsFilterTimer = setTimeout(loadHostLogs, 220);
    });
    $('#host-logs-copy-btn')?.addEventListener('click', () => {
      if (!state.lastHostLogsText) return toast('No logs loaded yet');
      copyText(state.lastHostLogsText, `Copied ${state.lastHostLogsUnit} logs`);
    });
    $('#host-logs-diagnose-btn')?.addEventListener('click', diagnoseHostLogsInChat);
    const camBtn = $('#chat-camera-btn');
    if (camBtn && window.ZothNative && typeof window.ZothNative.capturePhotoAndAttach === 'function') {
      camBtn.classList.remove('is-hidden');
      camBtn.addEventListener('click', () => {
        haptic('tap');
        window.ZothNative.capturePhotoAndAttach();
      });
    }

    // Quick prompt chips
    $$('.quick-chip').forEach((btn) => {
      btn.addEventListener('click', () => {
        const input = $('#chat-input');
        input.value = btn.dataset.prompt || '';
        input.focus();
      });
    });

    // Chat media attach
    $('#chat-attach-btn')?.addEventListener('click', () => $('#chat-file-input')?.click());
    $('#chat-file-input')?.addEventListener('change', async (e) => {
      const files = Array.from(e.target.files || []);
      e.target.value = '';
      for (const file of files) {
        try {
          toast(`Uploading ${file.name}…`);
          const uploaded = await uploadFile(file);
          state.attachments.push({ name: file.name, ...uploaded });
          renderAttachmentsBar();
        } catch (err) {
          toast(`Upload failed: ${err.message}`);
        }
      }
    });

    $('#chat-attachments')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-remove-att]');
      if (!btn) return;
      state.attachments.splice(Number(btn.dataset.removeAtt), 1);
      renderAttachmentsBar();
    });

    // Chat form submit + Enter / Ctrl+Enter / Cmd+Enter to send
    const chatInput = $('#chat-input');
    chatInput?.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && (!e.shiftKey || e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        $('#chat-form')?.requestSubmit();
      }
    });
    chatInput?.addEventListener('input', () => {
      chatInput.style.height = 'auto';
      chatInput.style.height = `${Math.min(chatInput.scrollHeight, 140)}px`;
      try { localStorage.setItem(CHAT_DRAFT_KEY, chatInput.value); } catch {}
    });
    // Restore unsent composer draft after reload/app switch
    try {
      const savedDraft = localStorage.getItem(CHAT_DRAFT_KEY);
      if (savedDraft && chatInput && !chatInput.value) {
        chatInput.value = savedDraft;
        chatInput.style.height = 'auto';
        chatInput.style.height = `${Math.min(chatInput.scrollHeight, 140)}px`;
      }
    } catch {}

    // Global hardware / Bluetooth keyboard shortcuts (Ctrl+K, Ctrl+1..7, Ctrl+N, Ctrl+B, Ctrl+Shift+M/E, Esc)
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        if (handleAndroidBack()) {
          e.preventDefault();
          return;
        }
        if (state.activeJobId) {
          stopActiveChat();
          toast('Generation stopped');
          e.preventDefault();
        }
        return;
      }
      if (!(e.metaKey || e.ctrlKey)) return;
      const key = e.key.toLowerCase();
      if (key === 'k' || key === '/') {
        e.preventDefault();
        const bd = $('#slash-sheet-backdrop');
        if (bd && !bd.classList.contains('is-hidden')) {
          closeSlashSheet();
        } else {
          openSlashSheet();
        }
        return;
      }
      const tabNums = { '1': 'chat', '2': 'bots', '3': 'bolt', '4': 'convos', '5': 'social', '6': 'cove', '7': 'system' };
      if (tabNums[key]) {
        e.preventDefault();
        switchTab(tabNums[key]);
        return;
      }
      if (key === 'f' && !e.shiftKey && state.tab === 'chat') {
        e.preventDefault();
        openChatFind();
        return;
      }
      if (key === 'n' && !e.shiftKey) {
        e.preventDefault();
        switchTab('chat');
        startNewThread(false);
        return;
      }
      if (key === 'b' && !e.shiftKey) {
        e.preventDefault();
        toggleMobileDeckDrawer();
        return;
      }
      if (key === 'm' && e.shiftKey) {
        e.preventDefault();
        switchTab('chat');
        toggleVoiceInput(false);
        return;
      }
      if (key === 'e' && e.shiftKey) {
        e.preventDefault();
        cycleActiveEngine();
      }
    });

    $('#chat-form')?.addEventListener('submit', (e) => {
      e.preventDefault();
      const val = chatInput.value;
      chatInput.value = '';
      chatInput.style.height = 'auto';
      try { localStorage.removeItem(CHAT_DRAFT_KEY); } catch {}
      sendChatMessage(val);
    });

    $('#chat-stop-btn')?.addEventListener('click', () => {
      stopActiveChat();
      toast('Generation stopped');
    });

    // Convos search, family filter, thread open, continuity resolve, resume
    let searchTimer = null;
    $('#convo-search')?.addEventListener('input', (e) => {
      state.convoSearch = e.target.value;
      clearTimeout(searchTimer);
      searchTimer = setTimeout(loadConvos, 220);
    });

    $$('#convo-family-filter .seg-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.convoFamily = btn.dataset.family;
        $$('#convo-family-filter .seg-btn').forEach((b) => b.classList.toggle('is-active', b === btn));
        loadConvos();
      });
    });

    $('#convos-refresh-btn')?.addEventListener('click', loadConvos);

    $('#convos-list')?.addEventListener('click', (e) => {
      const card = e.target.closest('[data-convo-id]');
      if (card) openConvoDetail(card.dataset.convoId);
    });

    $('#continuity-list')?.addEventListener('click', (e) => {
      const askBtn = e.target.closest('[data-ask-continuity]');
      if (askBtn) {
        const fam = (askBtn.dataset.askFamily || '').toLowerCase();
        if (['hermes', 'agy', 'cove'].includes(fam)) setEngine(fam);
        switchTab('chat');
        const input = $('#chat-input');
        if (input) {
          input.value = `Review and help finish this open continuity thread: "${askBtn.dataset.askContinuity}"`;
          input.style.height = 'auto';
          input.style.height = `${Math.min(input.scrollHeight, 140)}px`;
          input.focus();
        }
        toast('Continuity item loaded into Chat');
        return;
      }
      const btn = e.target.closest('[data-resolve-continuity]');
      if (btn) resolveContinuityItem(btn.dataset.resolveContinuity);
    });

    $('#convo-back-btn')?.addEventListener('click', () => {
      $('#convo-detail-pane')?.classList.remove('is-mobile-open');
    });

    $('#resume-in-chat-btn')?.addEventListener('click', () => {
      if (!state.selectedConvo) return;
      const eng = ['hermes', 'agy', 'cove'].includes(state.selectedConvo.family) ? state.selectedConvo.family : 'hermes';
      setEngine(eng);
      setSessionId(state.selectedConvo.session_id || state.selectedConvo.id);
      $('#convo-detail-pane')?.classList.remove('is-mobile-open');
      switchTab('chat');
      toast(`Resumed ${eng.toUpperCase()} session`);
    });
    $('#resume-in-agy-btn')?.addEventListener('click', () => {
      if (!state.selectedConvo) return;
      setEngine('agy');
      setSessionId(state.selectedConvo.family === 'agy' ? (state.selectedConvo.session_id || state.selectedConvo.id) : null);
      $('#convo-detail-pane')?.classList.remove('is-mobile-open');
      switchTab('chat');
      const inp = $('#chat-input');
      if (inp && state.selectedConvo.family !== 'agy') {
        inp.value = `Continue work from Chronicle Vault thread "${state.selectedConvo.title}" (${state.selectedConvo.id}).`;
      }
      inp?.focus();
      toast('Opened thread in AGY');
    });
    $('#convo-promote-bot-btn')?.addEventListener('click', promoteSelectedConvoToBot);

    // Social platform buttons, recording, playbooks, upload, run
    $('#social-refresh-btn')?.addEventListener('click', loadSocial);

    $('#social-platforms-grid')?.addEventListener('click', (e) => {
      const loginBtn = e.target.closest('[data-social-login]');
      if (loginBtn) return startSocialLogin(loginBtn.dataset.socialLogin);
      const recBtn = e.target.closest('[data-social-record]');
      if (recBtn) return startSocialRecording(recBtn.dataset.socialRecord);
    });

    $('#rec-stop-btn')?.addEventListener('click', stopSocialRecording);

    $('#playbooks-list')?.addEventListener('click', (e) => {
      const card = e.target.closest('[data-playbook-slug]');
      if (card) selectPlaybook(card.dataset.playbookSlug);
    });

    $('#pb-media-btn')?.addEventListener('click', () => $('#pb-media-input')?.click());
    $('#pb-media-input')?.addEventListener('change', async (e) => {
      const file = e.target.files?.[0];
      e.target.value = '';
      if (!file) return;
      $('#pb-media-status').textContent = `Uploading ${file.name}…`;
      try {
        const uploaded = await uploadFile(file);
        state.playbookMediaPath = uploaded.path || uploaded.url || uploaded.filename || file.name;
        $('#pb-media-status').textContent = `✓ ${file.name}`;
      } catch (err) {
        $('#pb-media-status').textContent = `Upload failed: ${err.message}`;
      }
    });

    $('#pb-run-btn')?.addEventListener('click', runSelectedPlaybook);
    $('#pb-save-btn')?.addEventListener('click', saveSelectedPlaybook);
    $('#pb-schedule-btn')?.addEventListener('click', scheduleSelectedPlaybook);

    $('#social-schedule-list')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-cancel-schedule]');
      if (btn) cancelScheduledPost(btn.dataset.cancelSchedule);
    });

    // Visual Playbook Step Editor interactions
    $('#pb-add-step-btn')?.addEventListener('click', () => {
      state.editingSteps.push({ action: 'click', selector: '', value: '', optional: false });
      setPlaybookDirty(true);
      renderStepEditor();
    });

    $('#pb-steps-list')?.addEventListener('click', (e) => {
      const card = e.target.closest('[data-step-index]');
      if (!card) return;
      const idx = Number(card.dataset.stepIndex);
      if (!Number.isInteger(idx)) return;

      const moveBtn = e.target.closest('[data-step-move]');
      if (moveBtn) {
        const delta = Number(moveBtn.dataset.stepMove);
        const nextIdx = idx + delta;
        if (nextIdx >= 0 && nextIdx < state.editingSteps.length) {
          const [moved] = state.editingSteps.splice(idx, 1);
          state.editingSteps.splice(nextIdx, 0, moved);
          setPlaybookDirty(true);
          renderStepEditor();
        }
        return;
      }

      if (e.target.closest('[data-step-delete]')) {
        state.editingSteps.splice(idx, 1);
        setPlaybookDirty(true);
        renderStepEditor();
      }
    });

    $('#pb-steps-list')?.addEventListener('input', (e) => {
      const card = e.target.closest('[data-step-index]');
      const field = e.target.dataset?.stepField;
      if (!card || !field) return;
      const idx = Number(card.dataset.stepIndex);
      if (!state.editingSteps[idx]) return;
      if (field === 'selector' || field === 'value') {
        state.editingSteps[idx][field] = e.target.value;
        setPlaybookDirty(true);
      }
    });

    $('#pb-steps-list')?.addEventListener('change', (e) => {
      const card = e.target.closest('[data-step-index]');
      const field = e.target.dataset?.stepField;
      if (!card || !field) return;
      const idx = Number(card.dataset.stepIndex);
      if (!state.editingSteps[idx]) return;
      if (field === 'action') {
        state.editingSteps[idx].action = e.target.value;
        setPlaybookDirty(true);
        renderStepEditor();
      } else if (field === 'optional') {
        state.editingSteps[idx].optional = Boolean(e.target.checked);
        setPlaybookDirty(true);
      }
    });

    // Direct X API card
    $('#x-direct-text')?.addEventListener('input', (e) => {
      const len = e.target.value.length;
      const counter = $('#x-direct-chars');
      if (counter) {
        counter.textContent = `${len} / 280`;
        counter.classList.toggle('is-over', len > 280);
      }
    });

    $('#x-direct-dry-run')?.addEventListener('change', (e) => {
      const btn = $('#x-direct-submit-btn');
      if (btn) btn.textContent = e.target.checked ? 'Preview Dry-Run' : 'Post to X Live';
    });

    $('#x-direct-text')?.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        $('#x-direct-form')?.requestSubmit();
      }
    });

    $('#x-direct-form')?.addEventListener('submit', (e) => {
      e.preventDefault();
      submitDirectXPost();
    });

    // Cove
    $('#cove-refresh-btn')?.addEventListener('click', loadCove);
    $('#ask-cove-btn')?.addEventListener('click', () => {
      setEngine('cove');
      switchTab('chat');
      $('#chat-input')?.focus();
    });

    $('#cove-sites-list')?.addEventListener('click', (e) => {
      const pingBtn = e.target.closest('[data-ping-cove-url]');
      if (pingBtn) return pingCoveLiveSite(pingBtn.dataset.pingCoveUrl, pingBtn);
      const btn = e.target.closest('[data-ask-cove-site]');
      if (!btn) return;
      setEngine('cove');
      switchTab('chat');
      const inp = $('#chat-input');
      if (inp) {
        inp.value = `Check status and latest deploy for ${btn.dataset.askCoveSite}`;
        inp.focus();
      }
    });
    $('#cove-quick-ops')?.addEventListener('click', (e) => {
      const chip = e.target.closest('[data-cove-ask]');
      if (!chip) return;
      setEngine('cove');
      switchTab('chat');
      const inp = $('#chat-input');
      if (inp) {
        inp.value = chip.dataset.coveAsk || '';
        inp.focus();
      }
    });
    $('#x-direct-ai-draft-btn')?.addEventListener('click', draftXPostWithAgy);

    $('#cove-search-form')?.addEventListener('submit', (e) => {
      e.preventDefault();
      searchCoveKb($('#cove-search-input').value);
    });

    // System
    $('#system-refresh-btn')?.addEventListener('click', loadSystemStatus);
    $('#sync-vault-btn')?.addEventListener('click', syncChronicleVault);

    // 02 · Live Agent Fleet HUD
    $('#hud-refresh-btn')?.addEventListener('click', () => loadFleetHud(true));
    $('#hud-autopoll-btn')?.addEventListener('click', toggleHudAutoPoll);
    $('#hud-spawn-toggle-btn')?.addEventListener('click', () => {
      $('#hud-spawn-card')?.classList.toggle('is-hidden');
    });
    $('#hud-spawn-close-btn')?.addEventListener('click', () => {
      $('#hud-spawn-card')?.classList.add('is-hidden');
    });
    $('#hud-spawn-form')?.addEventListener('submit', (e) => {
      e.preventDefault();
      spawnHudAgent();
    });
    $('#hud-filter-pills')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-hud-filter]');
      if (!btn) return;
      state.hudFilter = btn.dataset.hudFilter || 'all';
      $$('#hud-filter-pills [data-hud-filter]').forEach((b) => b.classList.toggle('is-active', b === btn));
      renderHudAgentList();
    });
    $('#hud-search-input')?.addEventListener('input', (e) => {
      state.hudSearch = (e.target.value || '').trim().toLowerCase();
      renderHudAgentList();
    });
    $('#hud-agent-list')?.addEventListener('click', (e) => {
      const focusBtn = e.target.closest('[data-hud-quick-focus]');
      if (focusBtn) {
        e.stopPropagation();
        runHudActionOn(focusBtn.dataset.service, focusBtn.dataset.session, 'focus');
        return;
      }
      const card = e.target.closest('[data-hud-uid]');
      if (card) selectHudAgent(card.dataset.hudUid);
    });
    $('#hud-resumable-list')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-hud-resume-id]');
      if (!btn) return;
      resumeHudSession(btn.dataset.hudResumeRuntime, btn.dataset.hudResumeId, btn.dataset.hudResumeTitle);
    });
    $('#hud-inspector-actions')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-hud-act]');
      if (btn) runHudAction(btn.dataset.hudAct);
    });
    $('#hud-poll-screen-btn')?.addEventListener('click', () => pollSelectedHudScreen(true));
    $('#hud-copy-conv-btn')?.addEventListener('click', () => {
      const ag = getSelectedHudAgent();
      if (!ag) return;
      copyText(ag.conversation_id || `${ag.service}:${ag.session_path}`, 'Copied session identifier');
    });
    $('#hud-quick-chips')?.addEventListener('click', (e) => {
      const chip = e.target.closest('[data-hud-preset]');
      if (!chip) return;
      const inp = $('#hud-send-input');
      if (inp) {
        inp.value = chip.dataset.hudPreset || '';
        inp.focus();
      }
    });
    $('#hud-send-form')?.addEventListener('submit', (e) => {
      e.preventDefault();
      sendHudPrompt();
    });
    $('#hud-send-input')?.addEventListener('keydown', (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
        e.preventDefault();
        sendHudPrompt();
      }
    });
    $('#hud-backup-passport-btn')?.addEventListener('click', () => runHudStorageBackup('passport'));
    $('#hud-backup-both-btn')?.addEventListener('click', () => runHudStorageBackup('both'));
    $('#hud-broadcast-toggle-btn')?.addEventListener('click', () => {
      $('#hud-broadcast-card')?.classList.toggle('is-hidden');
    });
    $('#hud-broadcast-close-btn')?.addEventListener('click', () => {
      $('#hud-broadcast-card')?.classList.add('is-hidden');
    });
    $('#hud-broadcast-form')?.addEventListener('submit', (e) => {
      e.preventDefault();
      sendHudBroadcast();
    });
    $('#hud-attention-bar')?.addEventListener('click', (e) => {
      const insp = e.target.closest('[data-hud-attn-select]');
      if (insp) {
        selectHudAgent(insp.dataset.hudAttnSelect);
        return;
      }
      const actBtn = e.target.closest('[data-hud-attn-act]');
      if (actBtn) {
        runHudActionOn(actBtn.dataset.service, actBtn.dataset.session, actBtn.dataset.hudAttnAct);
      }
    });
    $('#hud-storage-grid')?.addEventListener('click', (e) => {
      const mntBtn = e.target.closest('[data-hud-mount-passport]');
      if (mntBtn) return mountPassportDrive();
      const browseBtn = e.target.closest('[data-hud-browse-drive]');
      if (browseBtn) return openHudDriveBrowser(browseBtn.dataset.hudBrowseDrive, '');
      const copyBtn = e.target.closest('[data-hud-copy-mount]');
      if (copyBtn) copyText(copyBtn.dataset.hudCopyMount, 'Copied drive path');
    });
    $('#hud-browser-close-btn')?.addEventListener('click', () => {
      $('#hud-drive-browser')?.classList.add('is-hidden');
    });
    $('#hud-browser-up-btn')?.addEventListener('click', () => {
      if (!state.hudBrowserDrive) return;
      const parts = (state.hudBrowserPath || '').split('/').filter(Boolean);
      parts.pop();
      openHudDriveBrowser(state.hudBrowserDrive, parts.join('/'));
    });
    $('#hud-browser-list')?.addEventListener('click', (e) => {
      const dirEl = e.target.closest('[data-hud-dir-rel]');
      if (dirEl) return openHudDriveBrowser(state.hudBrowserDrive, dirEl.dataset.hudDirRel);
      const cpEl = e.target.closest('[data-hud-copy-entry]');
      if (cpEl) copyText(cpEl.dataset.hudCopyEntry, 'Copied path');
    });

    // Project Bots & Auto-Bot controls
    $('#chat-bot-select')?.addEventListener('change', (e) => {
      setActiveBotId(e.target.value || '', false);
    });
    $('#chat-autobot-toggle')?.addEventListener('click', toggleAutoBot);
    $('#chat-bot-memory-chip')?.addEventListener('click', () => {
      if (state.activeBotId) {
        switchTab('bots');
        selectBotDetail(state.activeBotId);
      }
    });
    $('#chat-autobot-notice')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-inspect-bot]');
      if (btn) {
        switchTab('bots');
        selectBotDetail(btn.dataset.inspectBot);
      }
    });
    $('#bots-new-toggle-btn')?.addEventListener('click', () => {
      $('#bot-create-card')?.classList.toggle('is-hidden');
    });
    $('#bot-create-cancel')?.addEventListener('click', () => {
      $('#bot-create-card')?.classList.add('is-hidden');
    });
    $('#bot-create-form')?.addEventListener('submit', (e) => {
      e.preventDefault();
      createNewProjectBot();
    });
    $('#bots-scan-btn')?.addEventListener('click', scanWorkspaceForBots);
    $('#autobot-gov-refresh-btn')?.addEventListener('click', () => loadAutoBotGovernor(true));
    $('#autobot-gov-mode-group')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-autobot-mode]');
      if (btn) setAutoBotMode(btn.dataset.autobotMode);
    });
    $('#autobot-handoffs-list')?.addEventListener('click', (e) => {
      const unifyBtn = e.target.closest('[data-ab-unify]');
      if (unifyBtn) {
        unifyCrossAgentHandoff(unifyBtn);
      }
    });
    $('#autobot-windows-list')?.addEventListener('click', (e) => {
      const forgeBtn = e.target.closest('[data-ab-forge]');
      if (forgeBtn) {
        forgeFromAutoBot(forgeBtn.dataset.abForge);
        return;
      }
      const dismissBtn = e.target.closest('[data-ab-dismiss]');
      if (dismissBtn) {
        dismissAutoBotCandidate(dismissBtn.dataset.abDismiss, dismissBtn.dataset.abEntity || '');
      }
    });
    $('#bots-promote-all-btn')?.addEventListener('click', promoteAllScannedProjects);
    $('#bots-scan-close')?.addEventListener('click', () => {
      $('#bots-scan-card')?.classList.add('is-hidden');
    });
    $('#bots-scan-list')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-promote-project]');
      if (btn) promoteScannedProject(Number(btn.dataset.promoteProject));
    });
    $('#bots-list')?.addEventListener('click', (e) => {
      const chatBtn = e.target.closest('[data-bot-quick-chat]');
      if (chatBtn) {
        e.stopPropagation();
        const b = state.bots.find((x) => x.id === chatBtn.dataset.botQuickChat);
        if (b) {
          setActiveBotId(b.id, false);
          if (b.default_engine && ['hermes', 'agy', 'cove'].includes(b.default_engine)) setEngine(b.default_engine);
          switchTab('chat');
          $('#chat-input')?.focus();
          toast(`Chatting as ${b.name}`);
        }
        return;
      }
      const card = e.target.closest('[data-bot-id]');
      if (card) selectBotDetail(card.dataset.botId);
    });
    $('#bot-chat-btn')?.addEventListener('click', () => {
      if (!state.selectedBotDetail) return;
      const b = state.selectedBotDetail;
      setActiveBotId(b.id, false);
      if (b.default_engine && ['hermes', 'agy', 'cove'].includes(b.default_engine)) {
        setEngine(b.default_engine);
      }
      switchTab('chat');
      $('#chat-input')?.focus();
      toast(`Chatting as ${b.name} (${b.memory_tag})`);
    });
    $('#bot-export-btn')?.addEventListener('click', exportSelectedBotMarkdown);
    $('#bot-sync-vault-btn')?.addEventListener('click', syncSelectedBotToVault);
    $('#bot-delete-btn')?.addEventListener('click', deleteSelectedBot);
    $('#tools-launchpad-grid')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-launch-tab]');
      if (btn) switchTab(btn.dataset.launchTab);
    });

    $('#thread-manage-btn')?.addEventListener('click', openThreadsSheet);
    $('#threads-sheet-close')?.addEventListener('click', closeThreadsSheet);
    $('#threads-sheet-new')?.addEventListener('click', () => {
      closeThreadsSheet();
      startNewThread(false);
    });
    $('#threads-sheet-backdrop')?.addEventListener('click', (e) => {
      if (e.target === $('#threads-sheet-backdrop')) closeThreadsSheet();
    });
    let threadSearchTimer = null;
    $('#threads-search-input')?.addEventListener('input', (e) => {
      clearTimeout(threadSearchTimer);
      threadSearchTimer = setTimeout(() => renderThreadsManager(e.target.value), 160);
    });
    $('#threads-mgr-list')?.addEventListener('click', handleThreadsManagerClick);
    $('#media-lightbox-close')?.addEventListener('click', closeMediaLightbox);
    $('#media-lightbox-backdrop')?.addEventListener('click', (e) => {
      if (e.target === $('#media-lightbox-backdrop')) closeMediaLightbox();
    });
    $('#slash-save-snippet-btn')?.addEventListener('click', saveCurrentDraftAsSnippet);
    $('#active-jobs-bar')?.addEventListener('click', async (e) => {
      const attachBtn = e.target.closest('[data-attach-job]');
      if (attachBtn) {
        const jid = attachBtn.dataset.attachJob;
        try {
          const snapRes = await apiJson(`/api/chat/jobs/${encodeURIComponent(jid)}`);
          const snap = snapRes?.job;
          if (!snap) return;
          const msg = {
            id: `a-job-${Date.now()}`,
            role: 'assistant',
            engine: snap.engine || state.engine,
            model: snap.model || state.model,
            text: snap.text || '',
            tools: Array.isArray(snap.tools) ? snap.tools : [],
            streaming: snap.status === 'running' || snap.status === 'queued'
          };
          state.messages.push(msg);
          renderChatFeed();
          if (msg.streaming) {
            attachToJobStream(jid, msg, snap.prompt_preview || '');
          } else {
            saveChatHistory();
          }
          toast(`Attached to ${(snap.engine || 'agent').toUpperCase()} run`);
        } catch (err) {
          toast(`Attach failed: ${err.message}`);
        }
        return;
      }
      const stopBtn = e.target.closest('[data-stop-job]');
      if (stopBtn) {
        const jid = stopBtn.dataset.stopJob;
        await fetch(`/api/chat/stop/${encodeURIComponent(jid)}`, { method: 'POST' }).catch(() => {});
        if (state.activeJobId === jid) stopActiveChat(false);
        toast('Stopped host agent run');
        setTimeout(() => recoverOrPollActiveJobs(false), 350);
      }
    });

    // In-App OTA Self-Update, Native Shell Controls & Signal Quick Notify
    $('#app-update-now-btn')?.addEventListener('click', triggerInAppUpdate);
    $('#banner-update-now-btn')?.addEventListener('click', triggerInAppUpdate);
    $('#banner-update-dismiss')?.addEventListener('click', () => $('#app-update-banner')?.classList.add('is-hidden'));
    $('#app-check-update-btn')?.addEventListener('click', () => checkAppUpdate(true));
    $('#app-rebuild-apk-btn')?.addEventListener('click', () => runHostAppUpdate('rebuild-apk'));
    $('#app-restart-service-btn')?.addEventListener('click', () => runHostAppUpdate('restart-service'));
    $('#native-open-settings-btn')?.addEventListener('click', () => {
      haptic('tap');
      window.ZothNative?.openSettings?.();
    });
    $('#native-req-notif-btn')?.addEventListener('click', () => {
      haptic('tap');
      window.ZothNative?.requestNotificationPermission?.();
      setTimeout(renderNativeShellCard, 800);
    });
    $('#native-open-tailscale-btn')?.addEventListener('click', () => {
      haptic('tap');
      window.ZothNative?.openTailscaleApp?.();
    });
    $('#signal-notify-form')?.addEventListener('submit', (e) => {
      e.preventDefault();
      submitSignalNotify();
    });

    // Bolt Demo Quick-Fill & Inline Preview Drawer
    $('#bolt-demo-presets')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-bolt-preset]');
      if (btn) applyBoltDemoPreset(btn.dataset.boltPreset);
    });
    $('#bolt-preview-close')?.addEventListener('click', () => {
      $('#bolt-inline-preview-card')?.classList.add('is-hidden');
    });
    $$('[data-bolt-prev-mode]').forEach((btn) => {
      btn.addEventListener('click', () => setBoltInlinePreviewMode(btn.dataset.boltPrevMode));
    });
    $('#bot-memory-form')?.addEventListener('submit', (e) => {
      e.preventDefault();
      addBotMemoryFromForm();
    });
    $('#bot-memory-search')?.addEventListener('input', (e) => {
      if (state.selectedBotDetail) renderBotMemories(state.selectedBotDetail.memories || [], e.target.value);
    });
    $('#bot-memory-list')?.addEventListener('click', (e) => {
      const pinBtn = e.target.closest('[data-pin-mem]');
      if (pinBtn) return togglePinBotMemory(pinBtn.dataset.pinMem);
      const delBtn = e.target.closest('[data-del-mem]');
      if (delBtn) return deleteBotMemoryItem(delBtn.dataset.delMem);
    });

    // Zoth Bolt (real bolt.diy) One-Shot Local Business Netlify Factory
    $('#bolt-refresh-btn')?.addEventListener('click', loadBolt);
    $('#bolt-primary-picker')?.addEventListener('input', (e) => {
      const hex = $('#bolt-primary-hex');
      if (hex) hex.value = e.target.value.toUpperCase();
    });
    $('#bolt-primary-hex')?.addEventListener('input', (e) => {
      const pk = $('#bolt-primary-picker');
      if (pk && /^#[0-9a-fA-F]{6}$/.test(e.target.value.trim())) pk.value = e.target.value.trim();
    });
    $('#bolt-accent-picker')?.addEventListener('input', (e) => {
      const hex = $('#bolt-accent-hex');
      if (hex) hex.value = e.target.value.toUpperCase();
    });
    $('#bolt-accent-hex')?.addEventListener('input', (e) => {
      const pk = $('#bolt-accent-picker');
      if (pk && /^#[0-9a-fA-F]{6}$/.test(e.target.value.trim())) pk.value = e.target.value.trim();
    });
    $('#bolt-palette-swatches')?.addEventListener('click', (e) => {
      const chip = e.target.closest('[data-pal-primary]');
      if (!chip) return;
      const p = chip.dataset.palPrimary;
      const a = chip.dataset.palAccent;
      const st = chip.dataset.palStyle;
      if ($('#bolt-primary-picker')) $('#bolt-primary-picker').value = p;
      if ($('#bolt-primary-hex')) $('#bolt-primary-hex').value = p;
      if ($('#bolt-accent-picker')) $('#bolt-accent-picker').value = a;
      if ($('#bolt-accent-hex')) $('#bolt-accent-hex').value = a;
      if ($('#bolt-hero-style') && st) $('#bolt-hero-style').value = st;
    });
    $('#bolt-oneshot-form')?.addEventListener('submit', (e) => {
      e.preventDefault();
      submitBoltLocalBusiness(false);
    });
    $('#bolt-deploy-btn')?.addEventListener('click', () => submitBoltLocalBusiness(true));
    $('#bolt-result-box')?.addEventListener('click', (e) => {
      const botBtn = e.target.closest('[data-open-bot-chat]');
      if (botBtn) {
        setActiveBotId(botBtn.dataset.openBotChat, false);
        switchTab('chat');
        $('#chat-input')?.focus();
      }
    });
    $('#bolt-sites-list')?.addEventListener('click', (e) => {
      const prevBtn = e.target.closest('[data-bolt-inline-preview]');
      if (prevBtn) return openBoltInlinePreview(prevBtn.dataset.boltInlinePreview, 'desktop');
      const depBtn = e.target.closest('[data-bolt-deploy]');
      if (depBtn) return deployBoltSite(depBtn.dataset.boltDeploy, depBtn);
      const botBtn = e.target.closest('[data-bolt-open-bot]');
      if (botBtn) {
        setActiveBotId(botBtn.dataset.boltOpenBot, false);
        switchTab('chat');
        $('#chat-input')?.focus();
        return;
      }
      const wbBtn = e.target.closest('[data-bolt-workbench]');
      if (wbBtn) return sendSiteToBoltWorkbench(wbBtn.dataset.boltWorkbench);
      const delBtn = e.target.closest('[data-bolt-delete]');
      if (delBtn) return deleteBoltSite(delBtn.dataset.boltDelete);
    });
    $('#copy-tailscale-btn')?.addEventListener('click', () => {
      copyText(state.tailscaleUrl, 'Tailscale Phone URL copied');
    });
    $('#comfy-render-form')?.addEventListener('submit', (e) => {
      e.preventDefault();
      submitComfyRender();
    });

    // 1-Tap Quick Macros
    $('#macros-grid')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-macro-id]');
      if (btn) runQuickMacro(btn.dataset.macroId);
    });

    // 1-Tap Host Controls & Retire Grok Bot confirm prompt
    $('#host-controls-grid')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-host-action]');
      if (!btn) return;
      const actionId = btn.dataset.hostAction;
      if (btn.dataset.confirmRequired === 'true') {
        state.pendingHostAction = actionId;
        $('#host-action-confirm')?.classList.remove('is-hidden');
        return;
      }
      executeHostAction(actionId);
    });

    $('#host-confirm-yes')?.addEventListener('click', () => {
      if (state.pendingHostAction) {
        executeHostAction(state.pendingHostAction);
      }
    });

    $('#host-confirm-no')?.addEventListener('click', () => {
      state.pendingHostAction = null;
      $('#host-action-confirm')?.classList.add('is-hidden');
    });
  }

  function registerServiceWorker() {
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('/sw.js').catch(() => {});
    }
  }

  // --------------------------------------------------------------------------
  // 02 · PROJECT BOTS & BOT-TAGGED MEMORIES
  // --------------------------------------------------------------------------

  let lastScannedProjects = [];

  function setActiveBotId(botId, silent = false) {
    state.activeBotId = botId || '';
    try {
      if (state.activeBotId) localStorage.setItem('zoth_bot_active_bot_id_v1', state.activeBotId);
      else localStorage.removeItem('zoth_bot_active_bot_id_v1');
    } catch {}
    renderChatBotBar();
    if (!silent) {
      const b = state.bots.find((x) => x.id === state.activeBotId);
      if (b) toast(`Active Bot: ${b.name} (${b.memory_tag})`);
    }
  }

  function renderChatBotBar() {
    const sel = $('#chat-bot-select');
    const toggleBtn = $('#chat-autobot-toggle');
    const chip = $('#chat-bot-memory-chip');
    if (sel) {
      const opts = ['<option value="">Global Deck (Auto-detect projects)</option>'];
      (state.bots || []).forEach((b) => {
        const selected = b.id === state.activeBotId ? ' selected' : '';
        opts.push(
          `<option value="${escapeHtml(b.id)}"${selected}>${escapeHtml(b.name)} (${escapeHtml(b.memory_tag)} · ${Number(b.memory_count || 0)} mems)</option>`
        );
      });
      sel.innerHTML = opts.join('');
      sel.value = state.bots.some((b) => b.id === state.activeBotId) ? state.activeBotId : '';
    }
    if (toggleBtn) {
      toggleBtn.textContent = state.autoBotEnabled ? 'Auto-Bot: ON' : 'Auto-Bot: OFF';
      toggleBtn.classList.toggle('is-active', Boolean(state.autoBotEnabled));
      toggleBtn.setAttribute('aria-pressed', state.autoBotEnabled ? 'true' : 'false');
    }
    if (chip) {
      const active = state.bots.find((b) => b.id === state.activeBotId);
      chip.classList.toggle('is-hidden', !active);
      if (active) {
        chip.textContent = `${active.memory_tag} · ${Number(active.memory_count || 0)} mems`;
      }
    }
  }

  async function toggleAutoBot() {
    const next = !state.autoBotEnabled;
    try {
      const res = await apiJson('/api/bots/settings', {
        method: 'POST',
        body: { auto_bot_enabled: next }
      });
      state.autoBotEnabled = Boolean(res.auto_bot_enabled);
      renderChatBotBar();
      try {
        window.ZothNative?.syncBotShortcuts?.(JSON.stringify(state.bots.slice(0, 4)));
      } catch {}
      toast(`Auto-Bot ${state.autoBotEnabled ? 'enabled' : 'paused'}`);
    } catch (err) {
      toast(`Failed to update Auto-Bot: ${err.message}`);
    }
  }

  // --------------------------------------------------------------------------
  // AutoBot Context-Window Governor Integration (:8192 via /api/autobot/*)
  // --------------------------------------------------------------------------

  function fmtAutoBotEta(mins, turns) {
    if (mins == null || Number.isNaN(Number(mins))) return 'ETA STABLE';
    const m = Number(mins);
    const tStr = turns != null && !Number.isNaN(Number(turns)) ? ` · ~${Math.round(Number(turns))}t` : '';
    if (m < 1) return `<1m${tStr}`;
    if (m >= 60) return `ETA ${(m / 60).toFixed(1)}h`;
    return `ETA ${m.toFixed(m < 10 ? 1 : 0)}m${tStr}`;
  }

  function fmtAutoBotTokRate(vel) {
    const n = Number(vel || 0);
    if (n <= 0) return '';
    return n >= 1000 ? `${(n / 1000).toFixed(1)}k/m` : `${Math.round(n)}/m`;
  }

  function renderAutoBotHandoffs(handoffs) {
    const host = $('#autobot-handoffs-list');
    if (!host) return;
    const list = Array.isArray(handoffs) ? handoffs : [];
    if (!list.length) {
      host.classList.add('is-hidden');
      host.innerHTML = '';
      return;
    }
    host.classList.remove('is-hidden');
    host.innerHTML = list.map((h) => {
      const rts = Array.isArray(h.runtimes) ? h.runtimes : [];
      const rtChain = rts.map((r) => String(r).toUpperCase()).join(' ↔ ') || 'MULTI-AGENT';
      const fillPct = Math.round(Number(h.max_context_fill_pct || 0));
      const etaMin = h.min_eta_minutes;
      const etaTurns = h.min_turns_to_compaction;
      const urg = String(h.urgency || (h.pre_compaction_rescue || fillPct >= 68 ? 'CRITICAL' : (fillPct >= 45 || (etaMin != null && Number(etaMin) <= 30) ? 'WARNING' : 'NOMINAL'))).toUpperCase();
      const alertCls = urg === 'CRITICAL' ? 'autobot-handoff-alert--critical' : (urg === 'WARNING' ? 'autobot-handoff-alert--warning' : '');
      const etaCls = urg === 'CRITICAL' ? 'autobot-eta-pill--critical' : (urg === 'WARNING' ? 'autobot-eta-pill--warning' : 'autobot-eta-pill--healthy');
      const etaText = h.pre_compaction_rescue
        ? `⚡ RESCUE ${fillPct}% CTX`
        : `${fmtAutoBotEta(etaMin, etaTurns)} · ${fillPct}% CTX`;
      const action = String(h.unify_action || (h.matched_bot ? 'EVOLVE_BOT' : 'FORGE_BOT'));
      const btnLabel = h.matched_bot
        ? `⇄ Unify & Evolve '${h.matched_bot.name || h.name}'`
        : '⇄ Unify into Shared Project Bot';
      const memberChips = Array.isArray(h.sessions) && h.sessions.length
        ? h.sessions.map((ms) => {
            const mrt = String(ms.runtime || '').toLowerCase();
            const mrtCls = mrt === 'muse' ? 'autobot-rt-pill--muse' : '';
            const mEta = ms.est_minutes_to_compaction != null ? ` · ${Number(ms.est_minutes_to_compaction).toFixed(0)}m` : '';
            return `<span class="autobot-rt-pill ${mrtCls}">${escapeHtml(mrt.toUpperCase())} ${Math.round(Number(ms.fill_pct || 0))}%${mEta}</span>`;
          }).join('')
        : rts.map((r) => `<span class="autobot-rt-pill ${String(r).toLowerCase() === 'muse' ? 'autobot-rt-pill--muse' : ''}">${escapeHtml(String(r).toUpperCase())}</span>`).join('');

      return `
        <article class="autobot-handoff-alert ${alertCls}">
          <div class="autobot-handoff-main">
            <div class="autobot-handoff-top">
              <span class="autobot-rt-pill autobot-rt-pill--handoff">CROSS-AGENT HANDOFF · ${escapeHtml(rtChain)}</span>
              <span class="autobot-eta-pill ${etaCls}">${escapeHtml(etaText)}</span>
              ${h.max_burn_tok_per_min ? `<span class="autobot-eta-pill">${escapeHtml(fmtAutoBotTokRate(h.max_burn_tok_per_min))}</span>` : ''}
            </div>
            <div class="autobot-handoff-title">${escapeHtml(h.name || h.entity || 'Shared Project')} <span class="autobot-handoff-summary">(${h.session_count || rts.length} active windows)</span></div>
            <div class="autobot-handoff-summary">${escapeHtml(h.summary || `Unify ${rtChain} context under shared Project Bot memory.`)}</div>
            <div class="autobot-handoff-runtimes">${memberChips}</div>
          </div>
          <div class="autobot-handoff-actions">
            <button
              type="button"
              class="btn-primary ghost-btn--sm autobot-unify-btn"
              data-ab-unify="1"
              data-ab-unify-session="${escapeHtml(h.top_session_id || '')}"
              data-ab-unify-entity="${escapeHtml(h.entity || '')}"
              data-ab-unify-name="${escapeHtml(h.name || h.entity || '')}"
              data-ab-unify-runtimes="${escapeHtml(rts.join(','))}"
              data-ab-unify-action="${escapeHtml(action)}"
              data-ab-unify-eta="${etaMin != null ? escapeHtml(String(etaMin)) : ''}"
              data-ab-unify-fill="${escapeHtml(String(fillPct))}"
            >${escapeHtml(btnLabel)}</button>
          </div>
        </article>
      `;
    }).join('');
  }

  async function unifyCrossAgentHandoff(btn) {
    if (!btn) return;
    const origText = btn.textContent;
    btn.disabled = true;
    btn.textContent = 'Unifying…';
    try {
      const runtimes = (btn.dataset.abUnifyRuntimes || '').split(',').map((s) => s.trim()).filter(Boolean);
      const body = {
        top_session_id: btn.dataset.abUnifySession || '',
        entity: btn.dataset.abUnifyEntity || '',
        name: btn.dataset.abUnifyName || '',
        runtimes,
        action: btn.dataset.abUnifyAction || 'FORGE_BOT',
      };
      if (btn.dataset.abUnifyEta) body.min_eta_minutes = Number(btn.dataset.abUnifyEta);
      if (btn.dataset.abUnifyFill) body.max_context_fill_pct = Number(btn.dataset.abUnifyFill);

      const res = await apiJson('/api/autobot/handoffs/unify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      if (!res?.ok) throw new Error(res?.error || 'unify_failed');
      const rtLabel = (res.runtimes || runtimes).map((r) => String(r).toUpperCase()).join(' ↔ ') || 'Multi-Agent';
      toast(`Unified ${rtLabel} into Shared Project Bot '${res.bot?.name || body.name}'`);
      await Promise.all([loadBots(false), loadAutoBotGovernor(true)]);
      if (res.bot?.id) {
        await selectBotDetail(res.bot.id);
      }
    } catch (err) {
      toast(`Handoff unification failed: ${err.message}`);
      btn.disabled = false;
      btn.textContent = origText;
    }
  }

  async function loadAutoBotGovernor(refresh = false) {
    const pill = $('#autobot-gov-status-pill');
    const listEl = $('#autobot-windows-list');
    const openLink = $('#autobot-gov-open-link');
    if (!pill || !listEl) return;
    if (openLink && isRemoteTailnet()) openLink.classList.add('is-hidden');

    try {
      const data = await apiJson(`/api/autobot/overview${refresh ? '?refresh=1' : ''}`);
      if (!data || !data.online) {
        pill.textContent = 'OFFLINE';
        pill.className = 'status-pill is-err';
        $('#ab-kpi-windows').textContent = '0';
        $('#ab-kpi-handoffs').textContent = '0';
        $('#ab-kpi-actionable').textContent = '0';
        $('#ab-kpi-health').textContent = '—';
        renderAutoBotHandoffs([]);
        listEl.innerHTML = '<div class="empty-inline">Zoth AutoBot Governor (:8192) is currently offline. Start or restart <code>zoth-autobot.service</code> from System → Host Controls.</div>';
        return;
      }

      const s = data.summary || {};
      const pol = data.policy || {};
      const rt = s.runtime_counts || {};
      const mode = String(pol.mode || 'copilot').toLowerCase();
      pill.textContent = `AUTOBOT v${data.version || '2.2.0'} · LIVE`;
      pill.className = 'status-pill is-ok';

      $$('#autobot-gov-mode-group [data-autobot-mode]').forEach((btn) => {
        btn.classList.toggle('is-active', btn.dataset.autobotMode === mode);
      });

      $('#ab-kpi-windows').textContent = `${s.total_sessions ?? 0} (${rt.agy || 0}A · ${rt.hermes || 0}H · ${rt.muse || 0}M)`;
      $('#ab-kpi-handoffs').textContent = `${s.cross_agent_handoffs ?? 0} active`;
      $('#ab-kpi-actionable').textContent = `${s.forge_ready || 0}F · ${s.evolve_ready || 0}E · ${s.incubating || 0}I`;
      $('#ab-kpi-health').textContent = `${s.fleet_health_score ?? 100}/100`;

      renderAutoBotHandoffs(data.handoffs || []);

      const rows = Array.isArray(data.top_sessions) ? data.top_sessions : (Array.isArray(data.sessions) ? data.sessions : []);
      const primaries = rows.filter((v) => !v.is_subagent);
      const visible = primaries.slice(0, 3);
      // Always surface the top Meta Muse Code window if present so all 3 runtimes remain visible
      const topMuse = (Array.isArray(data.sessions) ? data.sessions : rows).find((v) => v.runtime === 'muse' && !v.is_subagent);
      if (topMuse && !visible.some((v) => v.session_id === topMuse.session_id)) {
        visible.push(topMuse);
      } else if (primaries.length > 3 && visible.length < 4) {
        visible.push(primaries[3]);
      }
      if (!visible.length) {
        listEl.innerHTML = '<div class="empty-inline">No active AGY, Hermes, or Meta Muse Code context windows detected right now.</div>';
        return;
      }

      listEl.innerHTML = visible.map((v) => {
        const cw = v.context_window || {};
        const fillPct = Math.round(Number(cw.fill_pct || 0));
        const rtName = String(v.runtime || 'agy').toLowerCase();
        const rtCls = rtName === 'muse' ? 'autobot-rt-pill--muse' : '';
        const handoffBadge = v.handoff?.cross_agent
          ? `<span class="autobot-rt-pill autobot-rt-pill--handoff">${escapeHtml((v.handoff.runtimes || []).map((r) => r.toUpperCase()).join('↔'))}</span>`
          : '';
        const decCls = (v.decision === 'FORGE_BOT' || v.decision === 'EVOLVE_BOT') ? 'autobot-rt-pill--forge' : '';
        const etaMin = cw.est_minutes_to_compaction;
        const etaUrg = (v.pre_compaction_rescue || fillPct >= 68 || (etaMin != null && Number(etaMin) <= 10))
          ? 'critical'
          : ((fillPct >= 45 || (etaMin != null && Number(etaMin) <= 30)) ? 'warning' : 'healthy');
        const etaLabel = v.pre_compaction_rescue ? `⚡ RESCUE ${fillPct}%` : fmtAutoBotEta(etaMin, cw.est_turns_to_compaction);
        const burnStr = fmtAutoBotTokRate(cw.velocity_per_min);
        const canForge = Boolean(v.blueprint) && !v.already_forged && ['FORGE_BOT', 'EVOLVE_BOT', 'INCUBATING'].includes(v.decision);
        const dom = v.focus?.dominant_entity || 'general';
        const subInfo = (v.telemetry?.subagent_count || 0) > 0 ? ` · ${v.telemetry.subagent_count} sub` : '';
        return `
          <article class="autobot-win-row">
            <div class="autobot-win-main">
              <div class="autobot-win-tags">
                <span class="autobot-rt-pill ${rtCls}">${escapeHtml(rtName)}${v.is_active ? ' · LIVE' : ''}</span>
                ${handoffBadge}
                <span class="autobot-rt-pill ${decCls}">${escapeHtml(v.decision || 'OBSERVE')}</span>
                <span class="autobot-eta-pill autobot-eta-pill--${etaUrg}">${escapeHtml(etaLabel)}</span>
                ${v.blueprint?.archetype_label ? `<span class="autobot-rt-pill">${escapeHtml(v.blueprint.archetype_label)}</span>` : ''}
              </div>
              <div class="autobot-win-title">${escapeHtml(v.title || v.session_id)}</div>
              <div class="autobot-win-meta">CTX ${fillPct}%${burnStr ? ` (${burnStr})` : ''} · Focus: ${escapeHtml(dom)} · Score ${Number(v.composite_score || 0).toFixed(2)}${subInfo}</div>
            </div>
            <div class="autobot-win-actions">
              ${canForge ? `<button type="button" class="btn-primary ghost-btn--sm" data-ab-forge="${escapeHtml(v.session_id)}">${v.decision === 'EVOLVE_BOT' ? 'Evolve Bot' : 'Forge Bot'}</button>` : ''}
              ${canForge ? `<button type="button" class="ghost-btn ghost-btn--sm" data-ab-dismiss="${escapeHtml(v.session_id)}" data-ab-entity="${escapeHtml(dom)}" title="Dismiss as over-bot &amp; calibrate threshold">Dismiss</button>` : ''}
            </div>
          </article>
        `;
      }).join('');
    } catch (err) {
      pill.textContent = 'ERR';
      pill.className = 'status-pill is-err';
      renderAutoBotHandoffs([]);
      listEl.innerHTML = `<div class="empty-inline">AutoBot Governor probe failed: ${escapeHtml(err.message)}</div>`;
    }
  }

  async function setAutoBotMode(mode) {
    try {
      const res = await apiJson('/api/autobot/policy', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode })
      });
      if (!res?.ok) throw new Error(res?.error || 'policy_update_failed');
      toast(`AutoBot Governor mode → ${mode.toUpperCase()}`);
      await loadAutoBotGovernor(false);
    } catch (err) {
      toast(`Failed to update AutoBot mode: ${err.message}`);
    }
  }

  async function forgeFromAutoBot(sessionId) {
    try {
      const res = await apiJson('/api/autobot/forge', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: sessionId })
      });
      if (!res?.ok) throw new Error(res?.error || 'forge_failed');
      toast(`AutoBot forged/evolved '${res.bot?.name || sessionId}' into Project Bots`);
      await Promise.all([loadBots(true), loadAutoBotGovernor(true)]);
    } catch (err) {
      toast(`AutoBot forge failed: ${err.message}`);
    }
  }

  async function dismissAutoBotCandidate(sessionId, entity) {
    try {
      const res = await apiJson('/api/autobot/feedback', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ feedback_type: 'dismiss_overbot', session_id: sessionId, entity })
      });
      if (!res?.ok) throw new Error(res?.error || 'feedback_failed');
      toast(`Calibrated Over-Bot guard & snoozed '${entity || sessionId}'`);
      await loadAutoBotGovernor(true);
    } catch (err) {
      toast(`AutoBot feedback failed: ${err.message}`);
    }
  }

  async function loadBots(refreshDetail = true) {
    try {
      const data = await apiJson('/api/bots');
      state.bots = Array.isArray(data.bots) ? data.bots : [];
      state.autoBotEnabled = Boolean(data.auto_bot_enabled ?? true);
      if (state.activeBotId && !state.bots.some((b) => b.id === state.activeBotId)) {
        state.activeBotId = '';
      }
      renderChatBotBar();
      try {
        window.ZothNative?.syncBotShortcuts?.(JSON.stringify(state.bots.slice(0, 4)));
      } catch {}
      const countEl = $('#bots-count');
      if (countEl) countEl.textContent = String(state.bots.length);

      const list = $('#bots-list');
      if (list) {
        if (!state.bots.length) {
          list.innerHTML = '<div class="empty-inline">No Project Bots yet. Chat with Auto-Bot ON, build a Bolt Local Business site, or tap Scan ~/NullAITech.</div>';
        } else {
          list.innerHTML = state.bots.map((b) => `
            <article class="bot-card${state.selectedBotDetail?.id === b.id ? ' is-selected' : ''}" data-bot-id="${escapeHtml(b.id)}">
              <div class="bot-card-top">
                <span class="bot-card-title">
                  <span class="bot-swatch" style="background:${escapeHtml(b.color || '#0E4B39')};border-color:${escapeHtml(b.accent_color || '#D4AF37')}"></span>
                  <span>${escapeHtml(b.name)}</span>
                </span>
                <span class="bot-tag-code">${escapeHtml(b.memory_tag)}</span>
              </div>
              <div class="list-card-sub">${escapeHtml(b.tagline || b.domain || b.project_path || 'Dedicated project bot')}</div>
              <div class="bot-card-foot">
                <div class="list-card-meta">
                  <span>${Number(b.memory_count || 0)} ${Number(b.memory_count || 0) === 1 ? 'memory' : 'memories'} (${Number(b.pinned_memory_count || 0)} pinned)</span>
                  ${b.auto_created ? '<span class="count-pill">AUTO</span>' : ''}
                </div>
                <button type="button" class="ghost-btn ghost-btn--sm" data-bot-quick-chat="${escapeHtml(b.id)}">Chat →</button>
              </div>
            </article>
          `).join('');
        }
      }
      if (refreshDetail && state.selectedBotDetail) {
        await selectBotDetail(state.selectedBotDetail.id);
      }
    } catch (err) {
      const list = $('#bots-list');
      if (list) list.innerHTML = `<div class="empty-inline">Unable to load Project Bots: ${escapeHtml(err.message)}</div>`;
    }
  }

  async function selectBotDetail(botId) {
    try {
      const res = await apiJson(`/api/bots/${encodeURIComponent(botId)}`);
      const b = res.bot;
      if (!b) return;
      state.selectedBotDetail = b;
      $('#bot-empty-state')?.classList.add('is-hidden');
      $('#bot-workspace')?.classList.remove('is-hidden');
      $('#bot-detail-tag').textContent = `${b.memory_tag} · ${(b.default_engine || 'hermes').toUpperCase()}`;
      $('#bot-detail-name').textContent = b.name;
      const metaParts = [];
      if (b.domain) metaParts.push(`Domain: https://${b.domain}/`);
      if (b.project_path) metaParts.push(`Path: ${b.project_path}`);
      if (b.tagline) metaParts.push(b.tagline);
      $('#bot-detail-meta').textContent = metaParts.join(' · ');
      renderBotMemories(b.memories || [], $('#bot-memory-search')?.value || '');
      $$('#bots-list .bot-card').forEach((c) => c.classList.toggle('is-selected', c.dataset.botId === b.id));
    } catch (err) {
      toast(`Failed to load bot: ${err.message}`);
    }
  }

  function renderBotMemories(memories, filterQuery = '') {
    const list = $('#bot-memory-list');
    if (!list) return;
    const q = (filterQuery || '').trim().toLowerCase();
    const filtered = q
      ? memories.filter((m) => `${m.content || ''} ${m.kind || ''} ${m.tag || ''}`.toLowerCase().includes(q))
      : memories;
    if (!filtered.length) {
      list.innerHTML = `<div class="empty-inline">${q ? 'No tagged memories match that filter.' : 'No tagged memories yet. Add one above or chat as this bot.'}</div>`;
      return;
    }
    list.innerHTML = filtered.map((m) => `
      <article class="memory-card${m.pinned ? ' is-pinned' : ''}">
        <div class="memory-card-head">
          <span><code>${escapeHtml(m.tag || '')}</code> · <strong>${escapeHtml((m.kind || 'fact').toUpperCase())}</strong> · ${escapeHtml(formatTime(m.created_at))}</span>
          <div style="display:flex;gap:6px;">
            <button type="button" class="ghost-btn ghost-btn--sm" data-pin-mem="${escapeHtml(m.id)}">${m.pinned ? 'Unpin' : 'Pin'}</button>
            <button type="button" class="ghost-btn ghost-btn--sm" data-del-mem="${escapeHtml(m.id)}">✕</button>
          </div>
        </div>
        <div class="memory-card-body">${escapeHtml(m.content || '')}</div>
      </article>
    `).join('');
  }

  async function createNewProjectBot() {
    const name = ($('#bot-new-name')?.value || '').trim();
    if (!name) return;
    try {
      const res = await apiJson('/api/bots', {
        method: 'POST',
        body: {
          name,
          domain: ($('#bot-new-domain')?.value || '').trim(),
          project_path: ($('#bot-new-path')?.value || '').trim(),
          default_engine: $('#bot-new-engine')?.value || 'hermes',
          default_model: ($('#bot-new-model')?.value || '').trim(),
          tagline: ($('#bot-new-tagline')?.value || '').trim(),
          initial_memory: ($('#bot-new-memory')?.value || '').trim()
        }
      });
      $('#bot-create-form')?.reset();
      $('#bot-create-card')?.classList.add('is-hidden');
      await loadBots(false);
      if (res.bot?.id) await selectBotDetail(res.bot.id);
      toast(`Project Bot ready: ${res.bot?.name || name}`);
    } catch (err) {
      toast(`Create bot failed: ${err.message}`);
    }
  }

  async function scanWorkspaceForBots() {
    const card = $('#bots-scan-card');
    const list = $('#bots-scan-list');
    if (!card || !list) return;
    card.classList.remove('is-hidden');
    list.innerHTML = '<div class="empty-inline">Scanning ~/NullAITech projects…</div>';
    try {
      const data = await apiJson('/api/bots/scan');
      lastScannedProjects = Array.isArray(data.projects) ? data.projects : [];
      if (!lastScannedProjects.length) {
        list.innerHTML = '<div class="empty-inline">No workspace projects detected.</div>';
        return;
      }
      list.innerHTML = lastScannedProjects.map((p, idx) => `
        <div class="scan-project-tile">
          <div>
            <div class="bot-card-title">
              <span class="bot-swatch" style="background:${escapeHtml(p.color || '#0E4B39')};border-color:${escapeHtml(p.accent_color || '#D4AF37')}"></span>
              <span>${escapeHtml(p.name)}</span>
            </div>
            <div class="list-card-sub">${escapeHtml(p.domain || p.project_path)}</div>
          </div>
          <button type="button" class="${p.already_bot ? 'ghost-btn ghost-btn--sm' : 'btn-primary'}" data-promote-project="${idx}" ${p.already_bot ? 'disabled' : ''}>
            ${p.already_bot ? '✓ Bot Active' : '+ Make Bot'}
          </button>
        </div>
      `).join('');
    } catch (err) {
      list.innerHTML = `<div class="empty-inline">Scan failed: ${escapeHtml(err.message)}</div>`;
    }
  }

  async function promoteScannedProject(idx) {
    const proj = lastScannedProjects[idx];
    if (!proj) return;
    try {
      const res = await apiJson('/api/bots', {
        method: 'POST',
        body: {
          id: proj.id,
          name: proj.name,
          tagline: proj.tagline,
          project_path: proj.project_path,
          domain: proj.domain,
          color: proj.color,
          accent_color: proj.accent_color,
          auto_created: true,
          initial_memory: `Promoted from workspace scan (${proj.project_path}${proj.domain ? ` · https://${proj.domain}/` : ''}).`
        }
      });
      await loadBots(false);
      if (res.bot?.id) await selectBotDetail(res.bot.id);
      scanWorkspaceForBots();
      toast(`Created ${proj.name} Bot (${res.bot?.memory_tag})`);
    } catch (err) {
      toast(`Promote failed: ${err.message}`);
    }
  }

  async function addBotMemoryFromForm() {
    if (!state.selectedBotDetail) return;
    const inp = $('#bot-memory-input');
    const content = (inp?.value || '').trim();
    if (!content) return;
    try {
      await apiJson(`/api/bots/${encodeURIComponent(state.selectedBotDetail.id)}/memories`, {
        method: 'POST',
        body: {
          content,
          kind: $('#bot-memory-kind')?.value || 'fact',
          pinned: Boolean($('#bot-memory-pin')?.checked)
        }
      });
      if (inp) inp.value = '';
      await loadBots(true);
      toast(`Tagged memory saved (${state.selectedBotDetail.memory_tag})`);
    } catch (err) {
      toast(`Save memory failed: ${err.message}`);
    }
  }

  async function togglePinBotMemory(memId) {
    if (!state.selectedBotDetail) return;
    try {
      await apiJson(`/api/bots/${encodeURIComponent(state.selectedBotDetail.id)}/memories/${encodeURIComponent(memId)}/pin`, {
        method: 'POST',
        body: {}
      });
      await loadBots(true);
    } catch (err) {
      toast(`Pin update failed: ${err.message}`);
    }
  }

  async function deleteBotMemoryItem(memId) {
    if (!state.selectedBotDetail) return;
    try {
      await apiJson(`/api/bots/${encodeURIComponent(state.selectedBotDetail.id)}/memories/${encodeURIComponent(memId)}`, {
        method: 'DELETE'
      });
      await loadBots(true);
      toast('Memory deleted');
    } catch (err) {
      toast(`Delete failed: ${err.message}`);
    }
  }

  async function syncSelectedBotToVault() {
    if (!state.selectedBotDetail) return;
    const btn = $('#bot-sync-vault-btn');
    if (btn) {
      btn.disabled = true;
      btn.textContent = 'Syncing…';
    }
    try {
      const res = await apiJson(`/api/bots/${encodeURIComponent(state.selectedBotDetail.id)}/sync-vault`, {
        method: 'POST',
        body: {}
      });
      toast(res.message || `Synced ${state.selectedBotDetail.memory_tag} to Chronicle Vault`);
    } catch (err) {
      toast(`Vault sync failed: ${err.message}`);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = 'Sync Vault';
      }
    }
  }

  async function deleteSelectedBot() {
    if (!state.selectedBotDetail) return;
    const id = state.selectedBotDetail.id;
    try {
      await apiJson(`/api/bots/${encodeURIComponent(id)}`, { method: 'DELETE' });
      state.selectedBotDetail = null;
      $('#bot-workspace')?.classList.add('is-hidden');
      $('#bot-empty-state')?.classList.remove('is-hidden');
      await loadBots(false);
      toast('Project Bot deleted');
    } catch (err) {
      toast(`Delete failed: ${err.message}`);
    }
  }

  // --------------------------------------------------------------------------
  // 03 · ZOTH BOLT (REAL bolt.diy :5173 + ONE-SHOT LOCAL BUSINESS NETLIFY)
  // --------------------------------------------------------------------------

  async function loadBolt() {
    try {
      const data = await apiJson('/api/bolt/status');
      state.boltStatus = data;
      state.boltSites = Array.isArray(data.sites) ? data.sites : [];

      const pill = $('#bolt-engine-pill');
      const boltOnline = Boolean(data.bolt?.online && data.bolt?.is_bolt_diy);
      if (pill) {
        pill.textContent = boltOnline ? 'BOLT.DIY LIVE' : 'BOLT OFFLINE';
        pill.className = `status-pill ${boltOnline ? 'is-ok' : 'is-err'}`;
      }
      const nPill = $('#bolt-netlify-pill');
      if (nPill) {
        nPill.textContent = data.netlify_cli?.logged_in ? 'Netlify Ready' : 'Netlify CLI';
      }
      const link = $('#bolt-open-workbench-link');
      if (link && data.bolt) {
        link.href = (isRemoteTailnet() && data.bolt.tailscale_url) ? data.bolt.tailscale_url : (data.bolt.url || 'http://127.0.0.1:5173');
      }

      renderBoltSites();
    } catch (err) {
      const pill = $('#bolt-engine-pill');
      if (pill) {
        pill.textContent = 'UNREACHABLE';
        pill.className = 'status-pill is-err';
      }
    }
  }

  function renderBoltSites() {
    const countEl = $('#bolt-sites-count');
    const list = $('#bolt-sites-list');
    if (countEl) countEl.textContent = String(state.boltSites.length);
    if (!list) return;
    if (!state.boltSites.length) {
      list.innerHTML = '<div class="empty-inline">No one-shot local business sites generated yet. Fill in company name, colors, and tagline to synthesize one.</div>';
      return;
    }
    list.innerHTML = state.boltSites.map((s) => `
      <article class="bolt-site-card">
        <div class="bot-card-top">
          <span class="bot-card-title">
            <span class="bot-swatch" style="background:${escapeHtml(s.primaryColor)};border-color:${escapeHtml(s.accentColor)}"></span>
            <span>${escapeHtml(s.companyName)}</span>
          </span>
          <span class="count-pill">${escapeHtml(s.category || 'local')}</span>
        </div>
        <div class="list-card-sub">${escapeHtml(s.tagline || s.city || '')}</div>
        ${s.live_url ? `<a class="site-url" href="${escapeHtml(s.live_url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(s.live_url)}</a>` : ''}
        <div class="bolt-site-actions">
          <button type="button" class="ghost-btn ghost-btn--sm" data-bolt-inline-preview="${escapeHtml(s.slug)}">Live Preview</button>
          <a class="ghost-btn ghost-btn--sm" href="${escapeHtml(s.preview_url)}" target="_blank" rel="noopener noreferrer">Tab</a>
          ${s.has_flyer ? `<a class="ghost-btn ghost-btn--sm" href="${escapeHtml(s.flyer_url)}" target="_blank" rel="noopener noreferrer">Flyer</a>` : ''}
          <button type="button" class="btn-primary" style="padding:6px 12px;font-size:12px;" data-bolt-deploy="${escapeHtml(s.slug)}">${s.live_url ? 'Redeploy Netlify' : 'Deploy Netlify'}</button>
          ${s.bot_id ? `<button type="button" class="ghost-btn ghost-btn--sm" data-bolt-open-bot="${escapeHtml(s.bot_id)}">Chat Bot</button>` : ''}
          ${s.workbench_prompt ? `<button type="button" class="ghost-btn ghost-btn--sm" data-bolt-workbench="${escapeHtml(s.slug)}" title="Send prompt to bolt.diy">Bolt IDE</button>` : ''}
          <button type="button" class="ghost-btn ghost-btn--sm" data-bolt-delete="${escapeHtml(s.slug)}" title="Delete generated site">✕</button>
        </div>
      </article>
    `).join('');
  }

  async function submitBoltLocalBusiness(deployToNetlify) {
    const companyName = ($('#bolt-company-name')?.value || '').trim();
    const tagline = ($('#bolt-tagline')?.value || '').trim();
    if (!companyName) {
      toast('Enter a company name first');
      return;
    }

    const rawServices = ($('#bolt-services')?.value || '').trim();
    const services = rawServices
      ? rawServices.split('\n').map((l) => l.trim()).filter(Boolean).map((line) => {
          const [n, p, s] = line.split('|').map((x) => x.trim());
          return {
            name: n || 'Core Service',
            price: Number(String(p || '').replace(/[^0-9.]/g, '')) || 95,
            unit: 'flat rate',
            summary: s || 'Straightforward local service with upfront pricing.'
          };
        })
      : undefined;

    const genBtn = $('#bolt-generate-btn');
    const depBtn = $('#bolt-deploy-btn');
    const box = $('#bolt-result-box');
    if (genBtn) genBtn.disabled = true;
    if (depBtn) depBtn.disabled = true;
    if (box) {
      box.className = 'inline-result';
      box.textContent = deployToNetlify
        ? `Synthesizing ${companyName} via Zoth Bolt (bolt.diy) & deploying to Netlify…`
        : `Synthesizing ${companyName} via Zoth Bolt (bolt.diy)…`;
    }

    try {
      const res = await apiJson('/api/bolt/local-business', {
        method: 'POST',
        body: {
          companyName,
          tagline,
          primaryColor: ($('#bolt-primary-hex')?.value || '#0E4B39').trim(),
          accentColor: ($('#bolt-accent-hex')?.value || '#D6A24A').trim(),
          category: $('#bolt-category')?.value || 'home-services',
          heroStyle: $('#bolt-hero-style')?.value || 'editorial-light',
          city: ($('#bolt-city')?.value || 'Virginia Beach, VA').trim(),
          zip: ($('#bolt-zip')?.value || '23451').trim(),
          phone: ($('#bolt-phone')?.value || '').trim(),
          email: ($('#bolt-email')?.value || '').trim(),
          siteName: ($('#bolt-site-name')?.value || '').trim(),
          neighborhoods: ($('#bolt-neighborhoods')?.value || '').trim(),
          heroImageUrl: ($('#bolt-hero-image')?.value || '').trim(),
          services,
          deploy: deployToNetlify,
          auto_create_bot: Boolean($('#bolt-auto-bot')?.checked ?? true)
        }
      });

      if (box) {
        box.className = 'inline-result is-ok';
        const parts = [
          `<strong>✓ ${escapeHtml(companyName)} synthesized via ${escapeHtml(res.engine || 'bolt.diy')}</strong> (${(res.files || []).length} files saved)`,
          `<a href="${escapeHtml(res.preview_url)}" target="_blank" rel="noopener noreferrer">Open Live Preview &rarr;</a>${res.has_flyer ? ` · <a href="${escapeHtml(res.flyer_url)}" target="_blank" rel="noopener noreferrer">Printable Flyer &rarr;</a>` : ''}`
        ];
        if (res.live_url) {
          parts.push(`Live Netlify: <a href="${escapeHtml(res.live_url)}" target="_blank" rel="noopener noreferrer"><strong>${escapeHtml(res.live_url)}</strong></a>`);
        } else if (deployToNetlify && res.deploy && !res.deploy.ok) {
          parts.push(`Deploy warning: ${escapeHtml(res.deploy.error || 'failed')}`);
        }
        if (res.bot?.id) {
          parts.push(`<button type="button" class="ghost-btn ghost-btn--sm" data-open-bot-chat="${escapeHtml(res.bot.id)}">🤖 Chat as ${escapeHtml(res.bot.name)} (${escapeHtml(res.bot.memory_tag)})</button>`);
        }
        box.innerHTML = parts.join('<br>');
      }
      await Promise.allSettled([loadBolt(), loadBots(false)]);
      toast(res.live_url ? `Live on Netlify: ${res.live_url}` : `${companyName} ready for preview`);
    } catch (err) {
      if (box) {
        box.className = 'inline-result is-err';
        box.textContent = `Generation failed: ${err.message}`;
      }
      toast(`Bolt Factory error: ${err.message}`);
    } finally {
      if (genBtn) genBtn.disabled = false;
      if (depBtn) depBtn.disabled = false;
    }
  }

  async function deployBoltSite(slug, btnEl) {
    if (btnEl) {
      btnEl.disabled = true;
      btnEl.textContent = 'Deploying…';
    }
    try {
      const res = await apiJson(`/api/bolt/deploy/${encodeURIComponent(slug)}`, {
        method: 'POST',
        body: {}
      });
      toast(res.live_url ? `Deployed live: ${res.live_url}` : `Deployed ${slug}`);
      await Promise.allSettled([loadBolt(), loadBots(false)]);
    } catch (err) {
      toast(`Netlify deploy failed: ${err.message}`);
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.textContent = 'Deploy Netlify';
      }
    }
  }

  async function sendSiteToBoltWorkbench(slug) {
    const site = (state.boltSites || []).find((s) => s.slug === slug);
    if (!site || !site.workbench_prompt) {
      toast('No workbench prompt saved for this site');
      return;
    }
    try {
      await apiJson('/api/bolt/workbench', {
        method: 'POST',
        body: { prompt: site.workbench_prompt }
      });
      toast(`Sent ${site.companyName} to Zoth Bolt (bolt.diy)`);
      const boltUrl = (isRemoteTailnet() && state.boltStatus?.bolt?.tailscale_url)
        ? state.boltStatus.bolt.tailscale_url
        : (state.boltStatus?.bolt?.url || 'http://127.0.0.1:5173');
      window.open(boltUrl, '_blank', 'noopener');
    } catch (err) {
      toast(`Bolt IDE dispatch failed: ${err.message}`);
    }
  }

  async function deleteBoltSite(slug) {
    try {
      await apiJson(`/api/bolt/sites/${encodeURIComponent(slug)}`, { method: 'DELETE' });
      await loadBolt();
      toast(`Removed ${slug}`);
    } catch (err) {
      toast(`Delete failed: ${err.message}`);
    }
  }

  // --------------------------------------------------------------------------
  // v1.6.0 Tool Enhancements: OTA Self-Update, AGY Helpers, Signal, Cove Ping,
  // Bolt Presets + Inline Preview, Convos Bot Promote, AI X Draft
  // --------------------------------------------------------------------------

  window.__zothUpdateProgress = (pct, status) => {
    const wrap = $('#ota-progress-wrap');
    const fill = $('#ota-progress-fill');
    const label = $('#ota-progress-label');
    if (wrap) wrap.classList.remove('is-hidden');
    if (fill && Number.isFinite(pct) && pct >= 0) fill.style.width = `${Math.min(100, pct)}%`;
    if (label) label.textContent = status || '';
    if (pct < 0 && status) toast(status);
  };

  async function checkAppUpdate(showToast = false) {
    try {
      const info = await apiJson('/api/app/version');
      state.appVersionInfo = info;
      const isNative = Boolean(window.ZothNative);
      const installedName = isNative && typeof window.ZothNative.getAppVersion === 'function'
        ? String(window.ZothNative.getAppVersion())
        : (info.server_version || '1.6.0');
      const installedCode = isNative && typeof window.ZothNative.getAppVersionCode === 'function'
        ? Number(window.ZothNative.getAppVersionCode())
        : Number(info.apk_version_code || 0);
      const latestCode = Number(info.apk_version_code || 0);
      const hasApkUpdate = isNative && latestCode > installedCode && Boolean(info.apk_available);

      const pill = $('#app-update-pill');
      if (pill) {
        pill.textContent = hasApkUpdate ? `UPDATE v${info.apk_version}` : `v${info.server_version}`;
        pill.className = `status-pill ${hasApkUpdate ? 'is-warn' : 'is-ok'}`;
      }

      const meta = $('#app-update-meta');
      if (meta) {
        const sizeMb = info.apk_size_bytes ? `${(info.apk_size_bytes / (1024 * 1024)).toFixed(1)} MB` : '—';
        meta.innerHTML = [
          `<span>Installed: <strong>${escapeHtml(isNative ? `Android v${installedName} (code ${installedCode})` : `Web Deck v${info.server_version}`)}</strong></span>`,
          `<span>Host Latest: <strong>v${escapeHtml(info.apk_version)} (code ${latestCode})</strong></span>`,
          `<span>APK: ${escapeHtml(sizeMb)} · ${escapeHtml(info.git_commit || 'local')}</span>`
        ].join('');
      }

      const dlLink = $('#apk-download-link');
      if (dlLink && info.apk_url) {
        dlLink.href = info.apk_url;
        dlLink.setAttribute('download', info.apk_filename || 'zoth-bot-os.apk');
        dlLink.textContent = `Download Android APK v${info.apk_version}`;
      }

      const banner = $('#app-update-banner');
      const bannerTxt = $('#app-update-banner-text');
      if (banner && bannerTxt) {
        if (hasApkUpdate) {
          bannerTxt.textContent = `Zoth Bot OS v${info.apk_version} (code ${latestCode}) is ready — tap Update Now to install OTA.`;
          banner.classList.remove('is-hidden');
        } else {
          banner.classList.add('is-hidden');
        }
      }

      if (showToast) {
        toast(hasApkUpdate ? `Update available: v${info.apk_version}` : `Up to date (v${info.server_version})`);
      }
    } catch (err) {
      if (showToast) toast(`Update check failed: ${err.message}`);
    }
  }

  async function triggerInAppUpdate() {
    if (!state.appVersionInfo) await checkAppUpdate(false);
    const info = state.appVersionInfo;
    const isNative = Boolean(window.ZothNative);

    if (isNative && info?.apk_url && typeof window.ZothNative.installApkUpdateVerified === 'function') {
      window.__zothUpdateProgress(6, `Starting verified OTA download for v${info.apk_version}…`);
      window.ZothNative.installApkUpdateVerified(info.apk_url, info.apk_sha256_short || '');
      toast(`Downloading Zoth Bot OS v${info.apk_version} APK…`);
      return;
    }

    if (isNative && typeof window.ZothNative.installApkUpdate === 'function' && info?.apk_url) {
      window.__zothUpdateProgress(6, `Starting OTA download for v${info.apk_version}…`);
      window.ZothNative.installApkUpdate(info.apk_url);
      toast(`Downloading Zoth Bot OS v${info.apk_version} APK…`);
      return;
    }

    // Older APK without native OTA bridge -> direct APK download link
    if (isNative && info?.apk_url) {
      toast(`Downloading v${info.apk_version} APK — tap file to install update`);
      window.location.href = info.apk_url;
      return;
    }

    // Web / PWA: flush Service Worker caches & reload fresh bundle
    try {
      if ('caches' in window) {
        const keys = await caches.keys();
        await Promise.all(keys.map((k) => caches.delete(k)));
      }
      if ('serviceWorker' in navigator) {
        const regs = await navigator.serviceWorker.getRegistrations();
        await Promise.all(regs.map((r) => r.update()));
      }
      toast('Web cache refreshed — reloading latest Zoth Bot OS…');
      setTimeout(() => window.location.reload(), 450);
    } catch {
      window.location.reload();
    }
  }

  async function runHostAppUpdate(action) {
    const out = $('#app-update-result');
    if (out) {
      out.className = 'inline-result';
      out.textContent = action === 'rebuild-apk'
        ? 'Rebuilding Android APK via Gradle on host (15–30s)…'
        : 'Restarting Zoth Bot OS service cleanly…';
    }
    try {
      const res = await apiJson('/api/app/update', { method: 'POST', body: { action } });
      if (out) {
        out.className = 'inline-result is-ok';
        out.textContent = `✓ ${res.message || action + ' complete'}`;
      }
      toast(res.message || 'Host update complete');
      await checkAppUpdate(false);
      if (action === 'restart-service') {
        setTimeout(() => window.location.reload(), 2500);
      }
    } catch (err) {
      if (out) {
        out.className = 'inline-result is-err';
        out.textContent = `Update failed: ${err.message}`;
      }
      toast(`Host update failed: ${err.message}`);
    }
  }

  async function submitSignalNotify() {
    const inp = $('#signal-notify-input');
    const out = $('#signal-notify-result');
    const btn = $('#signal-notify-btn');
    const text = (inp?.value || '').trim();
    if (!text) return;
    if (btn) btn.disabled = true;
    try {
      const res = await apiJson('/api/signal/notify', { method: 'POST', body: { text } });
      if (inp) inp.value = '';
      if (out) {
        out.className = 'inline-result is-ok';
        out.textContent = `✓ Delivered to Signal (${res.recipient || 'your phone'})`;
      }
      toast('Signal message delivered');
    } catch (err) {
      if (out) {
        out.className = 'inline-result is-err';
        out.textContent = `Signal failed: ${err.message}`;
      }
      toast(`Signal send failed: ${err.message}`);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  let speakingMsgId = null;

  function resetSpeakButtonLabels(activeId = null) {
    $$('[data-msg-speak]').forEach((btn) => {
      const isThis = activeId && btn.dataset.msgSpeak === activeId;
      btn.textContent = isThis ? '■ Stop' : '🔊 Listen';
    });
  }

  function stopSpeakingNow() {
    speakingMsgId = null;
    resetSpeakButtonLabels(null);
    try { window.ZothNative?.stopSpeaking?.(); } catch {}
    try { window.speechSynthesis?.cancel?.(); } catch {}
  }

  function speakReplyText(msgId, text, btnEl) {
    if (speakingMsgId === msgId) {
      stopSpeakingNow();
      return;
    }
    stopSpeakingNow();
    speakingMsgId = msgId;
    const plain = String(text || '').replace(/```[\s\S]*?```/g, ' code block ').replace(/[*#`_>]/g, ' ').replace(/\s+/g, ' ').trim();
    resetSpeakButtonLabels(msgId);
    if (btnEl) btnEl.textContent = '■ Stop';
    haptic('tap');
    if (window.ZothNative && typeof window.ZothNative.speakWithId === 'function') {
      window.ZothNative.speakWithId(plain, String(msgId || 'zoth_reply'));
      return;
    }
    if (window.ZothNative && typeof window.ZothNative.speak === 'function') {
      window.ZothNative.speak(plain);
      return;
    }
    if ('speechSynthesis' in window) {
      const u = new SpeechSynthesisUtterance(plain.slice(0, 2800));
      u.onend = () => {
        if (speakingMsgId === msgId) {
          speakingMsgId = null;
          resetSpeakButtonLabels(null);
        }
        if (state.voiceHudOpen) {
          updateVoiceHudPhase('idle');
          if (state.voiceAutoLoop) setTimeout(() => { if (state.voiceHudOpen) toggleVoiceInput(true); }, 450);
        }
      };
      window.speechSynthesis.speak(u);
    } else {
      toast('Read-aloud unavailable on this browser');
      resetSpeakButtonLabels(null);
    }
  }

  function openSlashSheet() {
    const bd = $('#slash-sheet-backdrop');
    if (!bd) return;
    const nativeChip = $('#slash-native-settings-chip');
    if (nativeChip) {
      nativeChip.classList.toggle('is-hidden', !(window.ZothNative && typeof window.ZothNative.openSettings === 'function'));
    }
    const camChip = $('#slash-camera-snap-chip');
    if (camChip) {
      camChip.classList.toggle('is-hidden', !(window.ZothNative && typeof window.ZothNative.capturePhotoAndAttach === 'function'));
    }
    const botsGrid = $('#slash-bots-grid');
    if (botsGrid) {
      const items = ['<button type="button" class="slash-chip" data-slash-bot="">Global Deck (Auto-Bot)</button>'];
      (state.bots || []).slice(0, 8).forEach((b) => {
        items.push(`<button type="button" class="slash-chip" data-slash-bot="${escapeHtml(b.id)}">🤖 ${escapeHtml(b.name)}</button>`);
      });
      botsGrid.innerHTML = items.join('');
    }
    renderSnippetsGrid();
    bd.classList.remove('is-hidden');
    haptic('tap');
  }

  function closeSlashSheet() {
    $('#slash-sheet-backdrop')?.classList.add('is-hidden');
  }

  function handleSlashSheetClick(e) {
    const modelBtn = e.target.closest('[data-slash-model]');
    if (modelBtn) {
      const [eng, mod] = String(modelBtn.dataset.slashModel || '').split(':');
      if (eng) setEngine(eng);
      if (mod) {
        state.model = mod;
        populateModelSelect();
      }
      closeSlashSheet();
      haptic('confirm');
      toast(`Switched to ${(eng || '').toUpperCase()} · ${mod || 'default'}`);
      return;
    }
    const botBtn = e.target.closest('[data-slash-bot]');
    if (botBtn) {
      setActiveBotId(botBtn.dataset.slashBot || '', false);
      closeSlashSheet();
      haptic('confirm');
      return;
    }
    const delSnipBtn = e.target.closest('[data-del-snippet]');
    if (delSnipBtn) {
      e.stopPropagation();
      deleteSavedSnippet(Number(delSnipBtn.dataset.delSnippet));
      return;
    }
    const snipBtn = e.target.closest('[data-use-snippet]');
    if (snipBtn) {
      const list = readSavedSnippets();
      const chosen = list[Number(snipBtn.dataset.useSnippet)];
      if (chosen) {
        closeSlashSheet();
        switchTab('chat');
        const input = $('#chat-input');
        if (input) {
          input.value = chosen;
          input.style.height = 'auto';
          input.style.height = `${Math.min(input.scrollHeight, 140)}px`;
          try { localStorage.setItem(CHAT_DRAFT_KEY, chosen); } catch {}
          input.focus();
        }
        haptic('confirm');
      }
      return;
    }
    const actBtn = e.target.closest('[data-slash-action]');
    if (!actBtn) return;
    const act = actBtn.dataset.slashAction;
    closeSlashSheet();
    haptic('confirm');
    if (act === 'compare-engines') {
      openCompareModal();
    } else if (act === 'sync-vault') {
      syncChronicleVault();
    } else if (act === 'fleet-brief') {
      switchTab('chat');
      sendChatMessage('Give me a concise daemon fleet, CPU/RAM/GPU thermal, and Netlify status brief.');
    } else if (act === 'open-bolt') {
      switchTab('bolt');
    } else if (act === 'signal-last') {
      const lastAsst = [...state.messages].reverse().find((m) => m.role !== 'user' && m.text);
      if (!lastAsst) return toast('No assistant reply to send yet');
      apiJson('/api/signal/notify', {
        method: 'POST',
        body: { text: `[Zoth Bot · ${(lastAsst.engine || state.engine).toUpperCase()}]\n${lastAsst.text.slice(0, 1200)}` }
      }).then(() => toast('Sent last reply to Signal')).catch((err) => toast(`Signal failed: ${err.message}`));
    } else if (act === 'check-update') {
      switchTab('system');
      checkAppUpdate(true);
    } else if (act === 'voice-loop') {
      switchTab('chat');
      openVoiceHud(true);
    } else if (act === 'find-chat') {
      openChatFind();
    } else if (act === 'manage-threads') {
      openThreadsSheet();
    } else if (act === 'new-thread') {
      startNewThread(false);
    } else if (act === 'paste-clipboard') {
      pasteClipboardIntoChat();
    } else if (act === 'read-last') {
      window.__zothReadLastReply?.();
    } else if (act === 'snap-photo') {
      window.ZothNative?.capturePhotoAndAttach?.();
    } else if (act === 'native-settings') {
      window.ZothNative?.openSettings?.();
    }
  }

  function readSavedSnippets() {
    try {
      const raw = localStorage.getItem(SNIPPETS_STORAGE_KEY);
      const parsed = raw ? JSON.parse(raw) : null;
      if (Array.isArray(parsed) && parsed.length) return parsed;
    } catch {}
    return [
      'Give me a 3-bullet status brief on active repos & daemons.',
      'Summarize open Chronicle Vault continuity items by priority.'
    ];
  }

  function writeSavedSnippets(list) {
    try { localStorage.setItem(SNIPPETS_STORAGE_KEY, JSON.stringify(list.slice(0, 12))); } catch {}
  }

  function renderSnippetsGrid() {
    const grid = $('#slash-snippets-grid');
    if (!grid) return;
    const list = readSavedSnippets();
    if (!list.length) {
      grid.innerHTML = '<div class="empty-inline">Type a prompt in Chat, then tap + Save Draft.</div>';
      return;
    }
    grid.innerHTML = list.map((txt, idx) => `
      <button type="button" class="slash-chip" data-use-snippet="${idx}" style="display:flex;align-items:center;justify-content:space-between;gap:6px;">
        <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(txt)}</span>
        <span data-del-snippet="${idx}" role="button" aria-label="Delete snippet" style="opacity:0.65;padding:0 3px;">×</span>
      </button>
    `).join('');
  }

  function saveCurrentDraftAsSnippet() {
    const draft = ($('#chat-input')?.value || '').trim();
    if (!draft) {
      toast('Type a prompt in Chat first to save it');
      return;
    }
    const list = readSavedSnippets().filter((s) => s !== draft);
    list.unshift(draft.slice(0, 260));
    writeSavedSnippets(list);
    renderSnippetsGrid();
    haptic('confirm');
    toast('Saved prompt snippet');
  }

  function deleteSavedSnippet(idx) {
    const list = readSavedSnippets();
    list.splice(idx, 1);
    writeSavedSnippets(list);
    renderSnippetsGrid();
  }

  function openMediaLightbox(src, title) {
    const bd = $('#media-lightbox-backdrop');
    const img = $('#media-lightbox-img');
    const tit = $('#media-lightbox-title');
    const dl = $('#media-lightbox-download');
    if (!bd || !img || !src) return;
    img.src = src;
    img.alt = title || 'Attached image preview';
    if (tit) tit.textContent = title || 'Image Preview';
    if (dl) {
      dl.href = src;
      dl.setAttribute('download', title || 'zoth-media.png');
    }
    bd.classList.remove('is-hidden');
    haptic('tap');
  }

  function closeMediaLightbox() {
    $('#media-lightbox-backdrop')?.classList.add('is-hidden');
  }

  async function openThreadsSheet() {
    const bd = $('#threads-sheet-backdrop');
    if (!bd) return;
    bd.classList.remove('is-hidden');
    haptic('tap');
    const q = $('#threads-search-input')?.value || '';
    await renderThreadsManager(q);
  }

  function closeThreadsSheet() {
    $('#threads-sheet-backdrop')?.classList.add('is-hidden');
  }

  async function renderThreadsManager(query = '') {
    const list = $('#threads-mgr-list');
    if (!list) return;
    try {
      const qs = query.trim() ? `?q=${encodeURIComponent(query.trim())}` : '';
      const data = await apiJson(`/api/threads${qs}`);
      const items = Array.isArray(data.threads) ? data.threads : [];
      if (!query.trim()) {
        state.threads = items;
        renderThreadsBar();
      }
      if (!items.length) {
        list.innerHTML = `<div class="empty-inline">${query.trim() ? 'No matching threads.' : 'No synced threads yet.'}</div>`;
        return;
      }
      list.innerHTML = items.map((t) => {
        const active = t.id === state.activeThreadId;
        const pinLabel = t.pinned ? '★ Unpin' : '☆ Pin';
        return `
          <div class="thread-mgr-card${active ? ' is-active' : ''}${t.pinned ? ' is-pinned' : ''}">
            <div class="thread-mgr-top">
              <span class="thread-mgr-title">${t.pinned ? '★ ' : ''}${escapeHtml(t.title || 'Untitled Thread')}</span>
              <span class="count-pill">${escapeHtml((t.engine || 'hermes').toUpperCase())} · ${Number(t.message_count || 0)}</span>
            </div>
            ${t.preview ? `<div class="thread-mgr-sub">${escapeHtml(t.preview)}</div>` : ''}
            <div class="thread-mgr-actions">
              <button type="button" class="btn-primary ghost-btn--sm" data-tm-open="${escapeHtml(t.id)}">Open</button>
              <button type="button" class="ghost-btn ghost-btn--sm" data-tm-pin="${escapeHtml(t.id)}" data-tm-pinned="${t.pinned ? '1' : '0'}">${pinLabel}</button>
              <button type="button" class="ghost-btn ghost-btn--sm" data-tm-rename="${escapeHtml(t.id)}" data-tm-title="${escapeHtml(t.title || '')}">Rename</button>
              <button type="button" class="ghost-btn ghost-btn--sm" data-tm-fork="${escapeHtml(t.id)}">Fork</button>
              <button type="button" class="ghost-btn ghost-btn--sm" data-tm-del="${escapeHtml(t.id)}" aria-label="Delete thread">🗑</button>
            </div>
          </div>
        `;
      }).join('');
    } catch (err) {
      list.innerHTML = `<div class="empty-inline">Failed to load threads: ${escapeHtml(err.message)}</div>`;
    }
  }

  async function handleThreadsManagerClick(e) {
    const openBtn = e.target.closest('[data-tm-open]');
    if (openBtn) {
      closeThreadsSheet();
      await selectThread(openBtn.dataset.tmOpen, false);
      switchTab('chat');
      return;
    }
    const pinBtn = e.target.closest('[data-tm-pin]');
    if (pinBtn) {
      const id = pinBtn.dataset.tmPin;
      const nextPinned = pinBtn.dataset.tmPinned !== '1';
      try {
        await apiJson(`/api/threads/${encodeURIComponent(id)}`, { method: 'PATCH', body: { pinned: nextPinned } });
        haptic('tap');
        await renderThreadsManager($('#threads-search-input')?.value || '');
      } catch (err) {
        toast(`Pin failed: ${err.message}`);
      }
      return;
    }
    const renBtn = e.target.closest('[data-tm-rename]');
    if (renBtn) {
      const id = renBtn.dataset.tmRename;
      const current = renBtn.dataset.tmTitle || '';
      const nextTitle = window.prompt('Rename thread:', current);
      if (nextTitle && nextTitle.trim()) {
        try {
          await apiJson(`/api/threads/${encodeURIComponent(id)}`, { method: 'PATCH', body: { title: nextTitle.trim() } });
          haptic('confirm');
          await renderThreadsManager($('#threads-search-input')?.value || '');
          toast('Thread renamed');
        } catch (err) {
          toast(`Rename failed: ${err.message}`);
        }
      }
      return;
    }
    const forkBtn = e.target.closest('[data-tm-fork]');
    if (forkBtn) {
      const id = forkBtn.dataset.tmFork;
      try {
        const res = await apiJson(`/api/threads/${encodeURIComponent(id)}/fork`, { method: 'POST', body: {} });
        haptic('confirm');
        closeThreadsSheet();
        if (res.thread?.id) {
          await loadThreads(false);
          await selectThread(res.thread.id, true);
          toast(`Forked into "${res.thread.title}"`);
        }
      } catch (err) {
        toast(`Fork failed: ${err.message}`);
      }
      return;
    }
    const delBtn = e.target.closest('[data-tm-del]');
    if (delBtn) {
      const id = delBtn.dataset.tmDel;
      try {
        await apiJson(`/api/threads/${encodeURIComponent(id)}`, { method: 'DELETE' });
        if (state.activeThreadId === id) setActiveThreadId('');
        await renderThreadsManager($('#threads-search-input')?.value || '');
        toast('Thread deleted');
      } catch (err) {
        toast(`Delete failed: ${err.message}`);
      }
    }
  }

  async function pasteClipboardIntoChat() {
    let text = '';
    try {
      if (window.ZothNative && typeof window.ZothNative.getClipboardText === 'function') {
        text = String(window.ZothNative.getClipboardText() || '');
      } else if (navigator.clipboard && typeof navigator.clipboard.readText === 'function') {
        text = await navigator.clipboard.readText();
      }
    } catch {}
    if (!text.trim()) {
      toast('Clipboard is empty or unreadable');
      return;
    }
    switchTab('chat');
    const input = $('#chat-input');
    if (input) {
      input.value = [input.value.trim(), text.trim()].filter(Boolean).join('\n');
      input.style.height = 'auto';
      input.style.height = `${Math.min(input.scrollHeight, 150)}px`;
      input.focus();
      toast('Pasted clipboard into Chat');
    }
  }

  function toggleMobileDeckDrawer(forceState = null) {
    const drawer = $('#chat-deck-drawer');
    const btn = $('#mobile-deck-toggle');
    if (!drawer || !btn) return false;
    const open = forceState === null ? drawer.classList.toggle('is-open') : (drawer.classList.toggle('is-open', Boolean(forceState)), Boolean(forceState));
    btn.classList.toggle('is-open', open);
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    haptic('tap');
    return open;
  }

  function cycleActiveEngine() {
    const order = ['hermes', 'agy', 'cove'];
    const next = order[(order.indexOf(state.engine) + 1) % order.length];
    setEngine(next);
    switchTab('chat');
    toast(`Engine: ${next.toUpperCase()}`);
  }

  function handleAndroidBack() {
    const compare = $('#compare-backdrop');
    if (compare && !compare.classList.contains('is-hidden')) {
      closeCompareModal();
      return true;
    }
    const artifact = $('#artifact-preview-backdrop');
    if (artifact && !artifact.classList.contains('is-hidden')) {
      closeArtifactPreview();
      return true;
    }
    const voiceHud = $('#voice-hud-backdrop');
    if (voiceHud && !voiceHud.classList.contains('is-hidden')) {
      closeVoiceHud();
      return true;
    }
    const findBar = $('#chat-find-bar');
    if (findBar && !findBar.classList.contains('is-hidden')) {
      closeChatFind();
      return true;
    }
    const lightbox = $('#media-lightbox-backdrop');
    if (lightbox && !lightbox.classList.contains('is-hidden')) {
      closeMediaLightbox();
      return true;
    }
    const threadsSheet = $('#threads-sheet-backdrop');
    if (threadsSheet && !threadsSheet.classList.contains('is-hidden')) {
      closeThreadsSheet();
      return true;
    }
    const slash = $('#slash-sheet-backdrop');
    if (slash && !slash.classList.contains('is-hidden')) {
      closeSlashSheet();
      return true;
    }
    const boltPrev = $('#bolt-inline-preview-card');
    if (boltPrev && !boltPrev.classList.contains('is-hidden')) {
      boltPrev.classList.add('is-hidden');
      return true;
    }
    const botCreate = $('#bot-create-card');
    if (botCreate && !botCreate.classList.contains('is-hidden')) {
      botCreate.classList.add('is-hidden');
      return true;
    }
    const botScan = $('#bots-scan-card');
    if (botScan && !botScan.classList.contains('is-hidden')) {
      botScan.classList.add('is-hidden');
      return true;
    }
    const deck = $('#chat-deck-drawer');
    if (deck && deck.classList.contains('is-open')) {
      toggleMobileDeckDrawer(false);
      return true;
    }
    if (state.tab !== 'chat') {
      switchTab('chat');
      return true;
    }
    return false;
  }

  function loadNativeShellState() {
    if (!window.ZothNative) return;
    try {
      if (typeof window.ZothNative.getNativePreferencesJson === 'function') {
        state.nativePrefs = JSON.parse(window.ZothNative.getNativePreferencesJson() || '{}');
      }
      if (typeof window.ZothNative.getNativeCapabilitiesJson === 'function') {
        state.nativeCaps = JSON.parse(window.ZothNative.getNativeCapabilitiesJson() || '{}');
      }
    } catch {}
    renderNativeShellCard();
  }

  function renderNativeShellCard() {
    const pill = $('#native-shell-pill');
    const meta = $('#native-shell-meta');
    const actions = $('#native-shell-actions');
    const tsBtn = $('#native-open-tailscale-btn');
    const notifBtn = $('#native-req-notif-btn');
    const isNative = Boolean(window.ZothNative);

    if (!isNative) {
      if (pill) {
        pill.textContent = 'WEB MODE';
        pill.className = 'status-pill';
      }
      if (actions) actions.classList.add('is-hidden');
      return;
    }

    let caps = state.nativeCaps;
    try {
      if (typeof window.ZothNative.getNativeCapabilitiesJson === 'function') {
        caps = JSON.parse(window.ZothNative.getNativeCapabilitiesJson() || '{}');
        state.nativeCaps = caps;
      }
    } catch {}
    caps = caps || {};

    if (pill) {
      pill.textContent = `APK v${caps.version || window.ZothNative.getAppVersion?.() || '1.8.0'}`;
      pill.className = 'status-pill is-ok';
    }
    if (meta) {
      meta.innerHTML = [
        `<span>Android <strong>${escapeHtml(caps.android_release || 'Native')}</strong> (API ${escapeHtml(String(caps.android_sdk || '—'))})</span>`,
        `<span>WebView <strong>${escapeHtml(caps.webview_version || 'System')}</strong></span>`,
        `<span>Network: <strong>${escapeHtml(caps.transport || 'Online')}</strong> · VPN: <strong>${caps.vpn_active ? 'ACTIVE' : 'OFF'}</strong></span>`
      ].join('');
    }
    $$('#native-cap-grid [data-cap]').forEach((chip) => {
      const key = chip.dataset.cap;
      chip.classList.toggle('is-on', Boolean(caps[key]));
    });
    if (actions) actions.classList.remove('is-hidden');
    if (tsBtn) tsBtn.classList.toggle('is-hidden', !caps.tailscale_installed);
    if (notifBtn) notifBtn.classList.toggle('is-hidden', Boolean(caps.notifications_permitted));
  }

  function initAndroidNativeBridgeHooks() {
    window.__zothHandleAndroidBack = handleAndroidBack;

    window.__zothTtsState = (speaking, utteranceId) => {
      if (!speaking) {
        if (!utteranceId || speakingMsgId === utteranceId) {
          speakingMsgId = null;
          resetSpeakButtonLabels(null);
        }
        if (state.voiceHudOpen) {
          updateVoiceHudPhase('idle');
          if (state.voiceAutoLoop) {
            setTimeout(() => {
              if (state.voiceHudOpen && !state.isRecordingVoice && !state.activeJobId) {
                toggleVoiceInput(true);
              }
            }, 450);
          }
        }
      } else if (utteranceId) {
        speakingMsgId = utteranceId;
        resetSpeakButtonLabels(utteranceId);
        if (state.voiceHudOpen) updateVoiceHudPhase('speaking');
      }
    };

    window.__zothReceiveShortcut = (tab, engine, startVoice, botId) => {
      if (botId) {
        setActiveBotId(String(botId), false);
      }
      if (engine && ['hermes', 'agy', 'cove'].includes(String(engine).toLowerCase())) {
        setEngine(String(engine).toLowerCase());
      }
      if (tab && ['chat', 'bots', 'bolt', 'convos', 'social', 'cove', 'system'].includes(String(tab).toLowerCase())) {
        switchTab(String(tab).toLowerCase());
      }
      if (startVoice) {
        switchTab('chat');
        setTimeout(() => toggleVoiceInput(true), 220);
      }
    };

    window.__zothFlushOfflineDrafts = (drafts) => {
      if (!Array.isArray(drafts) || !drafts.length) return;
      switchTab('chat');
      const input = $('#chat-input');
      const joined = drafts.map((d) => String(d || '').trim()).filter(Boolean).join('\n\n');
      if (input && joined) {
        input.value = [input.value.trim(), joined].filter(Boolean).join('\n\n');
        input.style.height = 'auto';
        input.style.height = `${Math.min(input.scrollHeight, 140)}px`;
        try { localStorage.setItem(CHAT_DRAFT_KEY, input.value); } catch {}
        input.focus();
      }
      haptic('confirm');
      toast(`Loaded ${drafts.length} offline queued draft(s) — ready to send`);
    };

    window.__zothReceiveShare = (payload) => {
      if (!payload || typeof payload !== 'object') return;
      switchTab('chat');
      const files = Array.isArray(payload.files) ? payload.files : [];
      if (files.length) {
        files.forEach((f) => {
          state.attachments.push({
            name: f.name || f.filename || 'shared-file',
            filename: f.filename || f.name,
            path: f.path || '',
            url: f.url || '',
            size: f.size || 0
          });
        });
        renderAttachmentsBar();
      }
      const combined = [payload.title, payload.text].map((s) => String(s || '').trim()).filter(Boolean).join('\n\n');
      if (combined) {
        const input = $('#chat-input');
        if (input) {
          input.value = [input.value.trim(), combined].filter(Boolean).join('\n\n');
          input.style.height = 'auto';
          input.style.height = `${Math.min(input.scrollHeight, 150)}px`;
          input.focus();
        }
      }
      haptic('confirm');
      if (files.length) {
        toast(`Attached ${files.length} shared file(s) — ready to send`);
      } else if (combined) {
        toast('Shared text ready in Chat');
      }
    };

    window.__zothPullRefresh = () => {
      if (state.tab === 'bots') loadBots();
      else if (state.tab === 'bolt') loadBolt();
      else if (state.tab === 'convos') loadConvos();
      else if (state.tab === 'social') loadSocial();
      else if (state.tab === 'cove') loadCove();
      else if (state.tab === 'system') {
        loadSystemStatus();
        checkAppUpdate(false);
        renderNativeShellCard();
      } else {
        loadModels(true);
      }
    };

    window.__zothKeyboardAction = (action) => {
      const act = String(action || '');
      if (act === 'slash-palette') {
        const bd = $('#slash-sheet-backdrop');
        if (bd && !bd.classList.contains('is-hidden')) closeSlashSheet();
        else openSlashSheet();
      } else if (act.startsWith('tab:')) {
        switchTab(act.slice(4));
      } else if (act === 'new-thread') {
        switchTab('chat');
        startNewThread(false);
      } else if (act === 'toggle-deck') {
        toggleMobileDeckDrawer();
      } else if (act === 'toggle-voice') {
        switchTab('chat');
        toggleVoiceInput(false);
      } else if (act === 'voice-loop') {
        switchTab('chat');
        openVoiceHud(true);
      } else if (act === 'compare') {
        openCompareModal();
      } else if (act === 'cycle-engine') {
        cycleActiveEngine();
      }
    };

    window.__zothNativePrefsUpdated = (prefs) => {
      if (prefs && typeof prefs === 'object') {
        state.nativePrefs = prefs;
        document.body.classList.toggle('is-android-chrome-hidden', Boolean(prefs.hide_floating_chrome));
        renderNativeShellCard();
      }
    };

    window.__zothChromeHidden = (hidden) => {
      document.body.classList.toggle('is-android-chrome-hidden', Boolean(hidden));
    };

    window.__zothStopActiveRun = () => {
      stopActiveChat(true);
      toast('Stopped active run');
    };

    window.__zothReadLastReply = () => {
      const lastAsst = [...state.messages].reverse().find((m) => m.role !== 'user' && m.text);
      if (!lastAsst) return toast('No assistant reply to read yet');
      speakReplyText(lastAsst.id, lastAsst.text, null);
    };

    window.__zothCheckOtaFromNative = () => {
      checkAppUpdate(true);
    };
  }

  function initMobileGestures() {
    const tabOrder = ['chat', 'bots', 'bolt', 'convos', 'social', 'cove', 'system'];
    let sx = 0, sy = 0, st = 0, valid = false;
    const ws = $('#workspace');
    ws?.addEventListener('touchstart', (e) => {
      if (e.touches.length !== 1) return;
      const target = e.target;
      if (target?.closest('input, textarea, select, pre, code, iframe, .bolt-preview-stage, .slash-sheet')) {
        valid = false;
        return;
      }
      sx = e.touches[0].clientX;
      sy = e.touches[0].clientY;
      st = Date.now();
      valid = true;
    }, { passive: true });
    ws?.addEventListener('touchend', (e) => {
      if (!valid || !e.changedTouches.length) return;
      valid = false;
      const dx = e.changedTouches[0].clientX - sx;
      const dy = e.changedTouches[0].clientY - sy;
      const dt = Date.now() - st;
      if (dt > 500 || Math.abs(dx) < 82 || Math.abs(dx) < Math.abs(dy) * 2.2) return;
      const idx = tabOrder.indexOf(state.tab);
      if (idx === -1) return;
      const nextIdx = dx < 0 ? Math.min(tabOrder.length - 1, idx + 1) : Math.max(0, idx - 1);
      if (nextIdx !== idx) switchTab(tabOrder[nextIdx]);
    }, { passive: true });

    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible') {
        loadSystemStatus();
        checkAppUpdate(false);
        recoverOrPollActiveJobs(true);
      }
    });
  }

  async function handleChatMessageAction(e) {
    const imgBtn = e.target.closest('[data-lightbox-src]');
    if (imgBtn) {
      openMediaLightbox(imgBtn.dataset.lightboxSrc, imgBtn.dataset.lightboxTitle || 'Image');
      return;
    }
    const editBtn = e.target.closest('[data-msg-edit]');
    if (editBtn) {
      const msg = state.messages.find((m) => m.id === editBtn.dataset.msgEdit);
      if (msg?.text) {
        const input = $('#chat-input');
        if (input) {
          input.value = msg.text;
          input.style.height = 'auto';
          input.style.height = `${Math.min(input.scrollHeight, 140)}px`;
          try { localStorage.setItem(CHAT_DRAFT_KEY, msg.text); } catch {}
          input.focus();
          haptic('tap');
          toast('Loaded prompt for editing');
        }
      }
      return;
    }
    const retryBtn = e.target.closest('[data-msg-retry]');
    if (retryBtn) {
      const idx = state.messages.findIndex((m) => m.id === retryBtn.dataset.msgRetry);
      if (idx > 0) {
        let promptText = '';
        for (let i = idx - 1; i >= 0; i--) {
          if (state.messages[i].role === 'user' && state.messages[i].text) {
            promptText = state.messages[i].text;
            break;
          }
        }
        if (promptText) {
          haptic('confirm');
          toast(`Retrying on ${(state.engine || 'agent').toUpperCase()}…`);
          sendChatMessage(promptText);
        }
      }
      return;
    }
    const copyBtn = e.target.closest('[data-msg-copy]');
    if (copyBtn) {
      const msg = state.messages.find((m) => m.id === copyBtn.dataset.msgCopy);
      if (msg?.text) {
        haptic('tap');
        copyText(msg.text, 'Reply copied');
      }
      return;
    }
    const speakBtn = e.target.closest('[data-msg-speak]');
    if (speakBtn) {
      const msg = state.messages.find((m) => m.id === speakBtn.dataset.msgSpeak);
      if (msg?.text) speakReplyText(msg.id, msg.text, speakBtn);
      return;
    }
    const shareBtn = e.target.closest('[data-msg-share]');
    if (shareBtn) {
      const msg = state.messages.find((m) => m.id === shareBtn.dataset.msgShare);
      if (!msg?.text) return;
      haptic('tap');
      const title = `Zoth Bot (${(msg.engine || state.engine).toUpperCase()})`;
      if (window.ZothNative && typeof window.ZothNative.shareText === 'function') {
        window.ZothNative.shareText(title, msg.text);
      } else if (navigator.share) {
        navigator.share({ title, text: msg.text }).catch(() => {});
      } else {
        copyText(msg.text, 'Copied for sharing');
      }
      return;
    }
    const sigBtn = e.target.closest('[data-msg-signal]');
    if (sigBtn) {
      const msg = state.messages.find((m) => m.id === sigBtn.dataset.msgSignal);
      if (!msg?.text) return;
      sigBtn.disabled = true;
      try {
        await apiJson('/api/signal/notify', {
          method: 'POST',
          body: { text: `[Zoth Bot · ${(msg.engine || state.engine).toUpperCase()}]\n${msg.text.slice(0, 1200)}` }
        });
        toast('Sent reply to Signal');
      } catch (err) {
        toast(`Signal failed: ${err.message}`);
      } finally {
        sigBtn.disabled = false;
      }
      return;
    }
    const memBtn = e.target.closest('[data-msg-save-mem]');
    if (memBtn && state.activeBotId) {
      const msg = state.messages.find((m) => m.id === memBtn.dataset.msgSaveMem);
      if (!msg?.text) return;
      try {
        await apiJson(`/api/bots/${encodeURIComponent(state.activeBotId)}/memories`, {
          method: 'POST',
          body: { content: msg.text.slice(0, 600), kind: 'decision', pinned: true, source: 'chat-pin' }
        });
        loadBots(false);
        toast('Pinned reply to active Project Bot memory');
      } catch (err) {
        toast(`Save memory failed: ${err.message}`);
      }
    }
  }

  async function promoteAllScannedProjects() {
    const missing = (lastScannedProjects || []).filter((p) => !p.already_bot);
    if (!missing.length) {
      toast('All detected workspace projects already have bots');
      return;
    }
    let created = 0;
    for (const proj of missing) {
      try {
        await apiJson('/api/bots', {
          method: 'POST',
          body: {
            id: proj.id,
            name: proj.name,
            tagline: proj.tagline,
            project_path: proj.project_path,
            domain: proj.domain,
            color: proj.color,
            accent_color: proj.accent_color,
            auto_created: true,
            initial_memory: `Batch-promoted from workspace scan (${proj.project_path}).`
          }
        });
        created++;
      } catch {}
    }
    await loadBots(false);
    scanWorkspaceForBots();
    toast(`Created ${created} Project Bot(s)`);
  }

  function exportSelectedBotMarkdown() {
    const b = state.selectedBotDetail;
    if (!b) return;
    const lines = [
      `# ${b.name} (${b.memory_tag})`,
      '',
      `- **Engine**: ${(b.default_engine || 'hermes').toUpperCase()}`,
      b.default_model ? `- **Model**: \`${b.default_model}\`` : null,
      b.domain ? `- **Domain**: https://${b.domain}/` : null,
      b.project_path ? `- **Workspace**: \`${b.project_path}\`` : null,
      b.tagline ? `- **Scope**: ${b.tagline}` : null,
      '',
      '## Tagged Memories',
      ''
    ].filter((x) => x !== null);
    (b.memories || []).forEach((m) => {
      lines.push(`- ${m.pinned ? '**[PIN]** ' : ''}(${m.kind || 'fact'}) ${m.content || ''}`);
    });
    saveOrDownloadTextFile(`${b.id}-briefing.md`, `${lines.join('\n')}\n`, 'text/markdown');
  }

  async function promoteSelectedConvoToBot() {
    if (!state.selectedConvo) return;
    const title = (state.selectedConvo.title || 'Project Thread').slice(0, 48);
    try {
      const res = await apiJson('/api/bots', {
        method: 'POST',
        body: {
          name: title,
          tagline: `Promoted from Chronicle Vault (${state.selectedConvo.family.toUpperCase()})`,
          default_engine: state.selectedConvo.family === 'agy' ? 'agy' : 'hermes',
          auto_created: false,
          initial_memory: `Seeded from Chronicle Vault session ${state.selectedConvo.id} (${title}).`
        }
      });
      await loadBots(false);
      if (res.bot?.id) {
        switchTab('bots');
        selectBotDetail(res.bot.id);
      }
      toast(`Created Project Bot: ${res.bot?.name || title}`);
    } catch (err) {
      toast(`Promote failed: ${err.message}`);
    }
  }

  async function draftXPostWithAgy() {
    const inp = $('#x-direct-text');
    const btn = $('#x-direct-ai-draft-btn');
    const seed = (inp?.value || '').trim() || 'Shipping Zoth Bot OS v2.1.0 with Multi-Engine Split Compare (Hermes vs AGY race), live SVG host telemetry sparklines, Android Offline Briefing reader, and hardware Volume-Up voice trigger';
    if (btn) {
      btn.disabled = true;
      btn.textContent = 'Drafting…';
    }
    try {
      const run = await apiJson('/api/chat/run', {
        method: 'POST',
        body: {
          engine: 'agy',
          model: 'gemini-3.8-flash-high',
          auto_bot: false,
          prompt: `Write ONE crisp, concrete X post under 260 characters (no marketing hype words, no quotes around the post, no preamble) based on this idea:\n${seed}`
        }
      });
      if (!run.job_id) throw new Error('No job_id returned');
      let draft = '';
      await new Promise((resolve, reject) => {
        const es = new EventSource(`/api/chat/stream/${encodeURIComponent(run.job_id)}`);
        const finish = () => { es.close(); resolve(); };
        es.addEventListener('chunk', (e) => {
          try { draft += JSON.parse(e.data).text || ''; } catch {}
        });
        es.addEventListener('error', (e) => {
          es.close();
          reject(new Error('AGY draft stream failed'));
        });
        es.addEventListener('done', finish);
      });
      const cleaned = draft.trim().replace(/^["']|["']$/g, '').slice(0, 278);
      if (cleaned && inp) {
        inp.value = cleaned;
        inp.dispatchEvent(new Event('input', { bubbles: true }));
        toast('AGY drafted X post');
      }
    } catch (err) {
      toast(`AI Draft failed: ${err.message}`);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = '⚡ AI Draft (AGY)';
      }
    }
  }

  async function pingCoveLiveSite(url, btnEl) {
    if (!url || !btnEl) return;
    btnEl.disabled = true;
    btnEl.textContent = '…';
    try {
      const res = await apiJson('/api/cove/ping', { method: 'POST', body: { url } });
      btnEl.textContent = res.http_status ? `${res.http_status} · ${Math.round(res.latency_ms || 0)}ms` : 'ERR';
      toast(res.ok ? `${url} → HTTP ${res.http_status} (${res.latency_ms}ms)` : `${url} check failed`);
    } catch (err) {
      btnEl.textContent = 'ERR';
      toast(`Ping failed: ${err.message}`);
    } finally {
      btnEl.disabled = false;
    }
  }

  const BOLT_DEMO_PRESETS = {
    'auto-spa': {
      companyName: 'Harborline Auto Spa',
      category: 'automotive',
      tagline: 'Mobile ceramic coatings & showroom detailing across Virginia Beach.',
      primary: '#0E4B39',
      accent: '#D6A24A',
      style: 'editorial-light',
      neighborhoods: 'Town Center, Great Neck, Hilltop, Shore Drive',
      services: 'Full Interior + Exterior Detail | 195 | Foam decon wash, clay bar & SiO2 sealant\nSingle-Stage Paint Correction | 425 | Machine polish restoring mirror depth\n3-Year Ceramic Shield | 695 | Hydrophobic UV armor with warranty'
    },
    'coastal-hvac': {
      companyName: 'Atlantic Breeze HVAC',
      category: 'trades',
      tagline: 'Same-day coastal heating, AC repair & salt-air coil protection.',
      primary: '#123A6F',
      accent: '#E85D3F',
      style: 'coastal-sand',
      neighborhoods: 'Oceanfront, Kempsville, Red Mill, Sandbridge',
      services: 'Priority AC Diagnostic | 89 | Full system check with upfront flat-rate quote\nCoastal Anti-Corrosion Tune-Up | 165 | Coil wash, capacitor & airflow test\nHigh-SEER Heat Pump Install | 4850 | Turnkey replacement with 10-year warranty'
    },
    'espresso-cafe': {
      companyName: 'Salt & Ember Roasters',
      category: 'hospitality',
      tagline: 'Small-batch coastal espresso bar & sourdough bakery near Town Center.',
      primary: '#2D211B',
      accent: '#C8643C',
      style: 'coastal-sand',
      neighborhoods: 'Town Center, ViBe District, Chic\'s Beach, Baylake',
      services: 'Morning Office Coffee Box | 38 | 96oz single-origin roast + cups & oat milk\nArtisan Pastry Platter | 54 | 12 laminated croissants & seasonal galettes\nPrivate Espresso Cart Catering | 395 | Barista-staffed mobile espresso bar'
    },
    'home-valet': {
      companyName: 'Tidewater Curb & Wash',
      category: 'home-services',
      tagline: 'Weekly bin valet, hot-water sanitization & paver soft-wash.',
      primary: '#14171F',
      accent: '#D4AF37',
      style: 'obsidian-noir',
      neighborhoods: 'Great Neck, Thoroughgood, Little Neck, Bay Colony',
      services: 'Monthly Curbside Bin Valet | 55 | Roll-out, return & lid sanitize\n190F Hydro-Scrub Clean | 45 | Odor-free enzymatic bin wash\nDriveway & Paver Refresh | 240 | Surface wash & edge rinse'
    }
  };

  function applyBoltDemoPreset(key) {
    const p = BOLT_DEMO_PRESETS[key];
    if (!p) return;
    if ($('#bolt-company-name')) $('#bolt-company-name').value = p.companyName;
    if ($('#bolt-category')) $('#bolt-category').value = p.category;
    if ($('#bolt-tagline')) $('#bolt-tagline').value = p.tagline;
    if ($('#bolt-primary-picker')) $('#bolt-primary-picker').value = p.primary;
    if ($('#bolt-primary-hex')) $('#bolt-primary-hex').value = p.primary;
    if ($('#bolt-accent-picker')) $('#bolt-accent-picker').value = p.accent;
    if ($('#bolt-accent-hex')) $('#bolt-accent-hex').value = p.accent;
    if ($('#bolt-hero-style')) $('#bolt-hero-style').value = p.style;
    if ($('#bolt-neighborhoods')) $('#bolt-neighborhoods').value = p.neighborhoods;
    if ($('#bolt-services')) $('#bolt-services').value = p.services;
    toast(`Loaded preset: ${p.companyName}`);
  }

  function openBoltInlinePreview(slug, mode = 'desktop') {
    const site = (state.boltSites || []).find((s) => s.slug === slug);
    if (!site) return;
    state.boltPreviewSite = site;
    const card = $('#bolt-inline-preview-card');
    if (card) card.classList.remove('is-hidden');
    if ($('#bolt-preview-title')) $('#bolt-preview-title').textContent = site.companyName || slug;
    if ($('#bolt-preview-eyebrow')) $('#bolt-preview-eyebrow').textContent = `LIVE SITE SANDBOX · ${slug}`;
    setBoltInlinePreviewMode(mode);
    card?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function setBoltInlinePreviewMode(mode) {
    const site = state.boltPreviewSite;
    if (!site) return;
    state.boltPreviewMode = mode || 'desktop';
    $$('[data-bolt-prev-mode]').forEach((b) => b.classList.toggle('is-active', b.dataset.boltPrevMode === state.boltPreviewMode));
    const iframe = $('#bolt-preview-iframe');
    const openTab = $('#bolt-preview-open-tab');
    const url = state.boltPreviewMode === 'flyer' && site.has_flyer ? site.flyer_url : site.preview_url;
    if (iframe) {
      iframe.classList.toggle('is-mobile', state.boltPreviewMode === 'mobile');
      if (iframe.getAttribute('src') !== url) iframe.src = url;
    }
    if (openTab) openTab.href = url;
  }

  // --------------------------------------------------------------------------
  // v2.1.0 — Offline Briefing Sync, SVG Telemetry Sparklines & Split Compare
  // --------------------------------------------------------------------------
  function syncOfflineBriefingToNative() {
    if (!window.ZothNative || typeof window.ZothNative.cacheOfflineSnapshot !== 'function') return;
    try {
      const stamp = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
      const metaParts = [
        `${(state.engine || 'agy').toUpperCase()} · Synced ${stamp}`,
        state.lastTelemetryLabel || ''
      ].filter(Boolean);
      const recent = (state.messages || []).slice(-4).map((m) => {
        const who = m.role === 'user' ? 'YOU' : (m.engine || state.engine || 'BOT').toUpperCase();
        const snippet = String(m.text || '').replace(/\s+/g, ' ').trim().slice(0, 420);
        return `${who}: ${snippet}`;
      }).filter(Boolean);
      const body = recent.length
        ? recent.join('\n\n')
        : 'No chat turns yet — host telemetry and daemon status synced for offline review.';
      window.ZothNative.cacheOfflineSnapshot(metaParts.join(' · '), body);
    } catch {}
  }

  function renderSparklineSvg(svgEl, values, colorHex, gradId, unitSuffix, minSpan = 5) {
    if (!svgEl) return { latest: null, peak: null, min: null };
    const clean = values.map((v) => Number(v)).filter((v) => Number.isFinite(v));
    if (!clean.length) {
      svgEl.innerHTML = `<line x1="4" y1="24" x2="216" y2="24" stroke="${colorHex}" stroke-opacity="0.28" stroke-dasharray="4 4" stroke-width="1.5"/>`;
      return { latest: null, peak: null, min: null };
    }
    const pts = clean.length === 1 ? [clean[0], clean[0]] : clean;
    const minVal = Math.min(...pts);
    const maxVal = Math.max(...pts);
    const span = Math.max(minSpan, maxVal - minVal);
    const lo = Math.max(0, minVal - span * 0.15);
    const hi = lo + span * 1.3;
    const w = 220;
    const h = 48;
    const padX = 4;
    const padY = 6;
    const coords = pts.map((v, i) => {
      const x = padX + (i / (pts.length - 1)) * (w - padX * 2);
      const y = h - padY - ((v - lo) / (hi - lo)) * (h - padY * 2);
      return [Number(x.toFixed(1)), Number(y.toFixed(1))];
    });
    const linePath = coords.map(([x, y], i) => `${i === 0 ? 'M' : 'L'}${x},${y}`).join(' ');
    const areaPath = `${linePath} L${coords[coords.length - 1][0]},${h - 2} L${coords[0][0]},${h - 2} Z`;
    const [lastX, lastY] = coords[coords.length - 1];
    svgEl.innerHTML = `
      <defs>
        <linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="${colorHex}" stop-opacity="0.34"/>
          <stop offset="100%" stop-color="${colorHex}" stop-opacity="0.02"/>
        </linearGradient>
      </defs>
      <path d="${areaPath}" fill="url(#${gradId})"/>
      <path d="${linePath}" fill="none" stroke="${colorHex}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
      <circle cx="${lastX}" cy="${lastY}" r="3.2" fill="${colorHex}"/>
    `;
    return { latest: clean[clean.length - 1], peak: maxVal, min: minVal, unit: unitSuffix };
  }

  function renderTelemetrySparklines(history) {
    const list = Array.isArray(history) ? history : [];
    const countEl = $('#sparklines-sample-count');
    if (countEl) countEl.textContent = `${list.length} sample${list.length === 1 ? '' : 's'}`;

    const cpuStats = renderSparklineSvg(
      $('#spark-cpu-svg'),
      list.map((p) => p.cpu_temp_c),
      '#D4AF37',
      'grad-spark-cpu',
      '°C',
      8
    );
    if ($('#spark-cpu-val')) $('#spark-cpu-val').textContent = cpuStats.latest != null ? `${cpuStats.latest.toFixed(1)}°C` : '—';
    if ($('#spark-cpu-foot')) {
      $('#spark-cpu-foot').textContent = cpuStats.peak != null
        ? `Min ${cpuStats.min.toFixed(0)}°C · Peak ${cpuStats.peak.toFixed(0)}°C`
        : 'CPU thermal standby';
    }

    const ramStats = renderSparklineSvg(
      $('#spark-ram-svg'),
      list.map((p) => p.ram_pct),
      '#34D399',
      'grad-spark-ram',
      '%',
      10
    );
    if ($('#spark-ram-val')) $('#spark-ram-val').textContent = ramStats.latest != null ? `${Math.round(ramStats.latest)}%` : '—';
    if ($('#spark-ram-foot')) {
      $('#spark-ram-foot').textContent = ramStats.peak != null
        ? `Min ${Math.round(ramStats.min)}% · Peak ${Math.round(ramStats.peak)}%`
        : 'RAM telemetry standby';
    }

    const gpuSeries = list.some((p) => p.gpu_temp_c != null)
      ? list.map((p) => p.gpu_temp_c)
      : list.map((p) => p.gpu_vram_pct);
    const gpuUnit = list.some((p) => p.gpu_temp_c != null) ? '°C' : '%';
    const gpuStats = renderSparklineSvg(
      $('#spark-gpu-svg'),
      gpuSeries,
      '#60A5FA',
      'grad-spark-gpu',
      gpuUnit,
      8
    );
    if ($('#spark-gpu-val')) $('#spark-gpu-val').textContent = gpuStats.latest != null ? `${Math.round(gpuStats.latest)}${gpuUnit}` : '—';
    if ($('#spark-gpu-foot')) {
      $('#spark-gpu-foot').textContent = gpuStats.peak != null
        ? `Min ${Math.round(gpuStats.min)}${gpuUnit} · Peak ${Math.round(gpuStats.peak)}${gpuUnit}`
        : 'GPU telemetry standby';
    }
  }

  const compareState = {
    prompt: '',
    running: false,
    panes: {
      hermes: { jobId: null, es: null, text: '', startedAt: 0, done: true },
      agy: { jobId: null, es: null, text: '', startedAt: 0, done: true }
    }
  };

  function openCompareModal(seedPrompt = '') {
    const bd = $('#compare-backdrop');
    if (!bd) return;
    bd.classList.remove('is-hidden');
    const inp = $('#compare-prompt-input');
    if (inp) {
      const candidate = String(seedPrompt || '').trim() || ($('#chat-input')?.value || '').trim();
      if (candidate && !inp.value.trim()) inp.value = candidate;
      setTimeout(() => inp.focus(), 60);
    }
    haptic('tap');
  }

  function closeCompareModal() {
    $('#compare-backdrop')?.classList.add('is-hidden');
    haptic('tick');
  }

  function updateCompareRunButtons() {
    const anyActive = !compareState.panes.hermes.done || !compareState.panes.agy.done;
    compareState.running = anyActive;
    const runBtn = $('#compare-run-btn');
    const stopBtn = $('#compare-stop-btn');
    if (runBtn) {
      runBtn.disabled = anyActive;
      runBtn.textContent = anyActive ? 'Streaming both…' : '⚡ Race Both Engines';
    }
    if (stopBtn) stopBtn.classList.toggle('is-hidden', !anyActive);
  }

  async function stopCompareRace() {
    for (const eng of ['hermes', 'agy']) {
      const p = compareState.panes[eng];
      if (p.es) {
        try { p.es.close(); } catch {}
        p.es = null;
      }
      if (p.jobId && !p.done) {
        apiJson(`/api/chat/stop/${encodeURIComponent(p.jobId)}`, { method: 'POST', body: {} }).catch(() => {});
      }
      p.done = true;
      const metaEl = $(`#compare-meta-${eng}`);
      if (metaEl && !metaEl.textContent.includes('Done')) metaEl.textContent = 'Stopped';
    }
    updateCompareRunButtons();
    toast('Stopped split comparison streams');
  }

  async function launchCompareStream(eng, prompt) {
    const pane = compareState.panes[eng];
    const bodyEl = $(`#compare-body-${eng}`);
    const metaEl = $(`#compare-meta-${eng}`);
    if (pane.es) {
      try { pane.es.close(); } catch {}
      pane.es = null;
    }
    pane.jobId = null;
    pane.text = '';
    pane.done = false;
    pane.startedAt = performance.now();
    if (metaEl) metaEl.textContent = 'Starting…';
    if (bodyEl) bodyEl.innerHTML = '<div class="empty-inline">Connecting stream…</div>';
    updateCompareRunButtons();

    try {
      const res = await apiJson('/api/chat/run', {
        method: 'POST',
        body: {
          engine: eng,
          prompt,
          message: prompt,
          auto_bot: false
        }
      });
      const jobId = res.job_id || res.jobId || res.id;
      pane.jobId = jobId;
      if (!jobId) {
        pane.text = String(res.text || res.reply || res.output || '');
        if (bodyEl) bodyEl.innerHTML = renderMarkdown(pane.text || '_Empty response_');
        pane.done = true;
        if (metaEl) metaEl.textContent = `Done · ${((performance.now() - pane.startedAt) / 1000).toFixed(1)}s`;
        updateCompareRunButtons();
        return;
      }

      const streamUrl = appendAuthToUrl(`/api/chat/stream/${encodeURIComponent(jobId)}`);
      const es = new EventSource(streamUrl);
      pane.es = es;
      if (metaEl) metaEl.textContent = 'Streaming…';

      const finishPane = (label) => {
        if (pane.es) {
          try { pane.es.close(); } catch {}
          pane.es = null;
        }
        pane.done = true;
        const sec = ((performance.now() - pane.startedAt) / 1000).toFixed(1);
        if (metaEl) metaEl.textContent = `${label} · ${sec}s`;
        if (bodyEl) bodyEl.innerHTML = renderMarkdown(pane.text || '_No output_');
        updateCompareRunButtons();
      };

      es.addEventListener('token', (ev) => {
        try {
          const d = JSON.parse(ev.data || '{}');
          const chunk = d.delta ?? d.text ?? d.chunk ?? '';
          if (chunk) {
            pane.text += chunk;
            if (bodyEl) {
              bodyEl.innerHTML = renderMarkdown(pane.text);
              bodyEl.scrollTop = bodyEl.scrollHeight;
            }
          }
        } catch {}
      });
      es.addEventListener('delta', (ev) => {
        try {
          const d = JSON.parse(ev.data || '{}');
          const chunk = d.delta ?? d.text ?? d.chunk ?? '';
          if (chunk) {
            pane.text += chunk;
            if (bodyEl) {
              bodyEl.innerHTML = renderMarkdown(pane.text);
              bodyEl.scrollTop = bodyEl.scrollHeight;
            }
          }
        } catch {}
      });
      es.addEventListener('done', (ev) => {
        try {
          const d = JSON.parse(ev.data || '{}');
          if (!pane.text && (d.text || d.reply || d.output)) pane.text = String(d.text || d.reply || d.output);
        } catch {}
        finishPane('Done');
      });
      es.addEventListener('error', (ev) => {
        if (ev?.data) {
          try {
            const d = JSON.parse(ev.data);
            if (d.message || d.error) pane.text += `\n\n> Error: ${d.message || d.error}`;
          } catch {}
        }
        finishPane(pane.text ? 'Done' : 'Error');
      });
    } catch (err) {
      pane.text = `Error: ${err.message}`;
      pane.done = true;
      if (bodyEl) bodyEl.innerHTML = renderMarkdown(pane.text);
      if (metaEl) metaEl.textContent = 'Error';
      updateCompareRunButtons();
    }
  }

  async function runCompareRace() {
    const inp = $('#compare-prompt-input');
    const prompt = (inp?.value || '').trim();
    if (!prompt) {
      toast('Enter a prompt to race Hermes vs AGY');
      return;
    }
    compareState.prompt = prompt;
    haptic('confirm');
    await Promise.all([
      launchCompareStream('hermes', prompt),
      launchCompareStream('agy', prompt)
    ]);
  }

  function adoptCompareResult(eng) {
    const pane = compareState.panes[eng];
    if (!pane || !pane.text.trim()) {
      toast(`Wait for ${eng.toUpperCase()} to return a reply first`);
      return;
    }
    const prompt = compareState.prompt || ($('#compare-prompt-input')?.value || '').trim() || 'Compared prompt';
    state.messages.push({
      id: `u-cmp-${Date.now()}`,
      role: 'user',
      engine: eng,
      text: prompt,
      streaming: false
    });
    state.messages.push({
      id: `a-cmp-${Date.now() + 1}`,
      role: 'assistant',
      engine: eng,
      model: `${eng} (split compare winner)`,
      text: pane.text,
      streaming: false
    });
    setEngine(eng);
    saveChatHistory();
    renderChatFeed();
    closeCompareModal();
    switchTab('chat');
    haptic('confirm');
    toast(`Adopted ${eng.toUpperCase()} reply into Chat`);
  }

  // --------------------------------------------------------------------------
  // 02 · LIVE AGENT FLEET & HARDWARE HUD
  // --------------------------------------------------------------------------

  function getSelectedHudAgent() {
    const agents = state.hudOverview?.agents || [];
    return agents.find((a) => a.uid === state.hudSelectedUid) || null;
  }

  function startHudAutoPoll() {
    stopHudAutoPoll();
    if (!state.hudAutoPoll) return;
    state.hudPollTimer = setInterval(() => {
      if (state.tab === 'hud' && !document.hidden) {
        loadFleetHud(false);
      }
    }, 4000);
  }

  function stopHudAutoPoll() {
    if (state.hudPollTimer) {
      clearInterval(state.hudPollTimer);
      state.hudPollTimer = null;
    }
  }

  function toggleHudAutoPoll() {
    state.hudAutoPoll = !state.hudAutoPoll;
    const btn = $('#hud-autopoll-btn');
    if (btn) {
      btn.classList.toggle('is-active', state.hudAutoPoll);
      btn.setAttribute('aria-pressed', state.hudAutoPoll ? 'true' : 'false');
      btn.textContent = state.hudAutoPoll ? 'Live 4s' : 'Paused';
    }
    if (state.hudAutoPoll && state.tab === 'hud') {
      startHudAutoPoll();
      loadFleetHud(true);
    } else {
      stopHudAutoPoll();
    }
  }

  function updateHudNavBadge(summary) {
    const badge = $('#rail-hud-badge');
    if (!badge || !summary) return;
    const working = Number(summary.working || 0);
    const attention = Number(summary.attention || 0) + Number(summary.error || 0);
    const total = Number(summary.total_tabs || 0);
    badge.classList.remove('is-hidden', 'has-working', 'has-attention');
    if (attention > 0) {
      badge.classList.add('has-attention');
      badge.textContent = `${attention}!`;
    } else if (working > 0) {
      badge.classList.add('has-working');
      badge.textContent = `${working}⚡`;
    } else {
      badge.textContent = `${total}`;
    }
  }

  async function loadFleetHud(force = false) {
    if (state.hudLoading) return;
    state.hudLoading = true;
    try {
      const data = await apiJson(`/api/fleet/overview${force ? '?refresh=1' : ''}`);
      state.hudOverview = data;
      renderHudSummary();
      renderHudAttentionBar();
      renderHudAgentList();
      renderHudHardware();
      renderHudSurfaces();
      renderHudStorage();
      renderHudResumable();
      updateHudNavBadge(data.summary);

      const agents = data.agents || [];
      if (!state.hudSelectedUid || !agents.some((a) => a.uid === state.hudSelectedUid)) {
        const preferred =
          agents.find((a) => a.status === 'working' && a.session_id !== 1) ||
          agents.find((a) => a.runtime === 'agy' && a.session_id !== 1) ||
          agents[0];
        if (preferred) {
          state.hudSelectedUid = preferred.uid;
          renderHudAgentList();
          renderHudInspectorFromAgent(preferred);
        }
      } else {
        const cur = getSelectedHudAgent();
        if (cur) renderHudInspectorFromAgent(cur, false);
        if (state.tab === 'hud') pollSelectedHudScreen(false);
      }
    } catch (err) {
      if (state.tab === 'hud') {
        const list = $('#hud-agent-list');
        if (list) list.innerHTML = `<div class="empty-inline">Fleet HUD probe failed: ${escapeHtml(err.message)}</div>`;
      }
    } finally {
      state.hudLoading = false;
    }
  }

  function renderHudSummary() {
    const s = state.hudOverview?.summary;
    if (!s) return;
    const rt = s.by_runtime || {};
    const set = (sel, txt) => {
      const el = $(sel);
      if (el) el.textContent = txt;
    };
    set('#hud-kpi-total', `${s.total_tabs || 0}`);
    set('#hud-kpi-runtimes', `AGY ${rt.agy || 0} · Muse ${rt.muse || 0} · Hermes ${rt.hermes || 0}`);
    set('#hud-kpi-working', `${s.working || 0}`);
    set('#hud-kpi-idle', `Idle ${s.idle || 0} · Attn ${(s.attention || 0) + (s.error || 0)}`);
    set('#hud-kpi-hw', `${s.serial_boards || 0} USB · ${s.adb_devices || 0} ADB`);
    const boards = state.hudOverview?.hardware?.serial_boards || [];
    set(
      '#hud-kpi-hw-sub',
      boards.length ? boards.map((b) => b.device.replace('/dev/', '')).join(' · ') : 'No USB boards attached'
    );
    set('#hud-kpi-surfaces', `${s.surfaces_online || 0}/${s.surfaces_total || 0}`);
    const ts = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    set('#hud-kpi-updated', `Polled ${ts}`);
  }

  function renderHudAgentList() {
    const list = $('#hud-agent-list');
    if (!list) return;
    const all = state.hudOverview?.agents || [];
    const filt = state.hudFilter;
    const q = state.hudSearch;

    const filtered = all.filter((a) => {
      if (filt === 'working' && a.status !== 'working') return false;
      if (filt === 'idle' && a.status !== 'idle') return false;
      if (filt === 'attention' && !['attention', 'error'].includes(a.status)) return false;
      if (['agy', 'muse', 'hermes'].includes(filt) && a.runtime !== filt) return false;
      if (q) {
        const hay = `${a.title} ${a.runtime} ${a.cwd} ${a.preview} ${a.conversation_id}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const countEl = $('#hud-roster-count');
    if (countEl) countEl.textContent = `${filtered.length} / ${all.length}`;

    if (!filtered.length) {
      list.innerHTML = '<div class="empty-inline">No Konsole sessions match this filter.</div>';
      return;
    }

    list.innerHTML = filtered
      .map((a) => {
        const selected = a.uid === state.hudSelectedUid ? ' is-selected' : '';
        const rtCls = a.runtime === 'muse' ? ' hud-rt-pill--muse' : a.runtime === 'hermes' ? ' hud-rt-pill--hermes' : '';
        const dot = a.status === 'working' ? '<span class="hud-pulse-dot" aria-hidden="true"></span>' : '';
        const rss = a.rss_mb ? `${Math.round(a.rss_mb)} MB` : '';
        const bgTag = a.background_tasks > 0 ? ` · ${a.background_tasks} bg` : '';
        const shortCwd = (a.cwd || '').replace('/home/zoth', '~');
        return `
          <div class="hud-agent-card${selected}" role="button" tabindex="0" data-hud-uid="${escapeHtml(a.uid)}" data-status="${escapeHtml(a.status)}">
            <div class="hud-agent-top">
              <div class="hud-agent-title-row">
                <span class="hud-tab-num">#${a.session_id}</span>
                <span class="hud-agent-name">${escapeHtml(a.title)}</span>
              </div>
              <span class="hud-rt-pill${rtCls}">${escapeHtml(a.runtime)}</span>
              <span class="hud-st-pill hud-st-pill--${escapeHtml(a.status)}">${dot}${escapeHtml(a.status)}</span>
            </div>
            <div class="hud-agent-preview">${escapeHtml(a.preview)}</div>
            <div class="hud-agent-foot">
              <span>${escapeHtml(shortCwd || a.process_name || '—')}${escapeHtml(bgTag)}${rss ? ` · ${rss}` : ''}</span>
              <button class="ghost-btn ghost-btn--sm" type="button" data-hud-quick-focus="1" data-service="${escapeHtml(a.service)}" data-session="${a.session_id}">Focus</button>
            </div>
          </div>`;
      })
      .join('');
  }

  function renderHudInspectorFromAgent(ag, updateScreen = true) {
    if (!ag) return;
    const badges = $('#hud-inspector-badges');
    if (badges) {
      const rtCls = ag.runtime === 'muse' ? ' hud-rt-pill--muse' : ag.runtime === 'hermes' ? ' hud-rt-pill--hermes' : '';
      const dot = ag.status === 'working' ? '<span class="hud-pulse-dot" aria-hidden="true"></span>' : '';
      badges.innerHTML = `
        <span class="hud-rt-pill${rtCls}">${escapeHtml(ag.runtime)}</span>
        <span class="hud-st-pill hud-st-pill--${escapeHtml(ag.status)}">${dot}${escapeHtml(ag.status)}</span>
        <span class="meta-label">TAB #${ag.session_id} · PID ${ag.pid || '—'}</span>`;
    }
    const titleEl = $('#hud-inspector-title');
    if (titleEl) titleEl.textContent = ag.title || `Tab #${ag.session_id}`;
    const metaEl = $('#hud-inspector-meta');
    if (metaEl) {
      const cid = ag.conversation_id ? ` · ID ${ag.conversation_id.slice(0, 14)}…` : '';
      metaEl.textContent = `${ag.status_detail || ag.status} · ${(ag.cwd || '~').replace('/home/zoth', '~')}${cid}`;
    }
    if (updateScreen) {
      const pre = $('#hud-terminal-pre');
      if (pre && ag.screen_tail) {
        pre.textContent = ag.screen_tail;
        if ($('#hud-autoscroll-check')?.checked) pre.scrollTop = pre.scrollHeight;
      }
    }
  }

  function selectHudAgent(uid) {
    state.hudSelectedUid = uid;
    renderHudAgentList();
    const ag = getSelectedHudAgent();
    if (ag) {
      renderHudInspectorFromAgent(ag, true);
      pollSelectedHudScreen(false);
    }
  }

  async function pollSelectedHudScreen(showToast = false) {
    const ag = getSelectedHudAgent();
    if (!ag) return;
    try {
      const qs = new URLSearchParams({
        service: ag.service,
        session: String(ag.session_id),
        lines: '140'
      });
      const data = await apiJson(`/api/fleet/screen?${qs.toString()}`);
      const pre = $('#hud-terminal-pre');
      if (pre) {
        const nearBottom = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 60;
        pre.textContent = data.text || '(empty terminal)';
        if ($('#hud-autoscroll-check')?.checked || nearBottom) {
          pre.scrollTop = pre.scrollHeight;
        }
      }
      const lineEl = $('#hud-terminal-lines');
      if (lineEl) lineEl.textContent = `LIVE TERMINAL · ${data.total_lines || 0} LINES · ${data.status_detail || data.status}`;
      if (showToast) toast('Terminal output refreshed');
    } catch (err) {
      if (showToast) toast(`Screen poll failed: ${err.message}`);
    }
  }

  async function sendHudPrompt() {
    const ag = getSelectedHudAgent();
    if (!ag) {
      toast('Select an agent tab first');
      return;
    }
    const inp = $('#hud-send-input');
    const text = (inp?.value || '').trim();
    if (!text) return;
    const btn = $('#hud-send-btn');
    if (btn) btn.disabled = true;
    try {
      await apiJson('/api/fleet/send', {
        method: 'POST',
        body: {
          service: ag.service,
          session: String(ag.session_id),
          runtime: ag.runtime,
          text,
          submit: true
        }
      });
      if (inp) inp.value = '';
      haptic('confirm');
      toast(`Sent instruction to ${ag.title}`);
      setTimeout(() => {
        pollSelectedHudScreen(false);
        loadFleetHud(true);
      }, 1100);
    } catch (err) {
      toast(`Send failed: ${err.message}`);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function runHudAction(action) {
    const ag = getSelectedHudAgent();
    if (!ag) {
      toast('Select an agent tab first');
      return;
    }
    await runHudActionOn(ag.service, String(ag.session_id), action);
  }

  async function runHudActionOn(service, session, action) {
    try {
      await apiJson('/api/fleet/action', {
        method: 'POST',
        body: { service, session: String(session), action }
      });
      haptic('tick');
      const labels = {
        focus: 'Focused Konsole tab',
        enter: 'Sent Enter',
        escape: 'Sent Escape',
        ctrl_c: 'Sent Ctrl+C'
      };
      toast(labels[action] || `Action ${action} sent`);
      setTimeout(() => {
        pollSelectedHudScreen(false);
        loadFleetHud(true);
      }, 800);
    } catch (err) {
      toast(`Action failed: ${err.message}`);
    }
  }

  async function spawnHudAgent() {
    const runtime = $('#hud-spawn-runtime')?.value || 'agy';
    const title = ($('#hud-spawn-title')?.value || '').trim();
    const cwd = ($('#hud-spawn-cwd')?.value || '/home/zoth').trim();
    const resume_id = ($('#hud-spawn-resume')?.value || '').trim();
    const prompt = ($('#hud-spawn-prompt')?.value || '').trim();
    const focus = Boolean($('#hud-spawn-focus')?.checked);
    const btn = $('#hud-spawn-submit-btn');
    if (btn) btn.disabled = true;
    try {
      const res = await apiJson('/api/fleet/spawn', {
        method: 'POST',
        body: { runtime, title, cwd, resume_id, prompt, focus }
      });
      haptic('confirm');
      toast(`Launched ${res.title} in Tab #${res.session_id}`);
      if ($('#hud-spawn-prompt')) $('#hud-spawn-prompt').value = '';
      if ($('#hud-spawn-resume')) $('#hud-spawn-resume').value = '';
      $('#hud-spawn-card')?.classList.add('is-hidden');
      state.hudSelectedUid = `${res.service}:/Sessions/${res.session_id}`;
      setTimeout(() => loadFleetHud(true), 1200);
    } catch (err) {
      toast(`Spawn failed: ${err.message}`);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function resumeHudSession(runtime, id, title) {
    try {
      const cleanTitle = `${(runtime || 'agy').toUpperCase()} · ${(title || id).slice(0, 22)}`;
      const res = await apiJson('/api/fleet/spawn', {
        method: 'POST',
        body: {
          runtime: runtime || 'agy',
          title: cleanTitle,
          cwd: '/home/zoth',
          resume_id: id,
          prompt: '',
          focus: false
        }
      });
      haptic('confirm');
      toast(`Resumed ${cleanTitle} in Tab #${res.session_id}`);
      state.hudSelectedUid = `${res.service}:/Sessions/${res.session_id}`;
      setTimeout(() => loadFleetHud(true), 1400);
    } catch (err) {
      toast(`Resume failed: ${err.message}`);
    }
  }

  function renderHudHardware() {
    const el = $('#hud-hardware-list');
    const pill = $('#hud-hw-pill');
    if (!el) return;
    const hw = state.hudOverview?.hardware || { serial_boards: [], adb_devices: [] };
    const boards = hw.serial_boards || [];
    const adbs = hw.adb_devices || [];
    if (pill) pill.textContent = `${boards.length + adbs.length}`;

    if (!boards.length && !adbs.length) {
      el.innerHTML = '<div class="empty-inline">No USB serial boards or ADB headsets detected.</div>';
      return;
    }

    const rows = [];
    for (const b of boards) {
      const holderTxt = b.holders?.length
        ? `Held by ${b.holders.map((h) => `${h.comm}(${h.pid})`).join(', ')}`
        : b.in_use
          ? 'Active / Flashing'
          : 'Ready (idle port)';
      const verTag = b.live_meta?.deck_version ? ` · v${b.live_meta.deck_version}` : '';
      const openBtn = b.app_url
        ? `<a class="ghost-btn ghost-btn--sm" href="${escapeHtml(b.app_url)}" target="_blank" rel="noopener noreferrer">Open App ↗</a>`
        : '';
      rows.push(`
        <div class="hud-hw-row">
          <div class="hud-hw-main">
            <div class="hud-hw-name">${escapeHtml(b.name)}${escapeHtml(verTag)}</div>
            <div class="hud-hw-sub">${escapeHtml(b.device)} · ${escapeHtml(b.project || 'serial')} · ${escapeHtml(holderTxt)}</div>
          </div>
          <span class="hud-st-pill ${b.in_use ? 'hud-st-pill--working' : 'hud-st-pill--idle'}">${b.in_use ? 'active' : 'ready'}</span>
          ${openBtn}
        </div>`);
    }
    for (const d of adbs) {
      rows.push(`
        <div class="hud-hw-row">
          <div class="hud-hw-main">
            <div class="hud-hw-name">ADB · ${escapeHtml(d.model)}</div>
            <div class="hud-hw-sub">${escapeHtml(d.serial)} · ${escapeHtml(d.detail || d.state)}</div>
          </div>
          <span class="hud-st-pill ${d.state === 'device' ? 'hud-st-pill--working' : 'hud-st-pill--attention'}">${escapeHtml(d.state)}</span>
        </div>`);
    }
    el.innerHTML = rows.join('');
  }

  function renderHudSurfaces() {
    const el = $('#hud-surfaces-grid');
    const pill = $('#hud-surfaces-pill');
    if (!el) return;
    const surfs = state.hudOverview?.live_surfaces || [];
    const up = surfs.filter((s) => s.online).length;
    if (pill) pill.textContent = `${up}/${surfs.length}`;
    if (!surfs.length) {
      el.innerHTML = '<div class="empty-inline">No companion apps configured.</div>';
      return;
    }
    el.innerHTML = surfs
      .map((s) => {
        const lat = s.latency_ms != null ? `${s.latency_ms} ms` : s.external ? 'tailscale' : 'offline';
        const portTxt = s.port ? `:${s.port}` : 'remote';
        return `
          <a class="hud-surface-card" href="${escapeHtml(s.url)}" target="_blank" rel="noopener noreferrer">
            <div class="hud-surface-top">
              <span class="hud-surface-name">${escapeHtml(s.name)}</span>
              <span class="hud-surface-dot${s.online ? ' is-up' : ''}" title="${s.online ? 'Online' : 'Offline'}"></span>
            </div>
            <div class="hud-surface-meta">${escapeHtml(portTxt)} · ${escapeHtml(lat)}</div>
          </a>`;
      })
      .join('');
  }

  function renderHudAttentionBar() {
    const bar = $('#hud-attention-bar');
    if (!bar) return;
    const alerts = (state.hudOverview?.agents || []).filter((a) => ['attention', 'error'].includes(a.status));
    bar.classList.toggle('is-hidden', alerts.length === 0);
    if (!alerts.length) {
      bar.innerHTML = '';
      return;
    }
    bar.innerHTML = alerts
      .map((a) => `
        <div class="hud-attention-item">
          <div class="hud-attention-copy">
            <strong>#${a.session_id} ${escapeHtml(a.title)}</strong> — ${escapeHtml(a.status_detail || a.status)}
          </div>
          <div class="hud-header-actions">
            <button class="ghost-btn ghost-btn--sm" type="button" data-hud-attn-select="${escapeHtml(a.uid)}">Inspect</button>
            <button class="ghost-btn ghost-btn--sm" type="button" data-hud-attn-act="enter" data-service="${escapeHtml(a.service)}" data-session="${a.session_id}">Enter</button>
            <button class="ghost-btn ghost-btn--sm" type="button" data-hud-attn-act="focus" data-service="${escapeHtml(a.service)}" data-session="${a.session_id}">Focus</button>
          </div>
        </div>`)
      .join('');
  }

  async function sendHudBroadcast() {
    const scope = $('#hud-broadcast-scope')?.value || 'idle';
    const inp = $('#hud-broadcast-input');
    const text = (inp?.value || '').trim();
    if (!text) return;
    const btn = $('#hud-broadcast-send-btn');
    if (btn) btn.disabled = true;
    try {
      const res = await apiJson('/api/fleet/broadcast', {
        method: 'POST',
        body: { scope, text, exclude_tab1: true }
      });
      if (inp) inp.value = '';
      haptic('confirm');
      toast(`Broadcast sent to ${res.sent_count}/${res.total_matched} agents (${scope})`);
      $('#hud-broadcast-card')?.classList.add('is-hidden');
      setTimeout(() => loadFleetHud(true), 1200);
    } catch (err) {
      toast(`Broadcast failed: ${err.message}`);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function renderHudStorage() {
    const el = $('#hud-storage-grid');
    if (!el) return;
    const drives = state.hudOverview?.storage || [];
    if (!drives.length) {
      el.innerHTML = '<div class="empty-inline">No storage volumes reported.</div>';
      return;
    }
    el.innerHTML = drives
      .map((d) => {
        const pct = Math.min(100, Math.max(0, Number(d.used_pct || 0)));
        const badgeCls = d.mounted ? 'hud-st-pill--working' : 'hud-st-pill--attention';
        const badgeTxt = d.mounted ? `${d.free_human} free` : 'unmounted';
        const browseKey = d.id === 'my-passport' ? 'passport' : d.id === 'gdrive20tb' ? 'gdrive' : d.id === 'zoth-dev' ? 'zoth-dev' : '';
        const browseBtn = d.mounted && browseKey
          ? `<button class="ghost-btn ghost-btn--sm" type="button" data-hud-browse-drive="${browseKey}">Browse</button>`
          : '';
        const actionBtn = !d.mounted && d.can_mount
          ? '<button class="ghost-btn ghost-btn--sm" type="button" data-hud-mount-passport="1">Mount</button>'
          : d.mount
            ? `<button class="ghost-btn ghost-btn--sm" type="button" data-hud-copy-mount="${escapeHtml(d.mount)}">Copy path</button>`
            : '';
        return `
          <div class="hud-drive-tile">
            <div class="hud-drive-head">
              <span class="hud-drive-name">${escapeHtml(d.name)}</span>
              <span class="hud-st-pill ${badgeCls}">${escapeHtml(badgeTxt)}</span>
            </div>
            <div class="hud-drive-bar"><span class="hud-drive-fill" style="width:${pct}%"></span></div>
            <div class="hud-drive-meta">${escapeHtml(d.used_human || '—')} / ${escapeHtml(d.total_human || '—')} (${pct}%) · ${escapeHtml(d.mount || d.device || '')}</div>
            <div class="hud-drive-actions">${browseBtn}${actionBtn}</div>
          </div>`;
      })
      .join('');
  }

  async function openHudDriveBrowser(drive, relPath = '') {
    const panel = $('#hud-drive-browser');
    const list = $('#hud-browser-list');
    const crumb = $('#hud-browser-crumb');
    if (!panel || !list) return;
    panel.classList.remove('is-hidden');
    state.hudBrowserDrive = drive;
    state.hudBrowserPath = relPath;
    if (crumb) crumb.textContent = `${drive.toUpperCase()} · /${relPath || ''}`;
    list.innerHTML = '<div class="empty-inline">Listing directory…</div>';
    try {
      const qs = new URLSearchParams({ drive, path: relPath });
      const data = await apiJson(`/api/fleet/storage/ls?${qs.toString()}`);
      const entries = data.entries || [];
      if (!entries.length) {
        list.innerHTML = '<div class="empty-inline">Empty folder.</div>';
        return;
      }
      list.innerHTML = entries
        .map((e) => {
          const nameEl = e.is_dir
            ? `<span class="hud-browser-name is-dir" data-hud-dir-rel="${escapeHtml(e.rel_path)}">▸ ${escapeHtml(e.name)}/</span>`
            : `<span class="hud-browser-name">${escapeHtml(e.name)}</span>`;
          return `
            <div class="hud-browser-row">
              ${nameEl}
              <span class="hud-browser-meta">${escapeHtml(e.size_human)} · ${escapeHtml(e.mtime || '')}</span>
              <button class="ghost-btn ghost-btn--sm" type="button" data-hud-copy-entry="${escapeHtml(e.full_path)}">Copy</button>
            </div>`;
        })
        .join('');
    } catch (err) {
      list.innerHTML = `<div class="empty-inline">Browse failed: ${escapeHtml(err.message)}</div>`;
    }
  }

  async function mountPassportDrive() {
    try {
      const res = await apiJson('/api/fleet/storage/mount', { method: 'POST', body: {} });
      toast(res.mount ? `Mounted My Passport at ${res.mount}` : 'My Passport mounted');
      loadFleetHud(true);
    } catch (err) {
      toast(`Mount failed: ${err.message}`);
    }
  }

  async function runHudStorageBackup(target) {
    toast(`Backing up Zoth Bot OS to ${target === 'both' ? 'My Passport + Google Drive' : 'My Passport'}…`);
    try {
      const res = await apiJson('/api/fleet/storage/backup', { method: 'POST', body: { target } });
      const parts = [];
      if (res.targets?.passport?.ok) parts.push(`Passport (${res.targets.passport.files.length} files)`);
      if (res.targets?.gdrive?.ok) parts.push(`Google Drive (${res.targets.gdrive.files.length} files)`);
      haptic('confirm');
      toast(parts.length ? `Backed up: ${parts.join(' + ')}` : 'Backup completed with warnings');
    } catch (err) {
      toast(`Backup failed: ${err.message}`);
    }
  }

  function renderHudResumable() {
    const el = $('#hud-resumable-list');
    const count = $('#hud-resumable-count');
    if (!el) return;
    const items = state.hudOverview?.resumable_sessions || [];
    if (count) count.textContent = `${items.length}`;
    if (!items.length) {
      el.innerHTML = '<div class="empty-inline">No recent sessions found.</div>';
      return;
    }
    el.innerHTML = items
      .map((s) => {
        const act = s.is_open
          ? '<span class="hud-st-pill hud-st-pill--working">Open</span>'
          : `<button class="ghost-btn ghost-btn--sm" type="button" data-hud-resume-id="${escapeHtml(s.id)}" data-hud-resume-runtime="${escapeHtml(s.runtime)}" data-hud-resume-title="${escapeHtml(s.title)}">Resume</button>`;
        return `
          <div class="hud-resumable-row">
            <div class="hud-resumable-info">
              <div class="hud-resumable-title">${escapeHtml(s.title)}</div>
              <div class="hud-resumable-meta">${escapeHtml(s.runtime.toUpperCase())} · ${escapeHtml(s.updated_at || '')} · ${escapeHtml(s.id.slice(0, 12))}</div>
            </div>
            ${act}
          </div>`;
      })
      .join('');
  }

  function init() {
    if (navigator.userAgent.includes('ZothBotOS-Android') || Boolean(window.ZothNative)) {
      document.body.classList.add('is-android-shell');
    }
    initAndroidNativeBridgeHooks();
    applyTheme(state.theme);
    restoreChatHistory();
    bindEvents();
    loadNativeShellState();
    setEngine(state.engine || 'hermes');
    renderChatFeed();
    renderQrCode('#tailscale-qr', state.tailscaleUrl);
    applyShareSheetParams();
    loadModels();
    loadBots(false);
    loadThreads(true);
    loadSystemStatus();
    loadFleetHud(false);
    checkAppUpdate(false);
    recoverOrPollActiveJobs(true);
    initMobileGestures();
    registerServiceWorker();
    const urlTab = new URLSearchParams(window.location.search).get('tab') || (window.location.hash || '').replace(/^#/, '');
    if (['chat', 'hud', 'bots', 'bolt', 'convos', 'social', 'cove', 'system'].includes(urlTab)) {
      switchTab(urlTab);
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
