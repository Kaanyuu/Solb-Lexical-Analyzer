/* ========================================
   ANALYZER
   Sends the editor text to server.py (which runs lexer.py and parser.py) and
   shows the results: Lexer tab, DFA Trace tab, Syntax Analyzer tab, error
   count, syntax colours and red underlines in the editor.
   Loaded after editor.js and explorer.js (uses their globals).
======================================== */

const LIVE_ANALYSIS = true; // re-analyze automatically after typing stops
const LIVE_DELAY = 500; // milliseconds to wait after the last keystroke
const MAX_HIGHLIGHT_CHARS = 60000;
const EDITOR_LINE_HEIGHT = 28; // keep in sync with .code-input line-height

const analyzeButton = document.getElementById("analyzeButton");
const errorCountBadge = document.getElementById("errorCount");
const statusText = document.getElementById("statusText");
const lexerPane = document.getElementById("lexer");
const tracePane = document.getElementById("dfa-trace");
const syntaxPane = document.getElementById("syntax");
const problemsContent = document.querySelector(".problems-content");

let analysisTimer = null;
let requestCounter = 0;
let lastAnalysis = null; // { source, data } of the latest good response

/* ========================================
   SMALL HELPERS
======================================== */

function esc(value) {
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function lineStarts(text) {
  const starts = [0];
  for (let i = 0; i < text.length; i++) {
    if (text[i] === "\n") starts.push(i + 1);
  }
  return starts;
}

function toOffset(starts, line, col) {
  const base = starts[line - 1] !== undefined ? starts[line - 1] : 0;
  return base + col - 1;
}

function setStatus(message) {
  statusText.textContent = message;
}

function setErrorCount(count) {
  errorCountBadge.textContent = `${count} Error${count === 1 ? "" : "s"}`;
  errorCountBadge.classList.toggle("ok", count === 0);
}

/* ========================================
   EDITOR OVERLAY (syntax colours + underlines)
   A coloured <pre> sits behind the transparent textarea.
======================================== */

const codeArea = document.createElement("div");
codeArea.className = "code-area";

const highlightLayer = document.createElement("pre");
highlightLayer.className = "highlight-layer";
highlightLayer.setAttribute("aria-hidden", "true");

codeInput.parentNode.insertBefore(codeArea, codeInput);
codeArea.append(highlightLayer, codeInput);

const TOKEN_CLASS = {
  DATA_TYPE: "tk-type",
  KEYWORD: "tk-keyword",
  ACCESS_SPECIFIER: "tk-keyword",
  MUTABILITY: "tk-keyword",
  DATA_LOCATION: "tk-keyword",
  CONTEXT_KEYWORD: "tk-keyword",
  ASSET_BINDER: "tk-keyword",
  GLOBAL: "tk-keyword",
  TRADINGFUNC: "tk-trade",
  BOOL_LITERAL: "tk-literal",
  INTEGER: "tk-number",
  DECIMAL: "tk-number",
  HEX_LITERAL: "tk-number",
  DURATION: "tk-number",
  ASSET_LITERAL: "tk-number",
  STRING_LITERAL: "tk-string",
};

function fillRange(array, start, length, value) {
  const end = Math.min(start + length, array.length);
  for (let i = Math.max(start, 0); i < end; i++) array[i] = value;
}

function renderHighlights() {
  const text = codeInput.value;
  const analysis =
    lastAnalysis && lastAnalysis.source === text ? lastAnalysis.data : null;

  // Without a matching analysis, just mirror the plain text.
  if (!analysis || text.length > MAX_HIGHLIGHT_CHARS) {
    highlightLayer.innerHTML = esc(text) + "\n";
    syncHighlightScroll();
    return;
  }

  const starts = lineStarts(text);
  const classes = new Array(text.length).fill("");
  const underline = new Uint8Array(text.length);

  analysis.comments.forEach((c) => {
    fillRange(classes, toOffset(starts, c.line, c.col), c.length, "tk-comment");
  });

  analysis.tokens.forEach((t) => {
    const cls = TOKEN_CLASS[t.category || t.type];
    if (cls) fillRange(classes, toOffset(starts, t.line, t.col), t.length, cls);
  });

  analysis.diagnostics.forEach((d) => {
    let start = toOffset(starts, d.line, d.col);
    // "expected ';'" points just after a token, often at a line break.
    // Underline the last visible character instead so it can be seen.
    if (start >= text.length || text[start] === "\n")
      start = Math.max(0, start - 1);
    fillRange(underline, start, Math.max(d.length, 1), 1);
  });

  let html = "";
  let i = 0;
  while (i < text.length) {
    const cls = classes[i];
    const bad = underline[i];
    let j = i + 1;
    while (j < text.length && classes[j] === cls && underline[j] === bad) j++;

    const chunk = esc(text.slice(i, j));
    const names = (cls + (bad ? " tk-error" : "")).trim();
    html += names ? `<span class="${names}">${chunk}</span>` : chunk;
    i = j;
  }

  highlightLayer.innerHTML = html + "\n";
  syncHighlightScroll();
}

function syncHighlightScroll() {
  highlightLayer.scrollTop = codeInput.scrollTop;
  highlightLayer.scrollLeft = codeInput.scrollLeft;
}

/* ========================================
   RESULT PANELS
======================================== */

const EMPTY_LEXER =
  '<p class="empty-message">No lexical analysis results yet.</p>';
const EMPTY_TRACE = '<p class="empty-message">No DFA trace available yet.</p>';
const EMPTY_SYNTAX =
  '<p class="empty-message">No syntax analysis results yet.</p>';

function clearResults() {
  lexerPane.innerHTML = EMPTY_LEXER;
  tracePane.innerHTML = EMPTY_TRACE;
  syntaxPane.innerHTML = EMPTY_SYNTAX;
  setErrorCount(0);
  setStatus("Ready");
}

function showServerError(message) {
  const html = `<p class="empty-message error-text">${esc(message)}</p>`;
  lexerPane.innerHTML = html;
  tracePane.innerHTML = html;
  syntaxPane.innerHTML = html;
}

function problemListHtml(title, problems, more) {
  if (problems.length === 0) {
    return `<div class="result-title ok-text">${esc(title)}: none</div>`;
  }

  const items = problems
    .map(
      (p) => `
        <li class="problem-item jump" data-line="${p.line}" data-col="${p.col}" data-len="${p.length}">
            <span class="problem-loc">Line: ${p.line}: Col: ${p.col}</span>
            <span class="problem-msg">${esc(p.message)}</span>
        </li>`,
    )
    .join("");

  // The server reports one error at a time; tell the user more may follow.
  const hint = more
    ? '<div class="problem-hint">Fix this error to see the next one.</div>'
    : "";

  return `<div class="result-title bad-text">${esc(title)} (${problems.length})</div>
            <ul class="problem-list">${items}</ul>${hint}`;
}

function renderLexer(data) {
  const lexical = data.diagnostics.filter((d) => d.source === "lexical");

  const rows = data.tokens
    .map(
      (t) => `
        <tr class="jump${t.type === "INVALID" ? " invalid-row" : ""}"
            data-line="${t.line}" data-col="${t.col}" data-len="${t.length}">
            <td>${esc(t.lexeme)}</td>
            <td>${esc(t.type === "INVALID" ? "INVALID_TOKEN" : t.type)}</td>
        </tr>`,
    )
    .join("");

  lexerPane.innerHTML = `
        ${problemListHtml("Lexical errors", lexical, data.more_errors)}
        <div class="result-title">Symbol table (${data.tokens.length} tokens)</div>
        <table class="symbol-table">
            <thead><tr><th>Lexeme</th><th>Token</th></tr></thead>
            <tbody>${rows}</tbody>
        </table>`;
}

function renderTrace(data) {
  const lines = data.trace.map((line) => {
    const safe = esc(line);
    if (line.startsWith("ACCEPT"))
      return `<span class="trace-accept">${safe}</span>`;
    if (line.startsWith("REJECT"))
      return `<span class="trace-reject">${safe}</span>`;
    return safe;
  });

  tracePane.innerHTML = `
        <div class="result-title">Character-by-character scan and DFA transitions</div>
        <pre class="trace-text">${lines.join("\n")}</pre>`;
}

function treeNodeHtml(node, depth) {
  const label =
    `<span class="node-label${node.label === "Error" ? " node-error" : ""}">${esc(node.label)}</span>` +
    (node.text !== null
      ? `<span class="node-text">${esc(node.text)}</span>`
      : "");
  const where = node.line
    ? ` data-line="${node.line}" data-col="${node.col}" data-len="1"`
    : "";

  if (node.children.length === 0) {
    return `<div class="tree-leaf tree-jump"${where}>${label}</div>`;
  }

  const children = node.children
    .map((child) => treeNodeHtml(child, depth + 1))
    .join("");
  return `<details${depth < 2 ? " open" : ""}>
                <summary class="tree-jump"${where}>${label}</summary>${children}
            </details>`;
}

function renderSyntax(data) {
  const syntax = data.diagnostics.filter((d) => d.source === "syntax");

  syntaxPane.innerHTML = `
        ${problemListHtml("Syntax errors", syntax, data.more_errors)}
        <div class="result-title">
            Parse tree
            <button type="button" class="mini-button" data-action="expand">Expand all</button>
            <button type="button" class="mini-button" data-action="collapse">Collapse all</button>
            <span class="hint">double-click a node to jump to its code</span>
        </div>
        <div class="parse-tree">${treeNodeHtml(data.tree, 0)}</div>`;
}

/* ========================================
   RUNNING THE ANALYSIS
======================================== */

function scheduleAnalysis(delay = LIVE_DELAY) {
  clearTimeout(analysisTimer);
  analysisTimer = setTimeout(runAnalysis, delay);
}

async function runAnalysis() {
  clearTimeout(analysisTimer);
  const source = codeInput.value;
  const requestId = ++requestCounter;

  if (source.trim() === "") {
    lastAnalysis = null;
    clearResults();
    renderHighlights();
    return;
  }

  setStatus("Analyzing...");

  try {
    const response = await fetch("/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);

    if (requestId !== requestCounter) return; // a newer request exists

    lastAnalysis = { source, data };
    renderLexer(data);
    renderTrace(data);
    renderSyntax(data);
    renderHighlights();

    const count = data.diagnostics.length;
    setErrorCount(count);
    setStatus(
      count === 0
        ? "Analysis complete - no problems"
        : data.more_errors
          ? "Analysis complete - showing the first error, fix it to see the next"
          : `Analysis complete - ${count} problem${count === 1 ? "" : "s"}`,
    );
  } catch (error) {
    if (requestId !== requestCounter) return;
    lastAnalysis = null;
    showServerError(
      "Cannot reach the analyzer. Start it with:  python server.py  " +
        "and open http://localhost:8000  (" +
        error.message +
        ")",
    );
    setStatus("Analyzer not reachable");
    renderHighlights();
  }
}

/* ========================================
   JUMP TO A POSITION IN THE EDITOR
======================================== */

function jumpTo(line, col, length) {
  const text = codeInput.value;
  const start = Math.min(toOffset(lineStarts(text), line, col), text.length);

  codeInput.focus();
  codeInput.setSelectionRange(start, Math.min(start + length, text.length));
  codeInput.scrollTop = Math.max(0, (line - 4) * EDITOR_LINE_HEIGHT);

  updateCursorPosition();
  syncEditorScroll();
  syncHighlightScroll();
}

function jumpFromElement(element) {
  const target = element.closest("[data-line]");
  if (!target) return;
  jumpTo(
    Number(target.dataset.line),
    Number(target.dataset.col),
    Number(target.dataset.len || 0),
  );
}

problemsContent.addEventListener("click", (event) => {
  const jump = event.target.closest(".jump");
  if (jump) {
    jumpFromElement(jump);
    return;
  }

  const action = event.target.closest("[data-action]");
  if (action) {
    const open = action.dataset.action === "expand";
    syntaxPane.querySelectorAll("details").forEach((d) => {
      d.open = open;
    });
  }
});

problemsContent.addEventListener("dblclick", (event) => {
  const node = event.target.closest(".tree-jump");
  if (node) jumpFromElement(node);
});

/* ========================================
   WIRING
======================================== */

analyzeButton.addEventListener("click", runAnalysis);

codeInput.addEventListener("input", () => {
  renderHighlights();
  if (LIVE_ANALYSIS) scheduleAnalysis();
});

// Ctrl+Enter runs the analysis. Registered in the capture phase so it runs
// before editor.js's Enter handler (which would insert a new line).
codeInput.addEventListener(
  "keydown",
  (event) => {
    if (event.ctrlKey && event.key === "Enter") {
      event.preventDefault();
      event.stopImmediatePropagation();
      runAnalysis();
    }
  },
  true,
);

codeInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter" || event.key === "Tab") {
    // editor.js edits the text without an "input" event for these keys.
    renderHighlights();
    if (LIVE_ANALYSIS) scheduleAnalysis();
  }
});

codeInput.addEventListener("scroll", syncHighlightScroll);

// Re-analyze whenever a different file is opened or a tab is closed.
const originalOpenFile = openFile;
openFile = function (path) {
  originalOpenFile(path);
  renderHighlights();
  scheduleAnalysis(0);
};

const originalCloseTab = closeTab;
closeTab = function (path) {
  originalCloseTab(path);
  renderHighlights();
  scheduleAnalysis(0);
};

renderHighlights();
scheduleAnalysis(0);