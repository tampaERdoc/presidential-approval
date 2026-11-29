# HANDOFF. Presidential Approval Comparison weekly update

Last updated 2026-11-16
Owner Jason W. Wilson, MD, PhD

Read this before running or changing the weekly update. README.md has the short status.

## The job
Every Monday, pull the American Presidency Project approval tables, rebuild the page and the three figures, republish the page to the same artifact URL, and send Jason the figures with a short summary. If no new second-term polls were added since the last run, change nothing and send one line saying so.

## Where everything lives

| Item | Location |
|---|---|
| Page | https://claude.ai/artifact/6pEsGBHfSBT41ZAgzbgBaK (title "Presidential Approval Comparison") |
| Source of truth for code and data | Files published with the page under project/ |
| Mirror for Jason | iCloud Drive "PRESIDENTIAL APPROVAL" (README, HANDOFF, pipeline, data, figures). Not updated weekly |
| Scheduled task | "Weekly presidential approval update", Mondays 6:57 AM Eastern, runs in the cloud |
| Data source | https://www.presidency.ucsb.edu/statistics/data/presidential-job-approval and the 16 per-president pages listed in update.py |

Files under project/ on the page

| Published path | What it is |
|---|---|
| project/README.md | Short status, same text as the iCloud README |
| project/HANDOFF.md | This file |
| project/pipeline/update.py | Fetches, cleans, computes and builds the page and figure pages |
| project/pipeline/render.js | Turns the figure pages into PNGs |
| project/pipeline/page_template.html | Page template that update.py fills |
| project/data/history.csv | One row per weekly run. The next run appends to it |
| project/data/latest.json | Headline numbers from the last run |
| project/data/polls_clean.csv | Every poll used, with day in term and net |
| project/data/lows.csv | Lowest smoothed reading and worst poll for each presidency |
| project/data/summary_at_anchor.csv | Each presidency at the comparison day |
| project/data/excluded_rows.csv | Rows dropped by the cleaning rules, with the reason |
| project/data/pollsters.csv | Second-term polls by pollster |
| project/data/added_polls.csv | The eight polls added by hand on November 2 and November 16, 2026, with sources and the date each was added. Not read by the pipeline |

## Weekly steps
These are the steps the Monday task follows. A person or a Claude session running it by hand follows the same steps.

1. Make a new empty working folder. Call it WORK below.
2. With the Artifact tool, read the page (action read, url https://claude.ai/artifact/6pEsGBHfSBT41ZAgzbgBaK). Then read these published files with paths and out_dir set to WORK, so they land at WORK/project/...
   project/HANDOFF.md, project/pipeline/update.py, project/pipeline/render.js, project/pipeline/page_template.html, project/data/history.csv
3. Run the update from WORK.
   ```
   python3 -I project/pipeline/update.py --work run --history project/data/history.csv --note "weekly update"
   ```
4. Act on the exit code.
   - 3 means no new second-term polls since the last history row. Stop. Do not republish. Send one sentence saying no new polls were added and the page still shows data through the as_of date in project/data/history.csv.
   - 2 means a data problem (a page failed to fetch or parse, or a check failed). Stop. Do not republish. Send the DATA_PROBLEM line and what was tried.
   - 0 means the build worked. Continue.
5. Look at run/data/summary.txt and run/data/latest.json before publishing. Check that as_of is later than the previous history row, that net approval is between −60 and +20, and that change_since_last is no more than 8 points either way. If the change is larger, look at the newest rows for Trump2 in run/data/polls_clean.csv and name the polls that drove it in the message. If anything looks wrong, do not publish and say why.
6. Render the figures.
   ```
   NODE_PATH=$(npm root -g) node project/pipeline/render.js run/figures
   ```
7. Republish the page with the Artifact tool. Use url https://claude.ai/artifact/6pEsGBHfSBT41ZAgzbgBaK, file_path run/site/index.html, no icon, and these files.
   ```
   project/data/history.csv            run/data/history.csv
   project/data/latest.json            run/data/latest.json
   project/data/polls_clean.csv        run/data/polls_clean.csv
   project/data/lows.csv               run/data/lows.csv
   project/data/summary_at_anchor.csv  run/data/summary_at_anchor.csv
   project/data/excluded_rows.csv      run/data/excluded_rows.csv
   project/data/pollsters.csv          run/data/pollsters.csv
   ```
   Leave the pipeline files, README and HANDOFF out unless they changed. Files left out are kept as they are.
8. Send the three PNGs in run/figures with SendUserFile, and a short message of two or three sentences built from run/data/summary.txt. Plain sentences, no colons, semicolons or em dashes.
9. If the session is linked to Jason's Mac, also copy the PNGs into iCloud "PRESIDENTIAL APPROVAL/Figures". The Monday task is not linked, so it skips this.

## Running it by hand
Say "Update the presidential approval tracker" in any Claude session. The session should read this file from the page (step 2) and follow the weekly steps. For a rerun of a past week, add --cutoff YYYY-MM-DD to step 3. A run with the same cutoff replaces that week's history row instead of adding a second one.

When the project's tables have stalled and Jason asks for newer numbers, add the newer all-adult polls by hand the way the November 2 and November 16 entries in the decisions log describe. Carry forward every row in project/data/added_polls.csv that the project still has not listed, add the new ones to that file, and say so on the page.

## Changing the pipeline
Edit the files from step 2, test with a run, then republish the page with the changed pipeline files included in step 7. Then copy the same files to the iCloud mirror when a session is linked to the Mac, and add a dated line to the decisions log below. The Monday task always runs whatever is published with the page.

## Method rules
These are fixed. Change one only with a dated line in the decisions log.

1. Sources. Gallup approve and disapprove readings from the American Presidency Project for Roosevelt's third term (from January 1941) through Biden. For Trump's second term, the project's page for that term, which is Gallup through December 2025 and then the polls of all adults the project compiles.
2. Cleaning. Drop a row when approve plus disapprove plus unsure falls outside 95 to 102 percent, which catches typing errors. When an end date cannot be read, use the start date and log a warning. Keep repeated polls as listed.
3. Day in term. The midpoint of the field period minus the day the term began. For Truman, Johnson and Ford that is the day they were sworn in.
4. Smoothing. Local-linear regression with a Gaussian kernel. Bandwidth is the larger of 35 days and the distance to the third nearest poll. Smoothed points every 4 days.
5. Comparison day. The end date of the latest second-term poll on or before the cutoff. A presidency is ranked only if the comparison day is no more than 21 days past its last poll.
6. Lows. The lowest point of the smoothed line over the whole tenure (to date for the second term), and the single worst poll. Ties on the worst poll go to the lower approval, then the earlier date. The number of tied polls is shown.
7. Pollster names are normalized by the list in update.py, so "ap/norc" and "AP-NORC" count as one pollster.

## Checks the script makes
- Each of the 16 tables must parse with at least a minimum number of rows (set per president in update.py).
- Approve and disapprove must be in plausible ranges.
- The latest second-term poll date may not move backward compared with the last history row.
- Every template placeholder must be filled.
- When the latest poll date and the poll count both match the last history row, the script exits with code 3 and builds nothing.

## Decisions log
- 2026-09-27. First comparison built from the Economist chart of September 16, 2026, at day 604 of the term. The second-term series here read −26, the same as the Economist that day.
- 2026-10-26. Moved to weekly updates. The comparison day is now the latest poll date, not a fixed day. Added the lowest-ever chart and the weekly log to the page.
- 2026-10-26. Kept the 35-day local-linear smooth from the September build. Wider floors of 45 and 60 days and a pollster house-effect adjustment were tested on the September 14 to October 26 weeks. They cut the average weekly change in the latest value from about 3 points to about 2, but they also flattened historical lows by 1 to 3 points (Truman −40 to −38 and Reagan −14 to −11 at 60 days). Revisit if the weekly swings get distracting.
- 2026-10-26. Renamed the page from "Twenty Months In" to "Presidential Approval Comparison", because the month count changes every week.
- 2026-10-26. Poll averages are not pulled weekly. Claude cannot read the Economist's page, and the Wikipedia aggregator table it was checked against showed August 30 numbers on October 26. The page keeps the dated September 16 Economist comparison instead.
- 2026-11-02. The Monday run found no new polls in the project's tables (code 3, the project's page was last updated October 21). At Jason's request, four all-adult polls released after October 20 that the project had not yet listed were added by hand from the pollsters' own releases. They are Focaldata October 16 to 20 (34/59/7), CBS News/YouGov October 21 to 23 (39/61), Reuters/Ipsos October 22 to 26 (32/66, 2 skipped) and I&I/TIPP October 27 to 30 (41/51/8). Only pollsters the project already lists were searched. Registered-voter polls were left out under rule 1, which dropped Economist/YouGov October 19 to 20 and 23 to 26 and NPR/PBS News/Marist October 19 to 20. The rows were appended to a copy of the second-term table and the update was run with --offline and a copy of the template carrying a note on the page. The pipeline code and the published template are unchanged, so the next run goes back to the project's tables alone. The latest value rose from −32 to −28, mostly because of I&I/TIPP and CBS News/YouGov, which run less negative than the other pollsters. Without those two it would have been about −32.
- 2026-11-16. The Monday run stopped with code 2 as expected, because the project's second-term page still read Last Updated 10/21/26 and its newest poll ended October 20. At Jason's request the four November 2 polls were carried forward and four newer all-adult polls from pollsters the project already lists were added by hand from the pollsters' own releases. They are Reuters/Ipsos October 29 to November 2 (32/64, 3 skipped), Focaldata October 30 to November 1 (33/61/6), Reuters/Ipsos November 6 to 9 (32/65, 3 skipped) and Economist/YouGov November 9 to 11 (32/63/5, U.S. adult citizens). The CBS News/YouGov and I&I/TIPP rows from November 2 were rechecked against their releases and both are samples of all adults. Registered or likely voter polls were left out under rule 1, which this time dropped Economist/YouGov November 4 to 6 (3,166 registered voters). Searches found no newer all-adult national poll from AP-NORC, CNN/SSRS, Marist, Pew, ABC/Washington Post/Ipsos, Marquette, Verasight or AM Research Group. Verasight's November release was expected around November 17. Same method as November 2, with rows appended to a copy of the second-term table, an --offline run and a copy of the template carrying a note on the page. The published pipeline and template are unchanged. The latest value moved from −28 to −29, with data through November 11, day 660, and that is the lowest point of the smoothed line so far.

## Known issues
- The latest value sits at the end of the line, where the smooth has polls on one side only. It can move a few points from week to week and is revised as later polls arrive. The backfilled weeks went −26, −28, −32, −26, −26, −31, −32.
- The American Presidency Project adds polls in batches, sometimes a week or two after fieldwork. A quiet week usually means a code 3 run, not a problem.
- Smaller pollsters such as AM Research Group and Issues & Insights/TIPP are included because the project lists them. At setup the worst single poll was a tie at −38 between AM Research Group (29/67) and AP-NORC (31/69). The tie rule picks AM Research Group because its approval is lower.
- Shorter presidencies leave the ranking as the term goes on. Ford drops out after June 15, 2027, Kennedy after December 1, 2027, Roosevelt after January 5, 2028 (the archive stops in December 1943) and Carter after December 27, 2028. They stay in the lows chart.
- One Biden row in the archive has an unreadable end date ("2/20/224"). The start date is used and a warning is logged each run.
- After the November 16, 2026 update the last history row has as_of 2026-11-11 and 65 polls, 8 of them added by hand. Until the project lists a second-term poll that ended on or after November 11, the Monday run stops with code 2 (DATA_PROBLEM, latest poll date earlier than the last history row) and leaves the page as it is. That is expected and clears once the project catches up. From then on the page uses the project's own rows for these polls, so hand-added polls the project never lists drop out at that point.

## Change log
- 2026-10-26. Weekly pipeline, README and HANDOFF created. Weekly log backfilled for September 14 to October 19. First weekly build with data through October 20, 2026.
- 2026-11-02. First automatic Monday run found no new polls (code 3). Four newer polls were then added by hand at Jason's request and the page was rebuilt with data through October 30, 2026, day 648, net −28. Added project/data/added_polls.csv.
- 2026-11-16. Monday run stopped with code 2 as expected. At Jason's request the page was rebuilt with the four November 2 polls and four newer polls added by hand, data through November 11, 2026, day 660, 65 polls, net −29. project/data/added_polls.csv now has eight rows and an added_on column. Updated this file and README.md.
