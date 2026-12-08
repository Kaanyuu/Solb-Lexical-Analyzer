/* ========================================
   EDITOR ELEMENTS
======================================== */

const codeInput = document.getElementById("codeInput");
const lineNumbers = document.getElementById("lineNumbers");
const cursorPosition = document.getElementById("cursorPosition");


/* ========================================
   LINE NUMBERS AND CURSOR
======================================== */

function updateLineNumbers() {
    const totalLines = codeInput.value.split("\n").length;
    lineNumbers.innerHTML = Array.from(
        { length: totalLines },
        (_, index) => `<div>${index + 1}</div>`
    ).join("");

    syncEditorScroll();
}

function syncEditorScroll() {
    lineNumbers.scrollTop = codeInput.scrollTop;
}

function updateCursorPosition() {
    const cursor = codeInput.selectionStart;
    const textBeforeCursor = codeInput.value.slice(0, cursor);
    const lines = textBeforeCursor.split("\n");

    const line = lines.length;
    const column = lines[lines.length - 1].length + 1;

    cursorPosition.textContent = `Ln ${line}, Col ${column} · UTF-8`;
}


/* ========================================
   KEYBOARD INPUT
======================================== */

function insertNewLine() {
    const start = codeInput.selectionStart;
    const end = codeInput.selectionEnd;
    const currentLineStart = codeInput.value.lastIndexOf("\n", start - 1) + 1;
    const currentLine = codeInput.value.slice(currentLineStart, start);

    const indentation = currentLine.match(/^\s*/)[0];
    const extraIndent = currentLine.trimEnd().endsWith("{") ? "    " : "";

    codeInput.setRangeText(
        "\n" + indentation + extraIndent,
        start,
        end,
        "end"
    );
}

function insertIndentation() {
    codeInput.setRangeText(
        "    ",
        codeInput.selectionStart,
        codeInput.selectionEnd,
        "end"
    );
}

codeInput.addEventListener("keydown", event => {
    if (event.key === "Enter") {
        event.preventDefault();
        insertNewLine();
        updateLineNumbers();
        updateCursorPosition();
    } else if (event.key === "Tab") {
        event.preventDefault();
        insertIndentation();
        updateLineNumbers();
        updateCursorPosition();
    }
});


/* ========================================
   EDITOR EVENTS
======================================== */

codeInput.addEventListener("input", () => {
    updateLineNumbers();
    updateCursorPosition();
});

codeInput.addEventListener("click", updateCursorPosition);
codeInput.addEventListener("keyup", updateCursorPosition);
codeInput.addEventListener("select", updateCursorPosition);
codeInput.addEventListener("scroll", syncEditorScroll);


/* ========================================
   INITIALIZE
======================================== */

updateLineNumbers();
updateCursorPosition();
