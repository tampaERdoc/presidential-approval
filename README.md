# Presidential Approval Comparison

Weekly comparison of Donald Trump's second-term net approval with every president since 1941, each read at the same point in the term. History is Gallup as compiled by the American Presidency Project at UC Santa Barbara. After Gallup ended its series in early 2026, the second-term line uses the polls of all adults that the same project compiles.

## Where things are
- The page is docs/index.html, published with GitHub Pages.
- Figures are in docs/figures. The three latest-*.png files are always the newest run, and the dated files keep every run.
- pipeline/ holds the code (update.py fetches and builds, render.js draws the figures, page_template.html is the page).
- data/ holds every poll used, the weekly history and the latest numbers.
- .github/workflows/weekly.yml runs the update every Monday at 6:57 AM Eastern and can be run by hand from the Actions tab.

## How each weekly run works
1. Fetch the 16 approval tables from the American Presidency Project.
2. If there are no new second-term polls, stop and change nothing (exit code 3).
3. If a table fails to load or a check fails, stop and change nothing (exit code 2).
4. Otherwise rebuild the page, draw the three figures, copy them into docs, update data and commit.

## Note on hand-added polls
The page as first published here carries data through November 11, 2026, including eight newer all-adult polls added by hand on November 2 and 16, 2026 (data/added_polls.csv). The Action uses only the project's own tables, so it stops with code 2 until the project lists a second-term poll that ended on or after November 11, 2026. From then on it updates on its own.

Method rules and the decisions log are in HANDOFF.md.
