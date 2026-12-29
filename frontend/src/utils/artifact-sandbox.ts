import type { ArtifactKind } from '@/types/hirejudge'

export interface ArtifactMetaInfo {
  kind: ArtifactKind
  kindLabel: string
  title: string
  slideCount: number
  hasPresenterNotes: boolean
}

export interface SelectedArtifactRegion {
  selector: string
  label: string
  snippet: string
  textPreview: string
}

export interface SandboxSlideState {
  current: number
  total: number
  note: string
  nextTitle: string
}

export const ARTIFACT_KIND_LABEL_MAP: Record<ArtifactKind, string> = {
  slides: '演示幻灯片',
  dashboard: '动态测算看板',
  sop: '交互式流程指引',
  assessment: '智能测评表单',
  general: '交互办公页面',
}

const META_KIND_RE =
  /<meta\s+[^>]*name\s*=\s*["']omni-artifact-kind["'][^>]*content\s*=\s*["']([a-zA-Z0-9_-]+)["']/i
const META_KIND_REV_RE =
  /<meta\s+[^>]*content\s*=\s*["']([a-zA-Z0-9_-]+)["'][^>]*name\s*=\s*["']omni-artifact-kind["']/i
const TITLE_RE = /<title[^>]*>([\s\S]*?)<\/title>/i
const H1_RE = /<h1[^>]*>([\s\S]*?)<\/h1>/i
const EXT_SCRIPT_RE =
  /<script\b[^>]*\bsrc\s*=\s*["']\s*(?:https?:)?\/\/[^"']+["'][^>]*>\s*<\/script>/gi
const EXT_LINK_RE = /<link\b[^>]*\bhref\s*=\s*["']\s*(?:https?:)?\/\/[^"']+["'][^>]*>/gi
const EXT_IMPORT_RE = /@import\s+(?:url\(\s*)?["']?\s*(?:https?:)?\/\/[^"')\s;]+["']?\s*\)?\s*;?/gi

/** 识别当前 HTML 作品的核心办公形态与中文业务标题。 */
export function detectArtifactMeta(rawHtml: string): ArtifactMetaInfo {
  const src = rawHtml || ''
  let kind: ArtifactKind = 'general'

  const metaHit = META_KIND_RE.exec(src) || META_KIND_REV_RE.exec(src)
  if (metaHit) {
    const val = metaHit[1].trim().toLowerCase()
    if (['slides', 'slide', 'deck', 'ppt'].includes(val)) kind = 'slides'
    else if (['dashboard', 'calculator', 'calc', 'kpi'].includes(val)) kind = 'dashboard'
    else if (['sop', 'workflow', 'checklist', 'decision', 'gantt'].includes(val)) kind = 'sop'
    else if (['assessment', 'form', 'radar', 'quiz', 'survey'].includes(val)) kind = 'assessment'
  }

  const lower = src.toLowerCase()
  const slideMatches =
    src.match(
      /<(?:section|div|article)\b[^>]*(?:\bdata-slide\s*=|\bclass\s*=\s*["'][^"']*\bomni-slide\b)/gi
    ) ??
    src.match(/<section\b[^>]*\bclass\s*=\s*["'][^"']*\bslide\b/gi) ??
    []
  const slideCount = slideMatches.length
  const hasPresenterNotes = /\bdata-notes\s*=/i.test(src)

  if (kind === 'general') {
    if (slideCount >= 2 || hasPresenterNotes) {
      kind = 'slides'
    } else {
      const hasRange = lower.includes('type="range"') || lower.includes("type='range'")
      const hasCheckbox = lower.includes('type="checkbox"') || lower.includes("type='checkbox'")
      const hasRadio = lower.includes('type="radio"') || lower.includes("type='radio'")
      if (
        (src.includes('雷达') || lower.includes('radar')) &&
        (hasRadio || lower.includes('<form') || src.includes('测评') || src.includes('诊断'))
      ) {
        kind = 'assessment'
      } else if (
        hasRange ||
        ['测算器', '滑块', '报价测算', '实时测算', '交互看板', '毛利率'].some((k) => src.includes(k))
      ) {
        kind = 'dashboard'
      } else if (
        hasCheckbox &&
        ['SOP', 'sop', '流程', '步骤', '清单', '排查', '决策树', '指引'].some((k) => src.includes(k))
      ) {
        kind = 'sop'
      } else if (
        (hasRadio || lower.includes('<form')) &&
        ['评估报告', '诊断报告', '测评', '分支', '得分'].some((k) => src.includes(k))
      ) {
        kind = 'assessment'
      }
    }
  }

  let rawTitle = ''
  const titleMatch = TITLE_RE.exec(src)
  if (titleMatch) rawTitle = titleMatch[1]
  if (!rawTitle.trim()) {
    const h1Match = H1_RE.exec(src)
    if (h1Match) rawTitle = h1Match[1].replace(/<[^>]+>/g, '')
  }
  const cleanTitle = rawTitle.replace(/\s+/g, ' ').trim()
  const title =
    !cleanTitle || ['document', 'untitled', 'index', 'html', 'page', 'app'].includes(cleanTitle.toLowerCase())
      ? ARTIFACT_KIND_LABEL_MAP[kind]
      : cleanTitle.slice(0, 48)

  return {
    kind,
    kindLabel: ARTIFACT_KIND_LABEL_MAP[kind],
    title,
    slideCount,
    hasPresenterNotes,
  }
}

/** 推算流式生成过程中的友好中文构建阶段，避免向业务用户展示冰冷源码。 */
export function describeStreamingPhase(partialHtml: string): string {
  const len = partialHtml.length
  if (len < 120) return '正在构思页面结构与视觉布局…'
  if (/<script\b/i.test(partialHtml)) return '正在编写交互逻辑与实时计算脚本…'
  if (/<svg\b/i.test(partialHtml)) return '正在绘制高精度矢量图表组件…'
  if (/<section\b|<main\b|<form\b|<table\b/i.test(partialHtml)) return '正在装配业务内容与数据区块…'
  if (/<style\b/i.test(partialHtml)) return '正在应用企业纸面排版样式与打印适配…'
  return '正在构建交互式办公作品…'
}

/** 生成干净的中文离线下载文件名（剔除系统非法路径字符）。 */
export function buildSafeArtifactFilename(title: string, version?: number): string {
  const safeBase = (title || '交互办公作品')
    .replace(/[\\/:*?"<>|\r\n]+/g, '_')
    .replace(/\s+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 44)
  const verSuffix = version && version > 1 ? `_v${version}` : ''
  return `${safeBase || '交互办公作品'}${verSuffix}.html`
}

const PRINT_GUARD_CSS = `<style id="omni-base-guard">
@media print {
  * { -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }
  [data-omni-no-print], .no-print, .omni-controls, .slide-nav, .slide-controls, .presenter-notes-panel { display: none !important; }
  section, .card, .panel, .chart-card, .kpi-card, .report-card, figure, svg, table { break-inside: avoid; page-break-inside: avoid; }
  .omni-slide, [data-slide] {
    display: flex !important;
    position: relative !important;
    opacity: 1 !important;
    visibility: visible !important;
    transform: none !important;
    width: 100% !important;
    min-height: 170mm !important;
    break-after: page;
    page-break-after: always;
    box-shadow: none !important;
  }
  .omni-slide:last-of-type, [data-slide]:last-of-type { break-after: auto; page-break-after: auto; }
}
</style>`

/** 净化为 100% 离线自包含、无外链且带打印分页保护的标准单文件 HTML。 */
export function buildOfflineDownloadHtml(rawHtml: string, lang = 'html'): string {
  const trimmed = (rawHtml || '').trim()
  if (lang === 'svg') {
    return (
      '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>交互矢量图</title>' +
      '<style>body{margin:0;padding:24px;display:grid;place-items:center;background:#fff;font-family:system-ui,-apple-system,sans-serif;}</style>' +
      `</head><body>${trimmed}</body></html>`
    )
  }

  let html = trimmed
    .replace(EXT_SCRIPT_RE, '')
    .replace(EXT_LINK_RE, '')
    .replace(EXT_IMPORT_RE, '')

  // 确保不残留桥接或临时编辑标记
  html = html
    .replace(/<meta[^>]*data-omni-csp="1"[^>]*>\s*/gi, '')
    .replace(/<style[^>]*data-omni-bridge="1"[^>]*>[\s\S]*?<\/style>\s*/gi, '')
    .replace(/<script[^>]*data-omni-bridge="1"[^>]*>[\s\S]*?<\/script>\s*/gi, '')
    .replace(/\s+contenteditable="true"/gi, '')
    .replace(/\s+data-omni-editing="1"/gi, '')
    .replace(/\s+data-omni-hover="1"/gi, '')
    .replace(/\s+data-omni-selected="1"/gi, '')

  if (!/<html\b/i.test(html)) {
    html = `<!DOCTYPE html>\n<html lang="zh-CN">\n<head>\n  <meta charset="utf-8">\n  <meta name="viewport" content="width=device-width, initial-scale=1.0">\n  <title>交互办公作品</title>\n  ${PRINT_GUARD_CSS}\n</head>\n<body>\n${html}\n</body>\n</html>`
  } else {
    if (!/<!doctype\s+html/i.test(html)) {
      html = `<!DOCTYPE html>\n${html}`
    }
    if (!/<meta\s+[^>]*charset/i.test(html) && /<head\b[^>]*>/i.test(html)) {
      html = html.replace(/(<head\b[^>]*>)/i, '$1\n  <meta charset="utf-8">')
    }
    if (!html.includes('id="omni-base-guard"')) {
      if (/<\/head\s*>/i.test(html)) {
        html = html.replace(/(<\/head\s*>)/i, `${PRINT_GUARD_CSS}\n$1`)
      } else if (/<body\b/i.test(html)) {
        html = html.replace(/(<body\b)/i, `${PRINT_GUARD_CSS}\n$1`)
      }
    }
  }
  return html
}

const STRICT_SANDBOX_CSP =
  `<meta data-omni-csp="1" http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline' blob:; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; connect-src 'none'; form-action 'none';">`

const BRIDGE_STYLE = `<style data-omni-bridge="1">
[data-omni-hover="1"] {
  outline: 2px dashed #2563eb !important;
  outline-offset: 2px !important;
  cursor: pointer !important;
  border-radius: 6px;
}
[data-omni-selected="1"] {
  outline: 2.5px solid #2563eb !important;
  outline-offset: 2px !important;
  box-shadow: 0 0 0 4px rgba(37, 99, 235, 0.14) !important;
  border-radius: 6px;
}
[data-omni-editing="1"] {
  outline: 2px solid #2563eb !important;
  outline-offset: 2px !important;
  background: rgba(239, 246, 255, 0.72) !important;
  border-radius: 4px;
  cursor: text !important;
}
.omni-bridge-managed-slide[data-omni-slide-hidden="1"] {
  display: none !important;
}
</style>`

function buildBridgeScript(channelId: string, kind: ArtifactKind, initialSlideIndex = 0): string {
  const safeChannel = JSON.stringify(channelId)
  const safeKind = JSON.stringify(kind)
  const safeInitSlide = Math.max(0, Math.floor(initialSlideIndex || 0))
  return `<script data-omni-bridge="1">
(function () {
  var CHANNEL = ${safeChannel};
  var KIND = ${safeKind};
  var INITIAL_SLIDE = ${safeInitSlide};
  var mode = 'view'; // 'view' | 'text' | 'pick'
  var hoveredEl = null;
  var selectedEl = null;
  var editingEl = null;
  var editingOriginal = '';
  var slideList = [];
  var activeSlideIdx = 0;
  var bridgeManagesSlides = false;
  var reportedError = false;

  function post(type, payload) {
    try {
      window.parent.postMessage({ source: 'omni-artifact', channelId: CHANNEL, type: type, payload: payload || {} }, '*');
    } catch (_) {}
  }

  window.addEventListener('error', function (ev) {
    if (reportedError) return;
    reportedError = true;
    post('RUNTIME_ERROR', {
      message: String(ev && ev.message ? ev.message : '页面脚本运行异常'),
      line: ev && ev.lineno ? ev.lineno : 0,
      col: ev && ev.colno ? ev.colno : 0
    });
  });

  window.addEventListener('unhandledrejection', function (ev) {
    if (reportedError) return;
    reportedError = true;
    var reason = ev && ev.reason ? (ev.reason.message || String(ev.reason)) : '异步交互执行异常';
    post('RUNTIME_ERROR', { message: String(reason), line: 0, col: 0 });
  });

  function isTextEditableLeaf(el) {
    if (!el || el.nodeType !== 1) return false;
    var tag = el.tagName;
    if (['SCRIPT', 'STYLE', 'SVG', 'PATH', 'RECT', 'CIRCLE', 'LINE', 'POLYGON', 'INPUT', 'SELECT', 'TEXTAREA', 'HTML', 'BODY'].indexOf(tag) !== -1) {
      return false;
    }
    if (el.closest('svg')) return false;
    var text = (el.textContent || '').trim();
    if (!text) return false;
    var blockKids = 0;
    for (var i = 0; i < el.children.length; i++) {
      var cTag = el.children[i].tagName;
      if (['DIV', 'SECTION', 'ARTICLE', 'TABLE', 'UL', 'OL', 'FORM', 'HEADER', 'FOOTER', 'MAIN', 'NAV', 'SVG'].indexOf(cTag) !== -1) {
        blockKids++;
      }
    }
    return blockKids === 0;
  }

  function resolvePickTarget(rawEl) {
    if (!rawEl || rawEl.nodeType !== 1) return null;
    var cur = rawEl;
    if (cur.closest && cur.closest('svg')) {
      cur = cur.closest('svg');
    }
    var preferred = cur.closest && cur.closest('section, article, form, table, figure, header, footer, .card, .panel, .kpi-card, .chart-card, .omni-slide, [data-slide]');
    if (preferred && preferred !== document.body && preferred !== document.documentElement) {
      return preferred;
    }
    if (cur === document.body || cur === document.documentElement) return null;
    return cur;
  }

  function buildSelector(el) {
    if (!el || el.nodeType !== 1) return '';
    if (el.id) return '#' + el.id;
    var parts = [];
    var node = el;
    var depth = 0;
    while (node && node.nodeType === 1 && node !== document.body && depth < 4) {
      var seg = node.tagName.toLowerCase();
      if (node.id) {
        parts.unshift('#' + node.id);
        break;
      }
      var cls = typeof node.className === 'string' ? node.className.trim().split(/\\s+/).filter(function (c) { return c && c.indexOf('omni-bridge') !== 0; }) : [];
      if (cls.length) seg += '.' + cls.slice(0, 2).join('.');
      var idx = 1;
      var sib = node.previousElementSibling;
      while (sib) {
        if (sib.tagName === node.tagName) idx++;
        sib = sib.previousElementSibling;
      }
      seg += ':nth-of-type(' + idx + ')';
      parts.unshift(seg);
      node = node.parentElement;
      depth++;
    }
    return parts.join(' > ');
  }

  function describeElement(el) {
    if (!el) return '选中区块';
    var heading = el.querySelector && el.querySelector('h1, h2, h3, h4, caption, legend, label');
    if (heading && heading.textContent && heading.textContent.trim()) {
      return heading.textContent.trim().slice(0, 26);
    }
    if (el.tagName === 'SVG') return '图表组件';
    if (el.tagName === 'TABLE') return '数据表格';
    if (el.tagName === 'FORM') return '交互表单';
    var txt = (el.textContent || '').replace(/\\s+/g, ' ').trim();
    if (txt) return txt.slice(0, 24);
    return el.tagName.toLowerCase() + ' 区块';
  }

  function serializeCleanHtml() {
    var clone = document.documentElement.cloneNode(true);
    var toRemove = clone.querySelectorAll('[data-omni-bridge="1"], [data-omni-csp="1"]');
    for (var i = 0; i < toRemove.length; i++) {
      if (toRemove[i].parentNode) toRemove[i].parentNode.removeChild(toRemove[i]);
    }
    var dirty = clone.querySelectorAll('[contenteditable], [data-omni-editing], [data-omni-hover], [data-omni-selected], [data-omni-slide-hidden]');
    for (var j = 0; j < dirty.length; j++) {
      dirty[j].removeAttribute('contenteditable');
      dirty[j].removeAttribute('data-omni-editing');
      dirty[j].removeAttribute('data-omni-hover');
      dirty[j].removeAttribute('data-omni-selected');
      dirty[j].removeAttribute('data-omni-slide-hidden');
      if (dirty[j].classList) dirty[j].classList.remove('omni-bridge-managed-slide');
    }
    return '<!DOCTYPE html>\\n' + clone.outerHTML;
  }

  function clearHighlights() {
    if (hoveredEl) { hoveredEl.removeAttribute('data-omni-hover'); hoveredEl = null; }
    if (selectedEl) { selectedEl.removeAttribute('data-omni-selected'); selectedEl = null; }
  }

  function finishEditing(commit) {
    if (!editingEl) return;
    var el = editingEl;
    editingEl = null;
    el.removeAttribute('contenteditable');
    el.removeAttribute('data-omni-editing');
    var nextText = (el.textContent || '').trim();
    if (commit && nextText !== editingOriginal) {
      post('INLINE_COMMIT', {
        html: serializeCleanHtml(),
        beforeText: editingOriginal.slice(0, 32),
        afterText: nextText.slice(0, 32)
      });
    }
  }

  function scanSlides() {
    var nodes = Array.prototype.slice.call(document.querySelectorAll('.omni-slide, [data-slide]'));
    if (nodes.length < 2) {
      nodes = Array.prototype.slice.call(document.querySelectorAll('section.slide'));
    }
    slideList = nodes;
    if (slideList.length >= 2) {
      var visibleCount = 0;
      var firstVisIdx = 0;
      for (var i = 0; i < slideList.length; i++) {
        var cs = window.getComputedStyle(slideList[i]);
        if (cs.display !== 'none' && cs.visibility !== 'hidden' && cs.opacity !== '0') {
          if (visibleCount === 0) firstVisIdx = i;
          visibleCount++;
        }
      }
      if (visibleCount === 1) {
        activeSlideIdx = firstVisIdx;
        bridgeManagesSlides = false;
      } else if (visibleCount > 1 && KIND === 'slides') {
        // 作者脚本未主动折叠其他幻灯片时，由桥接层兜底单页舞台切换
        bridgeManagesSlides = true;
        applyBridgeSlideIndex(0);
      }
    }
  }

  function applyBridgeSlideIndex(idx) {
    if (!slideList.length) return;
    activeSlideIdx = Math.max(0, Math.min(slideList.length - 1, idx));
    if (bridgeManagesSlides) {
      for (var i = 0; i < slideList.length; i++) {
        slideList[i].classList.add('omni-bridge-managed-slide');
        if (i === activeSlideIdx) {
          slideList[i].removeAttribute('data-omni-slide-hidden');
        } else {
          slideList[i].setAttribute('data-omni-slide-hidden', '1');
        }
      }
    } else {
      // 尝试同步驱动作者自带的幻灯片切换（同时兼容 class="active" 或键盘事件）
      var curVis = -1;
      for (var k = 0; k < slideList.length; k++) {
        var st = window.getComputedStyle(slideList[k]);
        if (st.display !== 'none' && st.visibility !== 'hidden' && st.opacity !== '0') {
          curVis = k;
          break;
        }
      }
      if (curVis !== activeSlideIdx) {
        var stepKey = activeSlideIdx > curVis ? 'ArrowRight' : 'ArrowLeft';
        var steps = Math.abs(activeSlideIdx - (curVis >= 0 ? curVis : 0));
        for (var s = 0; s < Math.min(steps, 12); s++) {
          document.dispatchEvent(new KeyboardEvent('keydown', { key: stepKey, bubbles: true }));
        }
      }
      // 再次检查，若原生脚本未响应则接管切换
      var afterVis = -1;
      for (var m = 0; m < slideList.length; m++) {
        var st2 = window.getComputedStyle(slideList[m]);
        if (st2.display !== 'none' && st2.visibility !== 'hidden' && st2.opacity !== '0') {
          afterVis = m;
          break;
        }
      }
      if (afterVis !== activeSlideIdx) {
        bridgeManagesSlides = true;
        for (var p = 0; p < slideList.length; p++) {
          slideList[p].classList.add('omni-bridge-managed-slide');
          if (p === activeSlideIdx) slideList[p].removeAttribute('data-omni-slide-hidden');
          else slideList[p].setAttribute('data-omni-slide-hidden', '1');
        }
      }
    }
    reportMetrics();
  }

  function readActiveSlideState() {
    if (slideList.length < 2) return null;
    if (!bridgeManagesSlides) {
      for (var i = 0; i < slideList.length; i++) {
        var cs = window.getComputedStyle(slideList[i]);
        if (cs.display !== 'none' && cs.visibility !== 'hidden' && cs.opacity !== '0') {
          activeSlideIdx = i;
          break;
        }
      }
    }
    var cur = slideList[activeSlideIdx] || slideList[0];
    var nxt = slideList[activeSlideIdx + 1] || null;
    var note = (cur && (cur.getAttribute('data-notes') || cur.getAttribute('data-speaker-notes'))) || '';
    var nextHeading = nxt && nxt.querySelector ? nxt.querySelector('h1, h2, h3') : null;
    return {
      current: activeSlideIdx + 1,
      total: slideList.length,
      note: note.trim(),
      nextTitle: nextHeading && nextHeading.textContent ? nextHeading.textContent.trim().slice(0, 36) : ''
    };
  }

  function reportMetrics() {
    var h = Math.max(
      document.body ? document.body.scrollHeight : 0,
      document.documentElement ? document.documentElement.scrollHeight : 0
    );
    var hasContent = Boolean(
      (document.body && document.body.innerText && document.body.innerText.trim().length > 0) ||
      document.querySelector('svg, canvas, img, input, table')
    );
    post('METRICS', {
      height: h,
      hasContent: hasContent,
      slides: readActiveSlideState()
    });
  }

  document.addEventListener('mouseover', function (ev) {
    if (mode === 'view' || editingEl) return;
    var candidate = mode === 'text' ? (isTextEditableLeaf(ev.target) ? ev.target : null) : resolvePickTarget(ev.target);
    if (hoveredEl && hoveredEl !== candidate) {
      hoveredEl.removeAttribute('data-omni-hover');
    }
    hoveredEl = candidate;
    if (hoveredEl) hoveredEl.setAttribute('data-omni-hover', '1');
  }, true);

  document.addEventListener('mouseout', function () {
    if (hoveredEl) {
      hoveredEl.removeAttribute('data-omni-hover');
      hoveredEl = null;
    }
  }, true);

  document.addEventListener('click', function (ev) {
    if (mode === 'text') {
      if (editingEl && editingEl.contains(ev.target)) return;
      if (editingEl) finishEditing(true);
      if (isTextEditableLeaf(ev.target)) {
        ev.preventDefault();
        ev.stopPropagation();
        editingEl = ev.target;
        editingOriginal = (editingEl.textContent || '').trim();
        editingEl.removeAttribute('data-omni-hover');
        editingEl.setAttribute('contenteditable', 'true');
        editingEl.setAttribute('data-omni-editing', '1');
        editingEl.focus();
      }
      return;
    }
    if (mode === 'pick') {
      var target = resolvePickTarget(ev.target);
      if (!target) return;
      ev.preventDefault();
      ev.stopPropagation();
      clearHighlights();
      selectedEl = target;
      selectedEl.setAttribute('data-omni-selected', '1');
      var clone = target.cloneNode(true);
      clone.removeAttribute('data-omni-selected');
      clone.removeAttribute('data-omni-hover');
      post('REGION_SELECTED', {
        selector: buildSelector(target),
        label: describeElement(target),
        snippet: (clone.outerHTML || '').slice(0, 2600),
        textPreview: (target.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 100)
      });
      return;
    }
    // 普通交互模式下点击内部翻页按钮后同步刷新页码与提词
    setTimeout(reportMetrics, 60);
  }, true);

  document.addEventListener('focusout', function (ev) {
    if (editingEl && ev.target === editingEl) {
      finishEditing(true);
    }
  }, true);

  document.addEventListener('keydown', function (ev) {
    if (editingEl) {
      if (ev.key === 'Escape') {
        ev.preventDefault();
        editingEl.textContent = editingOriginal;
        finishEditing(false);
      } else if (ev.key === 'Enter' && !ev.shiftKey && ['H1', 'H2', 'H3', 'H4', 'SPAN', 'TH', 'TD', 'BUTTON', 'LABEL'].indexOf(editingEl.tagName) !== -1) {
        ev.preventDefault();
        finishEditing(true);
      }
      return;
    }
    if (mode === 'view' && slideList.length >= 2) {
      if (ev.key === 'ArrowRight' || ev.key === 'PageDown') {
        if (bridgeManagesSlides) {
          ev.preventDefault();
          applyBridgeSlideIndex(activeSlideIdx + 1);
        } else {
          setTimeout(reportMetrics, 60);
        }
      } else if (ev.key === 'ArrowLeft' || ev.key === 'PageUp') {
        if (bridgeManagesSlides) {
          ev.preventDefault();
          applyBridgeSlideIndex(activeSlideIdx - 1);
        } else {
          setTimeout(reportMetrics, 60);
        }
      }
    }
  }, true);

  window.addEventListener('message', function (ev) {
    var msg = ev && ev.data;
    if (!msg || msg.source !== 'omni-host' || msg.channelId !== CHANNEL) return;
    if (msg.type === 'SET_MODE') {
      if (editingEl) finishEditing(true);
      clearHighlights();
      mode = msg.mode || 'view';
    } else if (msg.type === 'CLEAR_PICK') {
      clearHighlights();
    } else if (msg.type === 'SLIDE_NAV') {
      if (!slideList.length) scanSlides();
      if (typeof msg.index === 'number') {
        applyBridgeSlideIndex(msg.index);
      } else if (typeof msg.delta === 'number') {
        applyBridgeSlideIndex(activeSlideIdx + msg.delta);
      }
    } else if (msg.type === 'PRINT') {
      try { window.print(); } catch (_) {}
    } else if (msg.type === 'PING') {
      reportMetrics();
    }
  });

  function boot() {
    scanSlides();
    if (INITIAL_SLIDE > 0 && slideList.length >= 2) {
      applyBridgeSlideIndex(INITIAL_SLIDE);
    } else {
      reportMetrics();
    }
    post('READY', { kind: KIND });
    if (typeof ResizeObserver !== 'undefined' && document.body) {
      try {
        var ro = new ResizeObserver(function () { reportMetrics(); });
        ro.observe(document.body);
      } catch (_) {}
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { setTimeout(boot, 80); });
  } else {
    setTimeout(boot, 80);
  }
})();
<\/script>`
}

/** 静态诊断 HTML 是否存在截断或未闭合标签（防止损坏脚本吞噬后置探针形成静默僵尸页）。 */
export function inspectArtifactHtmlHealth(rawHtml: string, lang = 'html'): string[] {
  const src = (rawHtml || '').trim()
  if (!src) return ['页面内容为空']
  if (lang === 'svg') return []

  const issues: string[] = []
  const openScripts = (src.match(/<script\b/gi) ?? []).length
  const closeScripts = (src.match(/<\/script\s*>/gi) ?? []).length
  if (openScripts > closeScripts) {
    issues.push('检测到页面脚本标签未闭合（生成时可能被截断）')
  }

  const openStyles = (src.match(/<style\b/gi) ?? []).length
  const closeStyles = (src.match(/<\/style\s*>/gi) ?? []).length
  if (openStyles > closeStyles) {
    issues.push('检测到页面样式标签未闭合（生成时可能被截断）')
  }

  // 检查是否把 </body> 或 </html> 错嵌在未闭合的 <script> 之后（老版本静态补齐遗留特征）
  const lastScriptOpen = src.toLowerCase().lastIndexOf('<script')
  const lastScriptClose = src.toLowerCase().lastIndexOf('</script')
  if (lastScriptOpen !== -1 && lastScriptOpen > lastScriptClose) {
    if (!issues.some((i) => i.includes('脚本标签未闭合'))) {
      issues.push('页面脚本在末尾被截断，导致交互逻辑无法运行')
    }
  }

  // 对最后一个脚本块做快速截断尾行校验
  if (openScripts > 0 && closeScripts >= openScripts) {
    const scriptMatches = Array.from(src.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script\s*>/gi))
    for (let idx = 0; idx < scriptMatches.length; idx += 1) {
      const tagHead = scriptMatches[idx][0].slice(0, 80).toLowerCase()
      if (tagHead.includes('application/json')) continue
      const jsBody = scriptMatches[idx][1] || ''
      if (!jsBody.trim()) continue
      try {
        // 仅用 Function 构造器做纯语法解析校验（绝不调用执行！）
        new Function(jsBody)
      } catch (err) {
        if (err instanceof SyntaxError) {
          issues.push(`页面脚本存在语法错误（${err.message.slice(0, 80)}）`)
          break
        }
      }
    }
  }

  return issues
}

/** 构造置顶错误探针脚本（置于 <head> 最顶部，确保远在作者脚本之前注册，绝不被截断脚本吞噬）。 */
function buildHeadProbeScript(channelId: string): string {
  const safeChannel = JSON.stringify(channelId)
  return `<script data-omni-bridge="1">
(function () {
  var CH = ${safeChannel};
  var reported = false;
  function sendErr(msg, line, col) {
    if (reported) return;
    reported = true;
    try {
      window.parent.postMessage({
        source: 'omni-artifact',
        channelId: CH,
        type: 'RUNTIME_ERROR',
        payload: { message: String(msg || '页面脚本运行异常'), line: line || 0, col: col || 0 }
      }, '*');
    } catch (_) {}
  }
  window.addEventListener('error', function (ev) {
    sendErr(ev && ev.message ? ev.message : '页面脚本运行异常', ev && ev.lineno, ev && ev.colno);
  }, true);
  window.addEventListener('unhandledrejection', function (ev) {
    var r = ev && ev.reason ? (ev.reason.message || String(ev.reason)) : '异步交互执行异常';
    sendErr(r, 0, 0);
  });
})();
<\/script>`
}

/** 构造注入强安全 CSP + 置顶错误探针 + 双向编辑/放映桥接的沙盒 `srcDoc`。 */
export function buildSandboxedSrcDoc(
  rawHtml: string,
  channelId: string,
  lang = 'html',
  initialSlideIndex = 0
): { srcDoc: string; meta: ArtifactMetaInfo; staticIssues: string[] } {
  const staticIssues = inspectArtifactHtmlHealth(rawHtml, lang)
  const cleanOffline = buildOfflineDownloadHtml(rawHtml, lang)
  const meta = detectArtifactMeta(cleanOffline)
  const headProbe = buildHeadProbeScript(channelId)
  const bridgeScript = buildBridgeScript(channelId, meta.kind, initialSlideIndex)

  let srcDoc = cleanOffline

  // 若作者存在未闭合的 <script> 或 <style>，强制先补隔离结束标签，防止吃掉后置桥接脚本
  const openScripts = (srcDoc.match(/<script\b/gi) ?? []).length
  const closeScripts = (srcDoc.match(/<\/script\s*>/gi) ?? []).length
  if (openScripts > closeScripts) {
    if (/<\/body\s*>/i.test(srcDoc)) {
      srcDoc = srcDoc.replace(/(<\/body\s*>)/i, '\n<\/script>\n$1')
    } else {
      srcDoc += '\n<\/script>'
    }
  }
  const openStyles = (srcDoc.match(/<style\b/gi) ?? []).length
  const closeStyles = (srcDoc.match(/<\/style\s*>/gi) ?? []).length
  if (openStyles > closeStyles) {
    if (/<\/head\s*>/i.test(srcDoc)) {
      srcDoc = srcDoc.replace(/(<\/head\s*>)/i, '\n<\/style>\n$1')
    } else {
      srcDoc += '\n<\/style>'
    }
  }

  if (/<head\b[^>]*>/i.test(srcDoc)) {
    srcDoc = srcDoc.replace(/(<head\b[^>]*>)/i, `$1\n${STRICT_SANDBOX_CSP}\n${headProbe}\n${BRIDGE_STYLE}`)
  } else {
    srcDoc = `${STRICT_SANDBOX_CSP}\n${headProbe}\n${BRIDGE_STYLE}\n${srcDoc}`
  }

  if (/<\/body\s*>/i.test(srcDoc)) {
    srcDoc = srcDoc.replace(/(<\/body\s*>)/i, `${bridgeScript}\n$1`)
  } else {
    srcDoc = `${srcDoc}\n${bridgeScript}`
  }
  return { srcDoc, meta, staticIssues }
}
