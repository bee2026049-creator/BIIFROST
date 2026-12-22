/*
   BIFROST - Page Behaviors (JavaScript)
   ======================================
   This file adds small, friendly BEHAVIORS to the landing page:

     1. Smooth scrolling: clicking a menu link glides to that section
        instead of jumping instantly.
     2. Fade-in animation: sections and cards gently fade upward into
        view as you scroll down to them.
     3. Auto year: the footer always shows the current year.

   Nothing here talks to servers, tracks users, or changes page content.
*/

// Runs once the browser has finished building the page.
document.addEventListener("DOMContentLoaded", function () {

    /* ---------- 1. Smooth scrolling for in-page links ---------- */
    // Find every link that starts with "#" (a link to a section on this page).
    document.querySelectorAll('a[href^="#"]').forEach(function (link) {
        link.addEventListener("click", function (event) {
            // The id of the section the link points to (e.g. "#features").
            var targetId = link.getAttribute("href");

            // Look up the matching section element on the page.
            var target = document.querySelector(targetId);

            if (target) {
                // Stop the browser's default instant jump...
                event.preventDefault();

                // ...and glide there smoothly instead.
                target.scrollIntoView({ behavior: "smooth" });
            }
        });
    });

    /* ---------- 2. Fade-in animation for sections and cards ---------- */
    // Give each of these elements the "reveal" class (defined in CSS),
    // which starts them invisible and slightly lower on the page.
    var revealTargets = document.querySelectorAll(
        ".about .container, .card, .get-started .container"
    );
    revealTargets.forEach(function (el) {
        el.classList.add("reveal");
    });

    // An IntersectionObserver "watches" elements and tells us when
    // each one scrolls into the visible area of the window.
    var observer = new IntersectionObserver(
        function (entries) {
            entries.forEach(function (entry) {
                if (entry.isIntersecting) {
                    // Element is visible: add the class that fades it in...
                    entry.target.classList.add("reveal-visible");

                    // ...and stop watching it (we only animate once).
                    observer.unobserve(entry.target);
                }
            });
        },
        {
            threshold: 0.15 // trigger when 15% of the element is visible
        }
    );

    // Start watching every reveal target.
    revealTargets.forEach(function (el) {
        observer.observe(el);
    });

    /* ---------- 3. Show the real current year in the footer ---------- */
    var yearElement = document.getElementById("year");
    if (yearElement) {
        yearElement.textContent = new Date().getFullYear();
    }

    /* ---------- 4. Mobile navigation toggle ---------- */
    // Every page has at most one toggle button (.nav-toggle) that
    // controls the navigation list named in aria-controls. Tapping the
    // button shows/hides the list; picking a link or pressing Escape
    // closes it again so the menu never stays stuck open.
    document.querySelectorAll(".nav-toggle").forEach(function (button) {
        var menu = document.getElementById(
            button.getAttribute("aria-controls"));
        if (!menu) {
            return;
        }

        function setMenu(open) {
            menu.classList.toggle("nav-open", open);
            button.setAttribute("aria-expanded", open ? "true" : "false");
        }

        button.addEventListener("click", function () {
            setMenu(!menu.classList.contains("nav-open"));
        });

        menu.addEventListener("click", function (event) {
            if (event.target && event.target.closest("a")) {
                setMenu(false);
            }
        });

        document.addEventListener("keydown", function (event) {
            if (event.key === "Escape") {
                setMenu(false);
            }
        });
    });
});
