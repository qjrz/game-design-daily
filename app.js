'use strict';

(() => {
  const DATA_TODAY = 'data/today.json';
  const DATA_HISTORY = 'data/history.json';
  const READ_STORAGE_KEY = 'game-design-daily.read.v1';
  const HISTORY_LIMIT = 14;
  // 与 scripts/fetch_articles.py 的 PICKS_PER_SOURCE 保持一致。
  const EXPECTED_PICKS_PER_SOURCE = 2;
  const FILTERS = ['all', 'gamelook', 'gameres', 'unread'];
  const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];

  const ICONS = {
    external:
      '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M9 2.5h4.5V7"></path><path d="M13.5 2.5 7.2 8.8"></path><path d="M11.5 9.2v3.1c0 .7-.5 1.2-1.2 1.2H3.7c-.7 0-1.2-.5-1.2-1.2V5.7c0-.7.5-1.2 1.2-1.2h3.1"></path></svg>',
    bookmark:
      '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M4 2.5h8v11l-4-2.6-4 2.6v-11Z"></path></svg>',
    check:
      '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="m3 8.4 3.1 3.1L13 4.8"></path></svg>',
    retry:
      '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M13 8a5 5 0 1 1-1.5-3.6"></path><path d="M13 2.8v3.6H9.4"></path></svg>'
  };

  const shanghaiFormatter = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23'
  });

  const state = {
    today: null,
    history: [],
    historyError: null,
    filter: 'all',
    query: '',
    readIds: loadReadIds(),
    groups: [],
    records: new Map(),
    totalPicks: 0,
    emptyState: null
  };

  let els = {};

  // -------------------------------------------------------------------------
  // 基础工具
  // -------------------------------------------------------------------------

  function createEl(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function icon(name, className) {
    const template = document.createElement('template');
    template.innerHTML = ICONS[name].trim();
    const svg = template.content.firstElementChild;
    if (className) svg.classList.add(className);
    return svg;
  }

  function pad2(value) {
    return String(value).padStart(2, '0');
  }

  function sourceVariant(key) {
    if (key === 'gamelook') return 'gamelook';
    if (key === 'gameres') return 'gameres';
    return 'other';
  }

  function sourceMark(key) {
    if (key === 'gamelook') return 'GL';
    if (key === 'gameres') return 'GR';
    return '·';
  }

  function safeExternalUrl(value) {
    if (typeof value !== 'string' || !value.trim()) return null;
    try {
      const url = new URL(value.trim(), window.location.href);
      if (url.protocol === 'http:' || url.protocol === 'https:') return url.href;
    } catch (_error) {
      return null;
    }
    return null;
  }

  function loadReadIds() {
    try {
      const raw = window.localStorage.getItem(READ_STORAGE_KEY);
      if (!raw) return new Set();
      const parsed = JSON.parse(raw);
      if (!Array.isArray(parsed)) return new Set();
      return new Set(parsed.filter((item) => typeof item === 'string' && item));
    } catch (_error) {
      return new Set();
    }
  }

  function saveReadIds() {
    try {
      window.localStorage.setItem(READ_STORAGE_KEY, JSON.stringify([...state.readIds]));
    } catch (_error) {
      // 隐私模式或存储已满时，仍保留本次会话内的已读状态。
    }
  }

  // -------------------------------------------------------------------------
  // 日期与数字格式（统一按北京时间展示）
  // -------------------------------------------------------------------------

  function getShanghaiParts(value) {
    const date = value instanceof Date ? value : new Date(value);
    if (Number.isNaN(date.getTime())) return null;
    const parts = {};
    for (const part of shanghaiFormatter.formatToParts(date)) {
      if (part.type !== 'literal') parts[part.type] = part.value;
    }
    return {
      year: Number(parts.year),
      month: Number(parts.month),
      day: Number(parts.day),
      hour: Number(parts.hour),
      minute: Number(parts.minute)
    };
  }

  function parseDateOnly(value) {
    if (typeof value !== 'string') return null;
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
    if (!match) return null;
    const year = Number(match[1]);
    const month = Number(match[2]);
    const day = Number(match[3]);
    const date = new Date(year, month - 1, day);
    if (
      date.getFullYear() !== year ||
      date.getMonth() !== month - 1 ||
      date.getDate() !== day
    ) {
      return null;
    }
    return { year, month, day, weekday: WEEKDAYS[date.getDay()] };
  }

  function shanghaiTodayString() {
    const parts = getShanghaiParts(new Date());
    if (!parts) return '';
    return `${parts.year}-${pad2(parts.month)}-${pad2(parts.day)}`;
  }

  function formatUpdated(value) {
    if (!value) return '时间未知';
    const parts = getShanghaiParts(value);
    if (!parts) return '时间未知';
    return `${parts.year}年${parts.month}月${parts.day}日 ${pad2(parts.hour)}:${pad2(parts.minute)}`;
  }

  function formatPublished(value) {
    if (!value) return '发布时间未知';
    const parts = getShanghaiParts(value);
    if (!parts) return '发布时间未知';
    return `${parts.year}年${parts.month}月${parts.day}日`;
  }

  // -------------------------------------------------------------------------
  // 数据读取与校验
  // -------------------------------------------------------------------------

  async function fetchJson(path) {
    let response;
    try {
      response = await fetch(path, {
        cache: 'no-store',
        headers: { Accept: 'application/json' }
      });
    } catch (_cause) {
      throw new Error('网络请求失败');
    }
    if (!response.ok) {
      const error = new Error(`HTTP ${response.status}`);
      error.status = response.status;
      throw error;
    }
    try {
      return await response.json();
    } catch (_error) {
      throw new Error('响应不是有效的 JSON');
    }
  }

  function isValidToday(payload) {
    return Boolean(
      payload &&
        typeof payload === 'object' &&
        typeof payload.date === 'string' &&
        Array.isArray(payload.sources)
    );
  }

  function normalizeHistory(payload) {
    if (!payload || !Array.isArray(payload.items)) return [];
    return payload.items.filter(
      (item) =>
        item &&
        typeof item === 'object' &&
        typeof item.date === 'string' &&
        Array.isArray(item.sources)
    );
  }

  function pickIsRenderable(pick) {
    return Boolean(
      pick &&
        typeof pick === 'object' &&
        typeof pick.title === 'string' &&
        pick.title.trim()
    );
  }

  // -------------------------------------------------------------------------
  // 元素缓存与事件绑定
  // -------------------------------------------------------------------------

  function cacheElements() {
    els = {
      dateCardMonth: document.getElementById('date-card-month'),
      dateCardDay: document.getElementById('date-card-day'),
      dateCardWeekday: document.getElementById('date-card-weekday'),
      statDate: document.getElementById('stat-date'),
      statUpdated: document.getElementById('stat-updated'),
      statCount: document.getElementById('stat-count'),
      staleNotice: document.getElementById('stale-notice'),
      toolbar: document.getElementById('toolbar'),
      filterButtons: Array.from(document.querySelectorAll('.filter-btn')),
      searchInput: document.getElementById('search-input'),
      searchClear: document.getElementById('search-clear'),
      resultsStatus: document.getElementById('results-status'),
      content: document.getElementById('content'),
      historyMeta: document.getElementById('history-meta'),
      historyContent: document.getElementById('history-content')
    };
  }

  function bindToolbarEvents() {
    for (const button of els.filterButtons) {
      button.addEventListener('click', () => {
        setFilter(button.dataset.filter);
      });
    }

    els.searchInput.addEventListener('input', () => {
      state.query = els.searchInput.value;
      els.searchClear.hidden = state.query.length === 0;
      applyFilters();
    });

    els.searchInput.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && els.searchInput.value) {
        event.preventDefault();
        clearSearch();
        els.searchInput.focus();
      }
    });

    els.searchClear.addEventListener('click', () => {
      clearSearch();
      els.searchInput.focus();
    });
  }

  // -------------------------------------------------------------------------
  // 顶部状态与加载 / 错误视图
  // -------------------------------------------------------------------------

  function setDateCard(parsed) {
    if (!parsed) {
      els.dateCardMonth.textContent = '----';
      els.dateCardDay.textContent = '--';
      els.dateCardWeekday.textContent = '--';
      return;
    }
    els.dateCardMonth.textContent = `${parsed.month}月`;
    els.dateCardDay.textContent = String(parsed.day);
    els.dateCardWeekday.textContent = parsed.weekday;
  }

  function setLoadingView() {
    state.today = null;
    state.groups = [];
    state.records = new Map();
    state.totalPicks = 0;
    state.emptyState = null;

    els.statDate.textContent = '加载中…';
    els.statUpdated.textContent = '加载中…';
    els.statCount.textContent = '–';
    setDateCard(null);
    els.staleNotice.hidden = true;
    els.staleNotice.textContent = '';
    els.toolbar.hidden = true;
    els.resultsStatus.textContent = '';
    els.historyMeta.textContent = '最近 14 天';
    els.historyContent.replaceChildren(
      createEl('p', 'history-empty', '正在读取历史推荐…')
    );

    const holder = createEl('div', 'loading-state');
    holder.setAttribute('role', 'status');
    const spinner = createEl('span', 'spinner');
    spinner.setAttribute('aria-hidden', 'true');
    holder.append(spinner, createEl('p', null, '正在整理今天的策划文章…'));
    els.content.replaceChildren(holder);
  }

  function showFatalError(error) {
    els.statDate.textContent = '—';
    els.statUpdated.textContent = '—';
    els.statCount.textContent = '—';
    setDateCard(null);
    els.staleNotice.hidden = true;
    els.toolbar.hidden = true;
    els.resultsStatus.textContent = '';

    const panel = createEl('div', 'state-panel state-panel--error');
    panel.setAttribute('role', 'alert');
    panel.append(createEl('div', 'state-panel__mark', '!'));
    panel.append(createEl('h3', null, '推荐数据暂时没有加载出来'));

    let message;
    if (window.location.protocol === 'file:') {
      message =
        '当前是通过 file:// 直接打开页面，浏览器会拦截读取本地 JSON。请在项目目录运行 python -m http.server 8000，然后访问 http://localhost:8000/。';
    } else if (error && error.status) {
      message = `读取 data/today.json 失败（HTTP ${error.status}）。请稍后重试；如果刚部署，请确认 Pages 产物中包含 data/today.json。`;
    } else {
      message = `读取 data/today.json 失败：${
        error && error.message ? error.message : '网络异常'
      }。请稍后重试。`;
    }
    panel.append(createEl('p', null, message));
    panel.append(
      createEl(
        'p',
        null,
        '页面不会显示占位文章。任一来源抓取失败时，仓库里上一次成功生成的 today.json 会被保留，并继续显示它的最后更新时间。'
      )
    );

    const retry = createEl('button', 'btn btn--primary');
    retry.type = 'button';
    retry.append(icon('retry', 'btn__icon'), createEl('span', null, '重新加载'));
    retry.addEventListener('click', loadData);
    panel.append(retry);
    els.content.replaceChildren(panel);
  }

  async function loadData() {
    setLoadingView();
    const [todayResult, historyResult] = await Promise.allSettled([
      fetchJson(DATA_TODAY),
      fetchJson(DATA_HISTORY)
    ]);

    if (historyResult.status === 'fulfilled') {
      state.history = normalizeHistory(historyResult.value);
      state.historyError = null;
    } else {
      state.history = [];
      state.historyError = historyResult.reason || new Error('网络异常');
    }

    if (todayResult.status === 'rejected') {
      renderHistory();
      showFatalError(todayResult.reason || new Error('网络异常'));
      return;
    }
    if (!isValidToday(todayResult.value)) {
      state.today = null;
      renderHistory();
      showFatalError(new Error('JSON 数据结构不符合预期'));
      return;
    }

    state.today = todayResult.value;
    buildTodayView(state.today);
    renderHistory();
  }

  // -------------------------------------------------------------------------
  // 今日推荐
  // -------------------------------------------------------------------------

  function buildTodayView(today) {
    const parsedToday = parseDateOnly(today.date);
    setDateCard(parsedToday);
    els.statDate.textContent = parsedToday
      ? `${parsedToday.year}年${parsedToday.month}月${parsedToday.day}日 ${parsedToday.weekday}`
      : today.date || '—';
    els.statUpdated.textContent = formatUpdated(today.generated_at);

    const shanghaiToday = shanghaiTodayString();
    if (parsedToday && shanghaiToday && today.date < shanghaiToday) {
      els.staleNotice.textContent = `数据更新可能延迟：当前展示的是 ${parsedToday.year}年${parsedToday.month}月${parsedToday.day}日 的推荐，最后成功更新于 ${formatUpdated(
        today.generated_at
      )}。`;
      els.staleNotice.hidden = false;
    } else {
      els.staleNotice.hidden = true;
      els.staleNotice.textContent = '';
    }

    state.groups = [];
    state.records = new Map();
    state.totalPicks = 0;
    state.emptyState = null;

    const fragment = document.createDocumentFragment();
    let total = 0;
    today.sources.forEach((source, sourceIndex) => {
      const safeSource =
        source && typeof source === 'object' ? source : { key: `source-${sourceIndex}`, name: '未知来源', picks: [] };
      const key =
        typeof safeSource.key === 'string' && safeSource.key
          ? safeSource.key
          : `source-${sourceIndex}`;
      const name =
        typeof safeSource.name === 'string' && safeSource.name
          ? safeSource.name
          : key;
      const picks = (Array.isArray(safeSource.picks) ? safeSource.picks : [])
        .filter(pickIsRenderable)
        .slice(0, EXPECTED_PICKS_PER_SOURCE);
      total += picks.length;

      const group = buildSourceGroup({ key, name }, picks, sourceIndex);
      state.groups.push(group);
      fragment.append(group.el);
    });
    state.totalPicks = total;

    const emptyState = buildEmptyState();
    state.emptyState = emptyState;
    fragment.append(emptyState.el);

    els.content.replaceChildren(fragment);
    els.statCount.textContent = String(total);
    els.toolbar.hidden = false;

    // 如果搜索框里有残留文字，保证清空按钮状态正确。
    els.searchInput.value = state.query;
    els.searchClear.hidden = state.query.length === 0;
    syncFilterButtons();
    updateFilterCounts();
    applyFilters();
  }

  function buildSourceGroup(source, picks, sourceIndex) {
    const variant = sourceVariant(source.key);
    const section = createEl(
      'section',
      `source-group source-group--${variant}`
    );
    section.dataset.source = source.key;
    const headingId = `source-heading-${sourceIndex}`;
    section.setAttribute('aria-labelledby', headingId);

    const head = createEl('div', 'source-group__head');
    const identity = createEl('div', 'source-group__identity');
    const mark = createEl(
      'span',
      `source-mark source-mark--${variant}`,
      sourceMark(source.key)
    );
    mark.setAttribute('aria-hidden', 'true');
    const titles = createEl('div');
    const eyebrow = createEl(
      'p',
      'source-group__eyebrow',
      `来源 ${pad2(sourceIndex + 1)}`
    );
    const heading = createEl('h2', null, source.name);
    heading.id = headingId;
    titles.append(eyebrow, heading);
    identity.append(mark, titles);

    const count = createEl('p', 'source-group__count');
    const countStrong = createEl('strong', null, String(picks.length));
    count.append('今日 ', countStrong, ' 篇');
    head.append(identity, count);
    section.append(head);

    if (picks.length < EXPECTED_PICKS_PER_SOURCE) {
      const note = createEl('p', 'source-group__note');
      const noteMark = createEl('span', 'source-group__note-mark', '!');
      noteMark.setAttribute('aria-hidden', 'true');
      const noteText =
        picks.length === 0
          ? '今日该来源新文章不足：今天没有符合条件且未推荐的文章。'
          : `今日该来源新文章不足：已展示全部 ${picks.length} 篇符合条件且未推荐的文章。`;
      note.append(noteMark, createEl('span', null, noteText));
      section.append(note);
    }

    const records = [];
    if (picks.length === 0) {
      section.append(
        createEl('div', 'source-empty', '该来源今日暂无符合条件的文章。')
      );
    } else {
      const cards = createEl('div', 'cards');
      picks.forEach((pick, index) => {
        const record = buildCard(pick, source, variant, index, headingId);
        records.push(record);
        cards.append(record.el);
      });
      section.append(cards);
    }

    return {
      key: source.key,
      name: source.name,
      variant,
      el: section,
      records,
      totalPicks: picks.length
    };
  }

  function buildCard(pick, source, variant, index, groupHeadingId) {
    const title = pick.title.trim();
    const id =
      typeof pick.id === 'string' && pick.id
        ? pick.id
        : `${source.key}-${index}`;
    const summary =
      typeof pick.summary === 'string' ? pick.summary.trim() : '';
    const reason = typeof pick.reason === 'string' ? pick.reason.trim() : '';
    const tags = Array.isArray(pick.tags)
      ? pick.tags
          .filter((tag) => typeof tag === 'string' && tag.trim())
          .map((tag) => tag.trim())
      : [];
    const url = safeExternalUrl(pick.url);
    const titleId = `${groupHeadingId}-card-${index}`;

    const card = createEl('article', 'card');
    card.dataset.source = variant;
    card.dataset.articleId = id;
    card.setAttribute('aria-labelledby', titleId);

    const top = createEl('div', 'card__top');
    top.append(
      createEl('span', `source-badge source-badge--${variant}`, source.name),
      createEl('span', 'card__index', pad2(index + 1))
    );

    const titleEl = createEl('h3', 'card__title');
    titleEl.id = titleId;
    if (url) {
      titleEl.classList.add('has-link');
      const link = createEl('a', 'card__link');
      link.href = url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.append(
        createEl('span', 'card__link-text', title),
        icon('external', 'external-icon'),
        createEl('span', 'sr-only', '（在新窗口打开）')
      );
      titleEl.append(link);
    } else {
      titleEl.textContent = title;
    }

    const meta = createEl('div', 'card__meta');
    if (pick.published_at) {
      const timeEl = createEl('time', null, formatPublished(pick.published_at));
      timeEl.dateTime = String(pick.published_at);
      meta.append(timeEl);
    } else {
      meta.append(createEl('span', null, '发布时间未知'));
    }
    const readFlag = createEl('span', 'read-flag', '已读');
    readFlag.hidden = true;
    meta.append(readFlag);

    const summaryEl = createEl('p', 'card__summary');
    if (summary) {
      summaryEl.textContent = summary;
    } else {
      summaryEl.textContent = '暂无摘要。';
      summaryEl.classList.add('is-placeholder');
    }

    const reasonBox = createEl('div', 'card__reason');
    reasonBox.append(createEl('span', 'card__reason-label', '推荐理由'));
    const reasonText = createEl('p');
    if (reason) {
      reasonText.textContent = reason;
    } else {
      reasonText.textContent = '暂无推荐理由。';
      reasonText.classList.add('is-placeholder');
    }
    reasonBox.append(reasonText);

    const footer = createEl('div', 'card__footer');
    const tagList = createEl('ul', 'tags');
    tagList.setAttribute('aria-label', '关键词');
    for (const tag of tags) {
      tagList.append(createEl('li', 'tag', tag));
    }
    if (tags.length === 0) tagList.hidden = true;

    const readButton = createEl('button', 'read-btn');
    readButton.type = 'button';
    readButton.append(
      icon('bookmark', 'read-btn__icon'),
      createEl('span', 'read-btn__text', '标记已读')
    );
    readButton.addEventListener('click', () => toggleRead(id));

    footer.append(tagList, readButton);
    card.append(top, titleEl, meta, summaryEl, reasonBox, footer);

    const record = {
      id,
      title,
      sourceKey: source.key,
      el: card,
      button: readButton,
      readFlag,
      haystack: `${title}\n${summary}`.toLowerCase()
    };
    state.records.set(id, record);
    applyReadState(record);
    return record;
  }

  function applyReadState(record) {
    const isRead = state.readIds.has(record.id);
    record.el.classList.toggle('is-read', isRead);
    record.readFlag.hidden = !isRead;
    record.button.setAttribute('aria-pressed', String(isRead));
    record.button.setAttribute(
      'aria-label',
      isRead
        ? `将《${record.title}》标为未读`
        : `标记《${record.title}》为已读`
    );
    const text = record.button.querySelector('.read-btn__text');
    if (text) text.textContent = isRead ? '标为未读' : '标记已读';
    const oldIcon = record.button.querySelector('.read-btn__icon');
    if (oldIcon) {
      oldIcon.replaceWith(
        icon(isRead ? 'check' : 'bookmark', 'read-btn__icon')
      );
    }
  }

  function toggleRead(id) {
    const record = state.records.get(id);
    if (!record) return;
    if (state.readIds.has(id)) {
      state.readIds.delete(id);
    } else {
      state.readIds.add(id);
    }
    saveReadIds();
    applyReadState(record);
    updateFilterCounts();

    const activeWasInside =
      document.activeElement && record.el.contains(document.activeElement);
    applyFilters();

    // 在“未读”筛选下标记已读，卡片会消失；把焦点交给下一篇或筛选按钮。
    if (activeWasInside && record.el.hidden) {
      const nextLink = els.content.querySelector(
        '.card:not([hidden]) .card__link'
      );
      if (nextLink) {
        nextLink.focus();
        return;
      }
      if (
        state.emptyState &&
        !state.emptyState.el.hidden &&
        !state.emptyState.action.hidden
      ) {
        state.emptyState.action.focus();
        return;
      }
      const fallbackButton = els.filterButtons.find(
        (button) => button.dataset.filter === 'unread'
      );
      if (fallbackButton) fallbackButton.focus();
    }
  }

  // -------------------------------------------------------------------------
  // 空状态、筛选与搜索
  // -------------------------------------------------------------------------

  function buildEmptyState() {
    const panel = createEl('div', 'state-panel state-panel--empty');
    panel.hidden = true;
    const mark = createEl('div', 'state-panel__mark', '空');
    mark.setAttribute('aria-hidden', 'true');
    const titleEl = createEl('h3', null, '暂无文章');
    const descEl = createEl('p');
    const action = createEl('button', 'btn btn--ghost');
    action.type = 'button';
    action.hidden = true;
    action.addEventListener('click', handleEmptyAction);
    panel.append(mark, titleEl, descEl, action);
    return {
      el: panel,
      titleEl,
      descEl,
      action,
      actionMode: 'none'
    };
  }

  function configureEmptyState(tokens) {
    const empty = state.emptyState;
    if (!empty) return;

    if (state.totalPicks === 0) {
      empty.titleEl.textContent =
        state.filter === 'unread' ? '今天还没有可读的推荐' : '今天暂无推荐';
      empty.descEl.textContent =
        '今天没有符合筛选规则且未推荐的文章。明天再来看看，或者留意页面顶部的数据更新提示。';
      empty.action.hidden = true;
      empty.actionMode = 'none';
      return;
    }

    if (tokens.length > 0) {
      empty.titleEl.textContent = '没有找到匹配的文章';
      empty.descEl.textContent = `标题和摘要中没有同时包含“${state.query.trim()}”中全部关键词的文章。试试更短的关键词，或者清空搜索与筛选。`;
      empty.action.hidden = false;
      empty.action.textContent = '清空搜索与筛选';
      empty.actionMode = 'reset';
      return;
    }

    if (state.filter === 'unread') {
      empty.titleEl.textContent = '没有未读文章了';
      empty.descEl.textContent =
        '今天的推荐已经全部读完。切回“全部”可以再看一遍，或者明天再来。';
      empty.action.hidden = false;
      empty.action.textContent = '查看全部';
      empty.actionMode = 'all';
      return;
    }

    empty.titleEl.textContent = '暂无符合条件的文章';
    empty.descEl.textContent = '换一个筛选条件试试。';
    empty.action.hidden = false;
    empty.action.textContent = '查看全部';
    empty.actionMode = 'all';
  }

  function handleEmptyAction() {
    const mode = state.emptyState ? state.emptyState.actionMode : 'none';
    if (mode === 'all') {
      setFilter('all');
    } else if (mode === 'reset') {
      resetFiltersAndSearch();
    }
    const allButton = els.filterButtons.find(
      (button) => button.dataset.filter === 'all'
    );
    const firstLink = els.content.querySelector(
      '.card:not([hidden]) .card__link'
    );
    if (allButton) allButton.focus();
    else if (firstLink) firstLink.focus();
  }

  function syncFilterButtons() {
    for (const button of els.filterButtons) {
      button.setAttribute(
        'aria-pressed',
        String(button.dataset.filter === state.filter)
      );
    }
  }

  function setFilter(nextFilter) {
    if (!FILTERS.includes(nextFilter)) return;
    state.filter = nextFilter;
    syncFilterButtons();
    applyFilters();
  }

  function clearSearch() {
    state.query = '';
    if (els.searchInput) els.searchInput.value = '';
    if (els.searchClear) els.searchClear.hidden = true;
    applyFilters();
  }

  function resetFiltersAndSearch() {
    state.filter = 'all';
    state.query = '';
    if (els.searchInput) els.searchInput.value = '';
    if (els.searchClear) els.searchClear.hidden = true;
    syncFilterButtons();
    applyFilters();
  }

  function updateFilterCounts() {
    const counts = { all: 0, gamelook: 0, gameres: 0, unread: 0 };
    for (const group of state.groups) {
      for (const record of group.records) {
        counts.all += 1;
        if (group.key === 'gamelook' || group.key === 'gameres') {
          counts[group.key] += 1;
        }
        if (!state.readIds.has(record.id)) counts.unread += 1;
      }
    }
    state.totalPicks = counts.all;
    for (const button of els.filterButtons) {
      const slot = button.querySelector('[data-count]');
      if (slot) slot.textContent = String(counts[button.dataset.filter] ?? 0);
    }
  }

  function applyFilters() {
    const trimmedQuery = state.query.trim();
    const tokens = trimmedQuery
      ? trimmedQuery.toLowerCase().split(/\s+/).filter(Boolean)
      : [];

    let visibleCount = 0;
    let anyGroupVisible = false;

    for (const group of state.groups) {
      const allowed =
        state.filter === 'all' ||
        state.filter === 'unread' ||
        state.filter === group.key;
      let groupVisibleCount = 0;
      for (const record of group.records) {
        const matchesQuery = tokens.every((token) =>
          record.haystack.includes(token)
        );
        const matchesRead =
          state.filter !== 'unread' || !state.readIds.has(record.id);
        const show = allowed && matchesQuery && matchesRead;
        record.el.hidden = !show;
        if (show) groupVisibleCount += 1;
      }

      const dataEmpty = group.totalPicks === 0;
      const showEmptyGroup =
        allowed &&
        dataEmpty &&
        tokens.length === 0 &&
        state.filter !== 'unread';
      const showGroup =
        allowed && (groupVisibleCount > 0 || showEmptyGroup);
      group.el.hidden = !showGroup;
      if (showGroup) {
        anyGroupVisible = true;
        visibleCount += groupVisibleCount;
      }
    }

    if (state.emptyState) {
      state.emptyState.el.hidden = anyGroupVisible;
      if (!anyGroupVisible) configureEmptyState(tokens);
    }

    if (state.totalPicks === 0) {
      els.resultsStatus.textContent = tokens.length
        ? '没有匹配的文章'
        : '今日暂无推荐';
    } else if (tokens.length > 0 || state.filter !== 'all') {
      let text = `显示 ${visibleCount} / ${state.totalPicks} 篇`;
      if (tokens.length > 0) text += ` · 搜索“${trimmedQuery}”`;
      els.resultsStatus.textContent = text;
    } else {
      els.resultsStatus.textContent = `共 ${state.totalPicks} 篇 · 每个来源最多 ${EXPECTED_PICKS_PER_SOURCE} 篇，独立筛选`;
    }
  }

  // -------------------------------------------------------------------------
  // 历史推荐
  // -------------------------------------------------------------------------

  function describeHistoryError(error) {
    if (window.location.protocol === 'file:') {
      return '历史推荐读取失败：file:// 页面无法读取本地 JSON，请用本地静态服务器打开。';
    }
    const detail =
      error && error.status
        ? `HTTP ${error.status}`
        : error && error.message
          ? error.message
          : '网络异常';
    return `历史推荐读取失败（${detail}）。今日推荐不受影响，可以单独重新加载历史。`;
  }

  async function reloadHistory() {
    els.historyContent.replaceChildren(
      createEl('p', 'history-empty', '正在重新加载历史推荐…')
    );
    try {
      const payload = await fetchJson(DATA_HISTORY);
      state.history = normalizeHistory(payload);
      state.historyError = null;
    } catch (error) {
      state.historyError = error || new Error('网络异常');
    }
    renderHistory();
  }

  function renderHistory() {
    els.historyContent.replaceChildren();

    if (state.historyError) {
      const box = createEl('div', 'history-error');
      box.append(createEl('p', null, describeHistoryError(state.historyError)));
      const retry = createEl('button', 'btn btn--ghost btn--small', '重新加载历史');
      retry.type = 'button';
      retry.addEventListener('click', reloadHistory);
      box.append(retry);
      els.historyContent.append(box);
      els.historyMeta.textContent = '最近 14 天';
      return;
    }

    const todayDate =
      state.today && typeof state.today.date === 'string'
        ? state.today.date
        : null;
    const past = state.history
      .filter(
        (entry) => entry.date !== todayDate && parseDateOnly(entry.date) !== null
      )
      .slice()
      .sort((left, right) => right.date.localeCompare(left.date))
      .slice(0, HISTORY_LIMIT);

    els.historyMeta.textContent = `最近 14 天 · ${
      past.length > 0 ? `${past.length} 天有记录` : '暂无记录'
    }`;

    if (past.length === 0) {
      els.historyContent.append(
        createEl(
          'p',
          'history-empty',
          '还没有历史推荐。从明天开始，这里会积累最近 14 天的阅读记录；折叠区默认收起，需要时再点开。'
        )
      );
      return;
    }

    for (const entry of past) {
      els.historyContent.append(buildHistoryDay(entry));
    }
  }

  function buildHistoryDay(entry) {
    const parsed = parseDateOnly(entry.date);
    const day = createEl('section', 'history-day');

    const dateEl = createEl('time', 'history-day__date');
    dateEl.dateTime = entry.date;
    dateEl.append(
      createEl(
        'span',
        'history-day__date-main',
        parsed ? `${parsed.month}月${parsed.day}日` : entry.date
      )
    );
    if (parsed) {
      dateEl.append(
        createEl(
          'span',
          'history-day__weekday',
          `${parsed.year} · ${parsed.weekday}`
        )
      );
    }

    const picksList = createEl('div', 'history-day__picks');
    let renderedPicks = 0;
    for (const source of entry.sources) {
      if (!source || typeof source !== 'object' || !Array.isArray(source.picks)) {
        continue;
      }
      const variant = sourceVariant(source.key);
      const sourceName =
        typeof source.name === 'string' && source.name
          ? source.name
          : typeof source.key === 'string' && source.key
            ? source.key
            : '来源';
      for (const pick of source.picks) {
        if (!pickIsRenderable(pick)) continue;
        const url = safeExternalUrl(pick.url);
        const row = createEl(
          url ? 'a' : 'div',
          `history-pick history-pick--${variant}`
        );
        if (url) {
          row.href = url;
          row.target = '_blank';
          row.rel = 'noopener noreferrer';
        }
        if (pick.id && state.readIds.has(pick.id)) row.classList.add('is-read');
        row.append(
          createEl('span', 'history-pick__source', sourceName),
          createEl('span', 'history-pick__title', pick.title.trim())
        );
        if (url) row.append(createEl('span', 'sr-only', '（在新窗口打开）'));
        picksList.append(row);
        renderedPicks += 1;
      }
    }
    if (renderedPicks === 0) {
      picksList.append(createEl('p', 'history-empty', '当日无符合条件的文章。'));
    }

    day.append(dateEl, picksList);
    return day;
  }

  // -------------------------------------------------------------------------
  // 启动
  // -------------------------------------------------------------------------

  function init() {
    cacheElements();
    bindToolbarEvents();
    loadData();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    init();
  }
})();
