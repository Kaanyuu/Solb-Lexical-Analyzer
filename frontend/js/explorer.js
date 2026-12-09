/* ========================================
   FILE EXPLORER
======================================== */

const uploadFolderButton = document.getElementById("uploadFolderButton");
const folderInput = document.getElementById("folderInput");
const fileList = document.getElementById("fileList");
const folderToggle = document.getElementById("folderToggle");
const folderArrow = document.getElementById("folderArrow");
const editorTabs = document.getElementById("editorTabs");
const folderNameLabel =
  folderToggle.querySelector(".folder-icon").nextElementSibling;

const projectFiles = new Map();
let openTabs = [];
let activeFile = null;

/* ========================================
   STARTER PROJECT
   The sample programs live in js/starter-files.js (loaded before this file).
======================================== */

Object.entries(starterFiles).forEach(([path, content]) => {
  projectFiles.set(path, {
    name: path.split("/").pop(),
    path,
    content,
    isText: true,
  });
});

/* ========================================
   FILE TYPE HELPERS
======================================== */

function isTextFile(file) {
  const textExtensions = [
    ".solb",
    ".py",
    ".js",
    ".html",
    ".css",
    ".json",
    ".txt",
    ".md",
    ".xml",
    ".csv",
    ".php",
    ".java",
    ".c",
    ".cpp",
    ".h",
    ".cs",
    ".sql",
    ".yaml",
    ".yml",
    ".sh",
    ".bat",
    ".gitignore",
    ".env",
  ];

  const filename = file.name.toLowerCase();

  return (
    file.type.startsWith("text/") ||
    textExtensions.some((extension) => filename.endsWith(extension))
  );
}

function getFileIcon(file) {
  const extension = file.name.toLowerCase().split(".").pop();

  const icons = {
    py: "🐍",
    js: "🟨",
    html: "🌐",
    css: "🎨",
    md: "📝",
  };

  if (!file.isText) return "📦";
  return icons[extension] || "📄";
}

/* ========================================
   RENDER EXPLORER
======================================== */

function renderFileExplorer() {
  fileList.innerHTML = "";

  projectFiles.forEach((file, path) => {
    const item = document.createElement("div");
    item.className = "file-item";
    item.dataset.file = path;
    item.title = path;

    if (path === activeFile) {
      item.classList.add("active-file");
    }

    const icon = document.createElement("span");
    icon.className = "file-icon";
    icon.textContent = getFileIcon(file);

    const name = document.createElement("span");
    name.className = "file-name";
    name.textContent = file.name;

    item.append(icon, name);
    fileList.appendChild(item);
  });
}

/* ========================================
   FILE CONTENT AND TABS
======================================== */

function saveActiveFile() {
  if (!activeFile) return;

  const file = projectFiles.get(activeFile);
  if (file) file.content = codeInput.value;
}

function renderTabs() {
  editorTabs.innerHTML = "";

  openTabs.forEach((path) => {
    const file = projectFiles.get(path);
    if (!file) return;

    const tab = document.createElement("button");
    tab.type = "button";
    tab.className = "editor-tab";
    tab.dataset.file = path;

    if (path === activeFile) {
      tab.classList.add("active-tab");
    }

    const filename = document.createElement("span");
    filename.textContent = file.name;
    filename.title = path;

    const closeButton = document.createElement("span");
    closeButton.className = "tab-close";
    closeButton.textContent = "×";
    closeButton.title = "Close tab";
    closeButton.setAttribute("aria-label", `Close ${file.name}`);

    tab.append(filename, closeButton);
    editorTabs.appendChild(tab);
  });
}

function openFile(path) {
  const file = projectFiles.get(path);
  if (!file || !file.isText) return;

  saveActiveFile();

  if (!openTabs.includes(path)) {
    openTabs.push(path);
  }

  activeFile = path;
  codeInput.value = file.content;

  updateLineNumbers();
  codeInput.setSelectionRange(0, 0);
  updateCursorPosition();

  renderFileExplorer();
  renderTabs();
}

function closeTab(path) {
  saveActiveFile();

  const wasActive = path === activeFile;
  openTabs = openTabs.filter((openPath) => openPath !== path);

  if (wasActive) {
    activeFile = null;

    if (openTabs.length > 0) {
      openFile(openTabs[openTabs.length - 1]);
    } else {
      codeInput.value = "";
      updateLineNumbers();
      updateCursorPosition();
      renderTabs();
      renderFileExplorer();
    }
  } else {
    renderTabs();
  }
}

/* ========================================
   CLICK EVENTS
======================================== */

fileList.addEventListener("click", (event) => {
  const item = event.target.closest(".file-item");
  if (item) openFile(item.dataset.file);
});

editorTabs.addEventListener("click", (event) => {
  const tab = event.target.closest(".editor-tab");
  if (!tab) return;

  if (event.target.closest(".tab-close")) {
    closeTab(tab.dataset.file);
  } else {
    openFile(tab.dataset.file);
  }
});

codeInput.addEventListener("input", saveActiveFile);

folderToggle.addEventListener("click", () => {
  fileList.classList.toggle("hidden");
  folderArrow.classList.toggle("collapsed");
});

/* ========================================
   FOLDER UPLOAD
======================================== */

uploadFolderButton.addEventListener("click", () => folderInput.click());

folderInput.addEventListener("change", async () => {
  const selectedFiles = Array.from(folderInput.files);
  if (selectedFiles.length === 0) return;

  const rootFolder = selectedFiles[0].webkitRelativePath.split("/")[0];

  // Read the selected folder's files.
  const uploadedFiles = await Promise.all(
    selectedFiles.map(async (file) => {
      const relativePath = file.webkitRelativePath
        .split("/")
        .slice(1)
        .join("/");

      const isText = isTextFile(file);
      let content = null;

      if (isText) {
        try {
          content = await file.text();
        } catch (error) {
          console.error(`Unable to read ${file.name}:`, error);
        }
      }

      return {
        path: relativePath,
        name: file.name,
        content,
        isText,
      };
    }),
  );

  // Replace the current project with the selected folder.
  projectFiles.clear();
  openTabs = [];
  activeFile = null;
  codeInput.value = "";

  uploadedFiles.forEach((file) => {
    if (file.path) projectFiles.set(file.path, file);
  });

  folderNameLabel.textContent = rootFolder;

  updateLineNumbers();
  updateCursorPosition();
  renderTabs();
  renderFileExplorer();

  // Open the first readable file, if one exists.
  const firstTextFile = uploadedFiles.find(
    (file) => file.isText && file.content !== null,
  );

  if (firstTextFile) {
    openFile(firstTextFile.path);
  }

  // Allow the same folder to be selected again later.
  folderInput.value = "";
});

/* ========================================
   INITIALIZE
======================================== */

renderFileExplorer();
openFile("program.solb");
