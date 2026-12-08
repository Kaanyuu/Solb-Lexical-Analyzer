/* ========================================
   FILE EXPLORER
======================================== */

const uploadFolderButton = document.getElementById("uploadFolderButton");
const folderInput = document.getElementById("folderInput");
const fileList = document.getElementById("fileList");
const folderToggle = document.getElementById("folderToggle");
const folderArrow = document.getElementById("folderArrow");
const editorTabs = document.getElementById("editorTabs");
const folderNameLabel = folderToggle.querySelector(".folder-icon").nextElementSibling;

const projectFiles = new Map();
let openTabs = [];
let activeFile = null;


/* ========================================
   STARTER PROJECT
======================================== */


const starterFiles = {
    "program.solb": `//Create Trade
    def uint256 createEscrowTrade(address seller, address buyer, uint256 ethAmt, uint256 usdcPrice) public payable {
        if (msg.sender != seller) {
            revert Unauthorized();
        }

        uint256 offerId = offer(buyer, seller, ETH, ethAmt, USDC, usdcPrice, timeout(2d));

        refund {
            seller.transfer(100 wei);
        }

        return offerId;
    }

    //Swap confirmation
    def uint256 proposeInstantSwap(address seller, address buyer) public {
        uint256 swapId = swap(buyer, seller, ETH, 5, USDC, 15000, timeout(12h));
        return swapId;
    }

    //Finalize Swap
    def void finalizeSwap(uint256 swapId) public {
        accept(swapId);
    }

    //Order Function
    def uint256 postBuyOrder(uint256 amountETH, uint256 priceUSDC) public {
        uint256 orderId = order buy ETH {
            amount: amountETH;
            price: priceUSDC;
            expired: timeout(7d);
        };

        return orderId;
    }

    //Partial Order
    def void fillOrderPartially(uint256 orderId, uint256 fillAmount) public {
        accept(orderId, partial, ETH, fillAmount);
    }

    //Full Order
    def void fillOrderCompletely(uint256 orderId) public {
        accept(orderId);
    }

    //Cancel trade
    def void cancelActiveTrade(uint256 tradeId) public {
        cancel(tradeId);
    }

    //Batch Function
    def void executeAtomicArbitrage(uint256 offerA, uint256 offerB, uint256 swapC) public {
        batch settlement {
            timeout(45s);
            accept(offerA);
            accept(offerB);
            accept(swapC);
        }
    }

    //Claim Refund
    def void claimFailedTradeRefund() public {
        accept(refund);
    }

    //Check Existing
    def bool checkVaultExistence(address trader) public view {
        if (userVaults.has(trader)) {
            return true;
        }
        return false;
    }

    //Get Page
    def void getTraderPage(uint256 cursor) public view {
        registeredTraders.page(cursor, 50);
    }
`,

    "program_error_handling.solb": `// Solb error handling: standardized and custom errors
error InsufficientBalance(address account, uint256 available, uint256 required);
error InsufficientGas(gascontext);       // custom error with gas context
error TooLarge(bytecodecontext);         // custom error with bytecode context

contract Escrow {
    event Seen(uint status);

    def void withdraw(uint amount) public {
        require(amount > 0, "Invalid amount");
        if (balance < amount) {
            emit Seen(1);
        }
        copy snap = offers[id];
        storage o = offers[id];
        o.status = 2;
    }
}
`,

    "program_invalid.solb": `// Invalid tokens demonstration
contract Bad {
    uint _hidden = 5;
    uint price = 1.5;
    uint count = 12abc;
    uint big = 0xZZ;
    string s = "never closed;
    uint a = 5 @ 3;
    uint b = 4 # 2;
    uint c = $money;
    char q = 'x';
    uint ok = 10;
}
/* this comment never ends
`
};


Object.entries(starterFiles).forEach(([path, content]) => {
    projectFiles.set(path, {
        name: path.split("/").pop(),
        path,
        content,
        isText: true
    });
});


/* ========================================
   FILE TYPE HELPERS
======================================== */

function isTextFile(file) {
    const textExtensions = [
        ".solb", ".py", ".js", ".html", ".css", ".json",
        ".txt", ".md", ".xml", ".csv", ".php", ".java",
        ".c", ".cpp", ".h", ".cs", ".sql", ".yaml",
        ".yml", ".sh", ".bat", ".gitignore", ".env"
    ];

    const filename = file.name.toLowerCase();

    return file.type.startsWith("text/") ||
        textExtensions.some(extension => filename.endsWith(extension));
}

function getFileIcon(file) {
    const extension = file.name.toLowerCase().split(".").pop();

    const icons = {
        py: "🐍",
        js: "🟨",
        html: "🌐",
        css: "🎨",
        md: "📝"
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

    openTabs.forEach(path => {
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
    openTabs = openTabs.filter(openPath => openPath !== path);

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

fileList.addEventListener("click", event => {
    const item = event.target.closest(".file-item");
    if (item) openFile(item.dataset.file);
});

editorTabs.addEventListener("click", event => {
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
        selectedFiles.map(async file => {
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
                isText
            };
        })
    );

    // Replace the current project with the selected folder.
    projectFiles.clear();
    openTabs = [];
    activeFile = null;
    codeInput.value = "";

    uploadedFiles.forEach(file => {
        if (file.path) projectFiles.set(file.path, file);
    });

    folderNameLabel.textContent = rootFolder;

    updateLineNumbers();
    updateCursorPosition();
    renderTabs();
    renderFileExplorer();

    // Open the first readable file, if one exists.
    const firstTextFile = uploadedFiles.find(
        file => file.isText && file.content !== null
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
openFile("main.solb");
