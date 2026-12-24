/**
 * Shared XSS/injection helpers for QyverixAI frontend.
 * Loaded by index.html; tested via frontend/tests/*.test.mjs
 */
(function (global) {
  const ALLOWED_PRIORITIES = new Set(['high', 'medium', 'low']);
  const ALLOWED_SEVERITIES = new Set(['error', 'warning', 'info']);
  const STORED_ENTRY_LIMITS = { lang: 64, ts: 64, preview: 120 };
  const API_ERROR_MAX_LEN = 180;
  const HTTP_RATE_LIMIT = 429;
  const HTTP_SERVER_ERROR = 500;
  const INTERNAL_ERROR_RE = /traceback \(most recent call|file "[^"]+", line \d+|sqlalchemy|psycopg|sqlite3|^\s*at\s+\S+\s+\(/i;

  const FAV_HEART_SVG =
    '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">' +
    '<path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"/></svg>';

  function escHtml(s) {
    return String(s ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function sanitizeClientCode(text) {
    return String(text ?? '')
      .replace(/\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)/g, '')
      .replace(/\x1b\[[0-9;?]*[A-Za-z]/g, '')
      .replace(/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/g, '');
  }

  function safePriorityClass(priority) {
    const key = String(priority || '').toLowerCase();
    return ALLOWED_PRIORITIES.has(key) ? key : 'medium';
  }

  function safeSeverityClass(severity) {
    const key = String(severity || '').toLowerCase();
    return ALLOWED_SEVERITIES.has(key) ? key : 'info';
  }

  function safeCssToken(value, fallback) {
    const token = String(value || '').trim().replace(/\s+/g, '-');
    return /^[a-z0-9_-]+$/i.test(token) ? token : fallback;
  }

  function safeHistoryId(id) {
    const n = Number(id);
    return Number.isFinite(n) && n > 0 ? n : null;
  }

  function normalizeStoredEntry(entry) {
    if (!entry || typeof entry !== 'object') return null;
    const id = safeHistoryId(entry.id);
    if (id === null) return null;
    return {
      id,
      code: typeof entry.code === 'string' ? entry.code : '',
      result: entry.result ?? null,
      lang: typeof entry.lang === 'string' ? entry.lang.slice(0, STORED_ENTRY_LIMITS.lang) : '?',
      ts: typeof entry.ts === 'string' ? entry.ts.slice(0, STORED_ENTRY_LIMITS.ts) : '',
      preview: typeof entry.preview === 'string' ? entry.preview.slice(0, STORED_ENTRY_LIMITS.preview) : '',
    };
  }

  /**
   * Stable, user-safe failure responses. Every failure maps to the same shape:
   * { ok: false, code, message, retryable }. Raw error text, stack traces and
   * server details never reach `message`; they go to the log only.
   */
  const FAILURE_RESPONSES = {
    TIMEOUT: { message: 'The request took too long. Please try again.', retryable: true },
    NETWORK: { message: 'Could not reach the server. Check your connection and the API URL.', retryable: true },
    RATE_LIMITED: { message: 'The analysis provider is busy or over its quota. Try again later or use rule-based mode.', retryable: true },
    PROVIDER_UNAVAILABLE: { message: 'The server could not complete the request. Please try again in a moment.', retryable: true },
    UNAUTHORIZED: { message: 'Not authorised. Check your sign-in or API settings.', retryable: false },
    NOT_FOUND: { message: 'The requested item was not found or has expired.', retryable: false },
    INVALID_REQUEST: { message: 'The request was not accepted. Check your input and try again.', retryable: false },
    STORAGE_FULL: { message: 'Browser storage is full. Clear some history and try again.', retryable: false },
    STORAGE_UNAVAILABLE: { message: 'Browser storage is unavailable, so this could not be saved.', retryable: false },
    INVALID_DATA: { message: 'Saved data was unreadable and has been ignored.', retryable: false },
    UNKNOWN: { message: 'Something went wrong. Please try again.', retryable: false },
  };

  function classifyFailureCode(err) {
    const name = String((err && err.name) || '');
    const status = Number(err && err.status);
    if (name === 'TimeoutError' || name === 'AbortError') return 'TIMEOUT';
    if (name === 'QuotaExceededError' || name === 'NS_ERROR_DOM_QUOTA_REACHED' || (err && (err.code === 22 || err.code === 1014))) {
      return 'STORAGE_FULL';
    }
    if (name === 'SecurityError' || name === 'InvalidStateError') return 'STORAGE_UNAVAILABLE';
    if (name === 'SyntaxError') return 'INVALID_DATA';
    if (Number.isFinite(status)) {
      if (status === 401 || status === 403) return 'UNAUTHORIZED';
      if (status === 404 || status === 410) return 'NOT_FOUND';
      if (status === 402 || status === 429) return 'RATE_LIMITED';
      if (status === 408 || status === 504) return 'TIMEOUT';
      if (status >= 500) return 'PROVIDER_UNAVAILABLE';
      if (status >= 400) return 'INVALID_REQUEST';
    }
    if (name === 'TypeError') return 'NETWORK';
    return 'UNKNOWN';
  }

  function defaultFailureLogger(entry) {
    if (typeof console !== 'undefined' && typeof console.warn === 'function') {
      console.warn('[QyverixAI]', entry);
    }
  }

  /**
   * Convert any thrown value or failed-response descriptor into a stable failure.
   * Pass `{ status }` objects for HTTP failures. The log line carries the
   * operation, code, status and error name (no source code or user content).
   */
  function toStableFailure(err, { operation = 'unknown', logger = defaultFailureLogger } = {}) {
    const code = classifyFailureCode(err);
    const known = FAILURE_RESPONSES[code];
    const status = Number(err && err.status);
    try {
      if (typeof logger === 'function') {
        logger({
          operation,
          code,
          status: Number.isFinite(status) ? status : undefined,
          errorName: String((err && err.name) || typeof err).slice(0, 64),
          detail: String((err && err.message) || '').slice(0, 200),
        });
      }
    } catch {
      /* logging must never break the caller */
    }
    return { ok: false, code, message: known.message, retryable: known.retryable };
  }

  function loadStoredHistory(storageKey, storage, options) {
    const store = storage ?? (typeof localStorage !== 'undefined' ? localStorage : null);
    if (!store) return [];
    try {
      const raw = JSON.parse(store.getItem(storageKey) || '[]');
      if (!Array.isArray(raw)) {
        toStableFailure(new SyntaxError('stored history is not an array'), { operation: `load:${storageKey}`, logger: options?.logger });
        return [];
      }
      return raw.map(normalizeStoredEntry).filter(Boolean);
    } catch (err) {
      toStableFailure(err, { operation: `load:${storageKey}`, logger: options?.logger });
      return [];
    }
  }

  function saveStoredHistory(storageKey, entries, storage) {
    const store = storage ?? (typeof localStorage !== 'undefined' ? localStorage : null);
    if (!store) return;
    store.setItem(storageKey, JSON.stringify(entries));
  }

  /**
   * Non-throwing variant of saveStoredHistory for UI code.
   * Returns { ok: true } or a stable failure ({ ok: false, code, message, retryable }).
   */
  function trySaveStoredHistory(storageKey, entries, storage, options) {
    const store = storage ?? (typeof localStorage !== 'undefined' ? localStorage : null);
    if (!store) {
      return toStableFailure({ name: 'SecurityError', message: 'no storage available' }, { operation: `save:${storageKey}`, logger: options?.logger });
    }
    try {
      saveStoredHistory(storageKey, entries, store);
      return { ok: true };
    } catch (err) {
      return toStableFailure(err, { operation: `save:${storageKey}`, logger: options?.logger });
    }
  }

  function createStoredEntry({ code, result, lang, ts, preview }) {
    return {
      id: Date.now(),
      code: sanitizeClientCode(code),
      result: result ?? null,
      lang: String(lang || '?').slice(0, STORED_ENTRY_LIMITS.lang),
      ts: String(ts || '').slice(0, STORED_ENTRY_LIMITS.ts),
      preview: String(preview || '')
        .slice(0, STORED_ENTRY_LIMITS.preview)
        .replace(/\n/g, ' '),
    };
  }

  const CODE_SPAN_STYLE =
    'font-family:var(--font-mono);font-size:0.85em;background:var(--bg);padding:1px 5px;border-radius:4px;border:1px solid var(--border)';

  function renderMarkdown(s) {
    const safe = escHtml(s);
    const codeTokens = [];
    const withPlaceholders = safe.replace(/`([^`\n]+)`/g, (_, code) => {
      const idx = codeTokens.length;
      codeTokens.push(`<code style="${CODE_SPAN_STYLE}">${code}</code>`);
      return `\u0000CODE${idx}\u0000`;
    });

    const formatted = withPlaceholders.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
    return formatted.replace(/\u0000CODE(\d+)\u0000/g, (_, idx) => codeTokens[Number(idx)] ?? '');
  }

  function buildStoredListItemHtml(entry, { favorite = false } = {}) {
    const itemClass = favorite ? 'fav-item' : 'history-item';
    const labelKind = favorite ? 'favorite' : 'history';
    const metaHtml = favorite
      ? `<span class="history-meta" style="opacity:0.5">${FAV_HEART_SVG}</span>`
      : `<span class="history-meta">${escHtml(entry.ts)}</span>`;

    return (
      `<div class="${itemClass}" data-entry-id="${entry.id}" tabindex="0" role="button"` +
      ` aria-label="Load ${labelKind} entry for ${escHtml(entry.lang)} at ${escHtml(entry.ts)}">` +
      `<span class="history-lang">${escHtml(entry.lang || '?')}</span>` +
      `<span class="history-thumb">${escHtml(entry.preview)}…</span>` +
      metaHtml +
      `</div>`
    );
  }

  /** @deprecated Use buildStoredListItemHtml — kept for tests */
  const buildHistoryItemHtml = (entry) => buildStoredListItemHtml(entry);

  function bindStoredListNavigation(listEl, loaderFn) {
    if (!listEl || typeof loaderFn !== 'function') return;

    listEl.addEventListener('click', (e) => {
      const item = e.target.closest('[data-entry-id]');
      if (!item || !listEl.contains(item)) return;
      const id = safeHistoryId(item.dataset.entryId);
      if (id !== null) loaderFn(id);
    });

    listEl.addEventListener('keydown', (e) => {
      if (e.key !== 'Enter' && e.key !== ' ') return;
      const item = e.target.closest('[data-entry-id]');
      if (!item || !listEl.contains(item)) return;
      e.preventDefault();
      const id = safeHistoryId(item.dataset.entryId);
      if (id !== null) loaderFn(id);
    });
  }

  function isEditableShortcutTarget(target) {
    if (!target || typeof target !== 'object') return false;
    const tagName = String(target.tagName || '').toLowerCase();
    return (
      tagName === 'input' ||
      tagName === 'textarea' ||
      tagName === 'select' ||
      target.isContentEditable === true
    );
  }

  function matchesKeyboardShortcut(event, shortcut) {
    if (!event || !shortcut || typeof shortcut.key !== 'string') return false;

    const eventKey = String(event.key || '').toLowerCase();
    const shortcutKey = shortcut.key.toLowerCase();
    if (eventKey !== shortcutKey) return false;

    if (shortcut.mod) {
      if (!event.ctrlKey && !event.metaKey) return false;
    } else if (
      Boolean(event.ctrlKey) !== Boolean(shortcut.ctrl) ||
      Boolean(event.metaKey) !== Boolean(shortcut.meta)
    ) {
      return false;
    }

    return (
      Boolean(event.altKey) === Boolean(shortcut.alt) &&
      Boolean(event.shiftKey) === Boolean(shortcut.shift)
    );
  }

  /**
   * Bind declarative keyboard shortcuts and return a function that removes them.
   * Plain-key shortcuts ignore form fields by default; set allowInEditable when a
   * shortcut is intentionally available while the user is typing.
   */
  function bindKeyboardShortcuts(target, shortcuts) {
    if (!target || typeof target.addEventListener !== 'function') {
      throw new TypeError('A valid keyboard event target is required');
    }

    const bindings = Array.isArray(shortcuts) ? shortcuts : [];
    const onKeydown = (event) => {
      if (event.defaultPrevented || event.repeat || event.isComposing) return;

      for (const shortcut of bindings) {
        if (!shortcut || typeof shortcut.handler !== 'function') continue;
        if (
          !shortcut.allowInEditable &&
          isEditableShortcutTarget(event.target)
        ) {
          continue;
        }
        if (
          typeof shortcut.when === 'function' &&
          !shortcut.when(event)
        ) {
          continue;
        }
        if (!matchesKeyboardShortcut(event, shortcut)) continue;

        if (shortcut.preventDefault !== false) event.preventDefault();
        if (shortcut.stopPropagation) event.stopPropagation();
        shortcut.handler(event);
        break;
      }
    };

    target.addEventListener('keydown', onKeydown);
    return () => target.removeEventListener('keydown', onKeydown);
  }

  /** Minimal card builders used by security tests (mirror panel class rules). */
  function buildIssueCardHtml(issue) {
    return (
      `<div class="issue-card ${safeSeverityClass(issue.severity)}">` +
      `<span class="issue-type">${escHtml(issue.type)}</span>` +
      `<div class="issue-desc">${escHtml(issue.description)}</div>` +
      `</div>`
    );
  }

  function buildSuggestCardHtml(suggestion) {
    return (
      `<div class="suggest-card priority-${safePriorityClass(suggestion.priority)}">` +
      `<div class="suggest-desc">${escHtml(suggestion.description)}</div>` +
      `</div>`
    );
  }

  /**
   * Format ZIP project analysis results as a concise plain-text summary.
   */
  function buildZipPlainTextSummary(result, engine) {
    const lines = ['QyverixAI Plain Text Summary', 'Mode: Project ZIP'];
    if (engine) lines.push(`Engine: ${engine}`);
    if (typeof result.file_count === 'number') {
      const skippedCount = Array.isArray(result.skipped_files) ? result.skipped_files.length : 0;
      lines.push(
        skippedCount > 0
          ? `Files Analyzed: ${result.file_count} (Skipped: ${skippedCount})`
          : `Files Analyzed: ${result.file_count}`,
      );
    }
    if (typeof result.overall_project_score === 'number') {
      const grade = result.grade ? ` (${result.grade})` : '';
      lines.push(`Overall Score: ${result.overall_project_score}/100${grade}`);
    }
    if (result.summary) lines.push(`Summary: ${result.summary}`);

    if (result.files.length > 0) {
      lines.push('', 'File Highlights:');
      result.files.slice(0, 10).forEach((file) => {
        const analysis = file?.analysis || {};
        const score = analysis.suggestions?.overall_score;
        const grade = analysis.suggestions?.grade ? ` (${analysis.suggestions.grade})` : '';
        const issueCount = Array.isArray(analysis.debugging?.issues) ? analysis.debugging.issues.length : 0;
        const lang = file?.language || 'Unknown';
        const scoreText = typeof score === 'number' ? `${score}/100${grade}` : 'N/A';
        lines.push(`- ${file?.filename || 'file'} (${lang}): ${scoreText}, ${issueCount} issue(s)`);
      });
      if (result.files.length > 10) {
        lines.push(`- ...and ${result.files.length - 10} more file(s)`);
      }
    }
    return lines.join('\n');
  }

  /**
   * Format single-file or ZIP project analysis results as a concise plain-text summary
   * suitable for clipboard copy without source code dumps, Markdown, or PDF export.
   */
  function buildPlainTextSummary(result) {
    if (!result || typeof result !== 'object') return '';

    const engine = [result.provider, result.model].filter(Boolean).join(' / ');
    if (Array.isArray(result.files)) {
      return buildZipPlainTextSummary(result, engine);
    }

    const lines = ['QyverixAI Plain Text Summary'];
    if (engine) lines.push(`Engine: ${engine}`);

    if (result.explanation && typeof result.explanation === 'object') {
      const exp = result.explanation;
      if (exp.language) lines.push(`Language: ${exp.language}`);
      if (exp.complexity) {
        const riskText = exp.complexity_risk ? `, Risk: ${exp.complexity_risk}` : '';
        const cyclomatic = typeof exp.cyclomatic_complexity === 'number' ? ` (Cyclomatic: ${exp.cyclomatic_complexity}${riskText})` : '';
        lines.push(`Complexity: ${exp.complexity}${cyclomatic}`);
      }
    }

    if (typeof result.suggestions?.overall_score === 'number') {
      const grade = result.suggestions.grade ? ` (${result.suggestions.grade})` : '';
      lines.push(`Score: ${result.suggestions.overall_score}/100${grade}`);
    }

    if (result.explanation?.summary) {
      lines.push(`Summary: ${result.explanation.summary}`);
    }

    if (result.debugging && typeof result.debugging === 'object') {
      const issues = Array.isArray(result.debugging.issues) ? result.debugging.issues : [];
      lines.push('', `Findings (${issues.length}):`);
      if (result.debugging.summary) lines.push(result.debugging.summary);
      if (issues.length === 0 && !result.debugging.summary) {
        lines.push('- No issues detected.');
      } else {
        issues.slice(0, 8).forEach((issue) => {
          const sev = String(issue?.severity || 'info').toUpperCase();
          const linePart = issue?.line ? ` (Line ${issue.line})` : '';
          const type = issue?.type || 'Issue';
          const desc = issue?.description || '';
          lines.push(`- [${sev}] ${type}${linePart}${desc ? `: ${desc}` : ''}`);
        });
        if (issues.length > 8) {
          lines.push(`- ...and ${issues.length - 8} more finding(s)`);
        }
      }
    }

    if (result.suggestions && typeof result.suggestions === 'object') {
      const items = Array.isArray(result.suggestions.suggestions) ? result.suggestions.suggestions : [];
      if (result.suggestions.next_step || items.length > 0) {
        lines.push('', `Suggestions (${items.length}):`);
        if (result.suggestions.next_step) lines.push(`Next Step: ${result.suggestions.next_step}`);
        items.slice(0, 5).forEach((item) => {
          const prio = String(item?.priority || 'medium').toUpperCase();
          const cat = item?.category || 'General';
          const desc = item?.description || '';
          lines.push(`- [${prio}] ${cat}${desc ? `: ${desc}` : ''}`);
        });
        if (items.length > 5) {
          lines.push(`- ...and ${items.length - 5} more suggestion(s)`);
        }
      }
    }

    return lines.length > 1 || engine ? lines.join('\n') : '';
  }

  const SHARE_TTL_DAYS = 7;
  const MS_PER_HOUR = 3600000;
  const MS_PER_DAY = 86400000;
  const SHARE_TOKEN_RE = /^[A-Za-z0-9_-]{3,128}$/;

  /**
   * Extract a validated share token from a raw token, query string, or share URL.
   */
  function extractShareToken(rawInput) {
    if (typeof rawInput !== 'string') return '';
    const trimmed = rawInput.trim();
    if (!trimmed) return '';

    if (SHARE_TOKEN_RE.test(trimmed)) return trimmed;

    const withoutHash = trimmed.split('#')[0];
    const qIndex = withoutHash.indexOf('?');
    if (qIndex !== -1) {
      const query = withoutHash.slice(qIndex + 1);
      for (const pair of query.split('&')) {
        const eqIdx = pair.indexOf('=');
        if (eqIdx === -1) continue;
        const key = pair.slice(0, eqIdx).trim();
        if (key !== 'share') continue;
        try {
          const val = decodeURIComponent(pair.slice(eqIdx + 1)).trim();
          if (SHARE_TOKEN_RE.test(val)) return val;
        } catch {
          return '';
        }
      }
    }

    const pathOnly = withoutHash.slice(0, qIndex === -1 ? withoutHash.length : qIndex);
    const strippedOrigin = pathOnly.replace(/^https?:\/\/[^/]+/i, '');
    const segments = strippedOrigin.split('/').filter(Boolean);
    const shareIdx = segments.lastIndexOf('share');
    if (shareIdx !== -1 && segments[shareIdx + 1]) {
      const fromPath = segments[shareIdx + 1].trim();
      if (SHARE_TOKEN_RE.test(fromPath)) return fromPath;
    }
    return '';
  }

  /**
   * Compute 7-day expiry metadata for a shared snippet ISO timestamp.
   */
  function computeShareExpiry(createdAt, nowMs = Date.now(), ttlDays = SHARE_TTL_DAYS) {
    if (typeof createdAt !== 'string' || !createdAt.trim()) {
      return { createdLabel: 'Unknown', expiresLabel: 'Unknown', remainingMs: null, expired: false, statusKind: 'unknown', statusLabel: 'Expiry unknown' };
    }

    const raw = createdAt.trim();
    const hasZone = /([zZ]|[+-]\d{2}:?\d{2})$/.test(raw);
    const normalizedIso = hasZone ? raw : `${raw}Z`;
    const createdMs = Date.parse(normalizedIso);
    if (!Number.isFinite(createdMs)) {
      return { createdLabel: 'Unknown', expiresLabel: 'Unknown', remainingMs: null, expired: false, statusKind: 'unknown', statusLabel: 'Expiry unknown' };
    }

    const expiresMs = createdMs + ttlDays * MS_PER_DAY;
    const remainingMs = expiresMs - nowMs;
    const createdLabel = new Date(createdMs).toISOString().slice(0, 16).replace('T', ' ') + ' UTC';
    const expiresLabel = new Date(expiresMs).toISOString().slice(0, 16).replace('T', ' ') + ' UTC';

    if (remainingMs <= 0) {
      return { createdLabel, expiresLabel, remainingMs, expired: true, statusKind: 'expired', statusLabel: 'Expired' };
    }

    const hoursLeft = Math.floor(remainingMs / MS_PER_HOUR);
    if (hoursLeft < 24) {
      const label = hoursLeft < 1 ? 'Expires in <1h' : `Expires in ${hoursLeft}h`;
      return { createdLabel, expiresLabel, remainingMs, expired: false, statusKind: 'expiring', statusLabel: label };
    }

    const daysLeft = Math.floor(remainingMs / MS_PER_DAY);
    const remHours = hoursLeft % 24;
    return {
      createdLabel,
      expiresLabel,
      remainingMs,
      expired: false,
      statusKind: 'active',
      statusLabel: `Active · ${daysLeft}d ${remHours}h left`,
    };
  }

  /**
   * Extract normalized metadata, expiry info, and compact overview from a ShareRecord.
   */
  function buildShareSummaryData(record, nowMs = Date.now()) {
    if (!record || typeof record !== 'object') return null;

    const result = record.result && typeof record.result === 'object' ? record.result : {};
    const isZip = Array.isArray(result.files);
    const exp = result.explanation && typeof result.explanation === 'object' ? result.explanation : {};
    const dbg = result.debugging && typeof result.debugging === 'object' ? result.debugging : {};
    const sug = result.suggestions && typeof result.suggestions === 'object' ? result.suggestions : {};

    const codeText = typeof record.code === 'string' ? record.code : '';
    const lineCount = codeText ? codeText.split('\n').length : (typeof exp.line_count === 'number' ? exp.line_count : 0);
    const score = isZip ? result.overall_project_score : sug.overall_score;
    const grade = isZip ? result.grade : sug.grade;
    const issues = Array.isArray(dbg.issues) ? dbg.issues : [];
    const errorCount = typeof dbg.error_count === 'number' ? dbg.error_count : 0;
    const warningCount = typeof dbg.warning_count === 'number' ? dbg.warning_count : 0;
    const infoCount = typeof dbg.info_count === 'number' ? dbg.info_count : 0;

    let issueSummary = 'No issues recorded';
    if (isZip) {
      issueSummary = `${result.file_count ?? result.files.length} file(s) analyzed`;
    } else if (dbg.summary) {
      issueSummary = String(dbg.summary);
    } else if (issues.length > 0) {
      issueSummary = `${issues.length} issue(s) (${errorCount} errors, ${warningCount} warnings, ${infoCount} info)`;
    }

    const overviewText = isZip
      ? String(result.summary || 'Project ZIP analysis result.')
      : String(exp.summary || sug.next_step || 'Shared analysis report ready to open.');

    return {
      id: String(record.id || ''),
      action: String(record.action || 'share'),
      language: isZip ? 'Project ZIP' : String(exp.language || 'Unknown'),
      provider: String(result.provider || 'rule-based'),
      lineCount,
      score: typeof score === 'number' ? score : null,
      grade: grade ? String(grade) : '',
      issueSummary,
      overviewText,
      codePreview: codeText.split('\n').slice(0, 4).join('\n').slice(0, 220),
      expiry: computeShareExpiry(record.created_at, nowMs),
    };
  }

  /**
   * Render escaped HTML for the compact shared-link summary overview card.
   */
  function buildShareSummaryHtml(summary) {
    if (!summary || typeof summary !== 'object') return '';

    const statusToken = safeCssToken(summary.expiry?.statusKind || 'unknown', 'unknown');
    const scoreText = typeof summary.score === 'number'
      ? `${summary.score}/100${summary.grade ? ` (${summary.grade})` : ''}`
      : 'Score N/A';
    const previewBlock = summary.codePreview
      ? `<pre class="share-preview-code">${escHtml(summary.codePreview)}</pre>`
      : '';

    return (
      `<div class="share-summary-card">` +
      `<div class="share-summary-top">` +
      `<div class="share-meta-row">` +
      `<span class="share-meta-chip">ID: ${escHtml(summary.id)}</span>` +
      `<span class="share-meta-chip">${escHtml(summary.language)}</span>` +
      `<span class="share-meta-chip">${escHtml(summary.action)}</span>` +
      `<span class="share-meta-chip">${summary.lineCount} lines</span>` +
      `</div>` +
      `<span class="share-expiry-badge share-expiry-${statusToken}">${escHtml(summary.expiry?.statusLabel || 'Expiry unknown')}</span>` +
      `</div>` +
      `<p class="share-overview-text">${escHtml(summary.overviewText)}</p>` +
      `<div class="share-stats-row">` +
      `<span class="share-stat-pill">Quality: <strong>${escHtml(scoreText)}</strong></span>` +
      `<span class="share-stat-pill">${escHtml(summary.issueSummary)}</span>` +
      `<span class="share-stat-pill">Created: ${escHtml(summary.expiry?.createdLabel || 'Unknown')}</span>` +
      `</div>` +
      previewBlock +
      `</div>`
    );
  }

  /**
   * Decide whether a reconnecting collaboration client should apply the server's
   * room code or preserve and upload pending local editor edits.
   */
  function resolveCollabSessionSync({
    sessionCode = '',
    localCode = '',
    hasPendingLocalEdits = false,
    preserveLocalEdits = false,
  } = {}) {
    const serverText = typeof sessionCode === 'string' ? sessionCode : '';
    const editorText = typeof localCode === 'string' ? localCode : '';

    if (hasPendingLocalEdits || preserveLocalEdits) {
      return {
        applyRemote: false,
        pushLocalCode: editorText !== serverText,
      };
    }

    if (serverText) {
      return {
        applyRemote: true,
        pushLocalCode: false,
      };
    }

    return {
      applyRemote: false,
      pushLocalCode: Boolean(editorText),
    };
  }

  /**
   * Build display strings and state token for the frontend analysis status banner.
   */
  function buildAnalysisStatusState({
    state = 'idle',
    mode = 'analyze',
    filename = '',
    elapsedMs = null,
    issueCount = null,
    fileCount = null,
    errorMessage = '',
    translate = null,
  } = {}) {
    const t = (key, fallback) => {
      if (typeof translate !== 'function') return fallback;
      const val = translate(key);
      return val && val !== key ? val : fallback;
    };

    const allowedStates = new Set(['idle', 'running', 'success', 'error']);
    const safeState = allowedStates.has(state) ? state : 'idle';
    const modeLabels = {
      analyze: t('mode_full', 'Full'),
      explain: t('tab_explain', 'Explain'),
      debug: t('mode_debug', 'Debug'),
      suggest: t('tab_improve', 'Improve'),
    };
    const modeLabel = modeLabels[mode] || modeLabels.analyze;
    const fileLabel = String(filename || '').trim();

    if (safeState === 'running') {
      const messageText = fileLabel
        ? t('status_running_zip', 'Analyzing project archive ({name})...').replace('{name}', fileLabel)
        : t('status_running_mode', 'Running {mode} analysis...').replace('{mode}', modeLabel);
      return {
        state: 'running',
        badgeText: t('status_running_badge', 'Analyzing'),
        messageText,
        metaText: t('status_running_meta', 'Please wait'),
      };
    }

    if (safeState === 'success') {
      const parts = [];
      if (fileCount !== null && fileCount !== undefined && Number.isFinite(Number(fileCount))) {
        parts.push(t('status_meta_files', '{count} file(s)').replace('{count}', String(Number(fileCount))));
      } else if (issueCount !== null && issueCount !== undefined && Number.isFinite(Number(issueCount))) {
        parts.push(t('status_meta_issues', '{count} issue(s)').replace('{count}', String(Number(issueCount))));
      }
      if (elapsedMs !== null && elapsedMs !== undefined && Number.isFinite(Number(elapsedMs)) && Number(elapsedMs) >= 0) {
        parts.push(`${Math.round(Number(elapsedMs))}ms`);
      }

      const messageText = fileLabel
        ? t('status_done_zip', 'ZIP analysis complete ({name})').replace('{name}', fileLabel)
        : t('status_done_mode', '{mode} analysis complete').replace('{mode}', modeLabel);
      return {
        state: 'success',
        badgeText: t('status_done_badge', 'Completed'),
        messageText,
        metaText: parts.join(' · '),
      };
    }

    if (safeState === 'error') {
      // Truncate verbose HTTP/network errors so the banner stays compact on mobile.
      const detail = String(errorMessage || '').trim().slice(0, API_ERROR_MAX_LEN);
      const messageText = detail
        ? t('toast_analysis_failed', 'Analysis failed: {message}').replace('{message}', detail)
        : t('status_failed_generic', 'Analysis failed. Check your input or API connection and retry.');
      return {
        state: 'error',
        badgeText: t('status_failed_badge', 'Failed'),
        messageText,
        metaText: t('status_retry_hint', 'Edit code or retry'),
      };
    }

    if (fileLabel) {
      return {
        state: 'idle',
        badgeText: t('status_ready_badge', 'Ready'),
        messageText: t('status_ready_zip', 'ZIP ready ({name}) — select Analyze Code to scan.').replace('{name}', fileLabel),
        metaText: '',
      };
    }

    return {
      state: 'idle',
      badgeText: t('status_idle_badge', 'Idle'),
      messageText: t('status_idle_msg', 'Paste code or upload a file, then run analysis.'),
      metaText: '',
    };
  }

  function _warnSafely(context, err) {
    if (typeof console !== 'undefined' && typeof console.warn === 'function') {
      console.warn(`[QyverixSecurity] ${context}:`, err);
    }
  }

  /**
   * Parse JSON without throwing on malformed payloads.
   */
  function parseJsonSafely(rawText, fallback = null) {
    if (typeof rawText !== 'string' || !rawText.trim()) return fallback;
    try {
      return JSON.parse(rawText);
    } catch (err) {
      _warnSafely('Invalid JSON payload ignored', err?.message || err);
      return fallback;
    }
  }

  /**
   * Read and parse a JSON value from Web Storage safely, falling back on
   * corrupted data or blocked storage contexts.
   */
  function safeStorageGetJson(storageKey, fallbackValue = [], storage = null) {
    const store = storage ?? (typeof localStorage !== 'undefined' ? localStorage : null);
    if (!store || typeof store.getItem !== 'function') return fallbackValue;
    try {
      const raw = store.getItem(storageKey);
      if (raw === null || raw === '') return fallbackValue;
      const parsed = JSON.parse(raw);
      if (Array.isArray(fallbackValue)) {
        return Array.isArray(parsed) ? parsed : fallbackValue;
      }
      if (fallbackValue && typeof fallbackValue === 'object') {
        return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : fallbackValue;
      }
      return parsed ?? fallbackValue;
    } catch (err) {
      _warnSafely(`Failed to read storage key "${storageKey}"`, err?.message || err);
      return fallbackValue;
    }
  }

  /**
   * Serialize and write a JSON value to Web Storage without throwing on quota
   * exhaustion or privacy-mode storage restrictions.
   */
  function safeStorageSetJson(storageKey, value, storage = null) {
    const store = storage ?? (typeof localStorage !== 'undefined' ? localStorage : null);
    if (!store || typeof store.setItem !== 'function') {
      return { ok: false, error: 'Storage unavailable' };
    }
    try {
      store.setItem(storageKey, JSON.stringify(value));
      return { ok: true, error: null };
    } catch (err) {
      const reason = err?.message || 'Storage write failed';
      _warnSafely(`Failed to persist storage key "${storageKey}"`, reason);
      return { ok: false, error: reason };
    }
  }

  /**
   * Strip HTML/stack traces from API error strings so internals never reach UI.
   */
  function sanitizeApiErrorDetail(rawDetail, fallbackMessage = 'Request failed.') {
    let stripped = String(rawDetail ?? '').replace(/[\x00-\x1f\x7f]/g, ' ');
    let previous;
    do {
      previous = stripped;
      stripped = stripped.replace(/<[^>]*>/g, ' ');
    } while (stripped !== previous);

    const text = stripped
      .replace(/[<>]/g, '')
      .replace(/\s+/g, ' ')
      .trim();
    if (!text || INTERNAL_ERROR_RE.test(text)) {
      return fallbackMessage;
    }
    return text.slice(0, API_ERROR_MAX_LEN);
  }

  /**
   * Normalize thrown fetch/provider errors into consistent UI-safe error shapes.
   */
  function classifyApiError(error, options = {}) {
    const fallbackMessage = options.fallbackMessage || 'Request failed. Please try again.';
    const timeoutMessage = options.timeoutMessage || 'Request timed out. Please try again.';
    const networkMessage = options.networkMessage || 'Could not reach the API server.';
    const name = String(error?.name || '');
    const rawMsg = String(error?.message || error || '');

    if (name === 'TimeoutError' || name === 'AbortError' || /\btimed?\s*out\b/i.test(rawMsg)) {
      return { kind: 'timeout', message: timeoutMessage };
    }
    if (
      name === 'TypeError' ||
      (error instanceof TypeError) ||
      /failed to fetch|networkerror|load failed|network request failed/i.test(rawMsg)
    ) {
      return { kind: 'network', message: networkMessage };
    }
    return {
      kind: error?.kind || 'http',
      message: sanitizeApiErrorDetail(rawMsg, fallbackMessage),
    };
  }

  /**
   * Extract a safe, uniform error summary from a failed Fetch Response without
   * throwing if the upstream returns HTML or malformed JSON.
   */
  async function readApiErrorPayload(response, fallbackMessage = 'Request failed.') {
    const status = Number(response?.status || 0);
    const kind = status === HTTP_RATE_LIMIT
      ? 'rate_limit'
      : (status >= HTTP_SERVER_ERROR ? 'provider' : 'http');
    const statusFallback = status > 0 ? `${fallbackMessage} (HTTP ${status})` : fallbackMessage;
    if (!response) {
      return { status, kind, message: fallbackMessage };
    }

    let rawDetail = '';
    try {
      const contentType = typeof response.headers?.get === 'function'
        ? String(response.headers.get('content-type') || '').toLowerCase()
        : '';
      if (contentType.includes('application/json') || typeof response.text !== 'function') {
        const body = await response.json();
        if (typeof body?.detail === 'string') {
          rawDetail = body.detail;
        } else if (Array.isArray(body?.detail)) {
          rawDetail = body.detail.map((item) => item?.msg).filter(Boolean).join('; ');
        } else if (typeof body?.message === 'string') {
          rawDetail = body.message;
        } else if (typeof body?.error === 'string') {
          rawDetail = body.error;
        }
      } else {
        const text = await response.text();
        const parsed = parseJsonSafely(text, null);
        if (parsed && typeof parsed === 'object') {
          rawDetail = typeof parsed.detail === 'string'
            ? parsed.detail
            : (typeof parsed.message === 'string' ? parsed.message : '');
        } else if (!/<\s*!doctype|<\s*html/i.test(text)) {
          rawDetail = text;
        }
      }
    } catch (err) {
      _warnSafely(`Unable to parse error response (HTTP ${status})`, err?.message || err);
    }

    return {
      status,
      kind,
      message: sanitizeApiErrorDetail(rawDetail, statusFallback),
    };
  }

  global.QyverixSecurity = {
    ALLOWED_PRIORITIES,
    ALLOWED_SEVERITIES,
    STORED_ENTRY_LIMITS,
    escHtml,
    sanitizeClientCode,
    safePriorityClass,
    safeSeverityClass,
    safeCssToken,
    safeHistoryId,
    normalizeStoredEntry,
    loadStoredHistory,
    saveStoredHistory,
    trySaveStoredHistory,
    toStableFailure,
    FAILURE_RESPONSES,
    createStoredEntry,
    renderMarkdown,
    buildStoredListItemHtml,
    buildHistoryItemHtml,
    bindStoredListNavigation,
    isEditableShortcutTarget,
    matchesKeyboardShortcut,
    bindKeyboardShortcuts,
    buildIssueCardHtml,
    buildSuggestCardHtml,
    buildPlainTextSummary,
    extractShareToken,
    computeShareExpiry,
    buildShareSummaryData,
    buildShareSummaryHtml,
    resolveCollabSessionSync,
    buildAnalysisStatusState,
    parseJsonSafely,
    safeStorageGetJson,
    safeStorageSetJson,
    sanitizeApiErrorDetail,
    classifyApiError,
    readApiErrorPayload,
  };
})(typeof window !== 'undefined' ? window : globalThis);
