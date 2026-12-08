const problemTabs = document.querySelectorAll(".problem-tab");
const problemContents = document.querySelectorAll(".problem-tab-content");

problemTabs.forEach((tab) => {
    tab.addEventListener("click", () => {
        const target = tab.dataset.tab;

        // Remove active state from all tabs
        problemTabs.forEach((item) => {
            item.classList.remove("active");
        });

        // Hide all tab contents
        problemContents.forEach((content) => {
            content.classList.remove("active");
        });

        // Activate the selected tab
        tab.classList.add("active");

        // Show the selected content
        document.getElementById(target).classList.add("active");
    });
});