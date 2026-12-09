# Defect log

User Story 7 "System Integration & Quality Validation" (User Story 5 until 23 November 2026): defects
found during integration testing are recorded here and retested after the fix. The defects of this
sprint come from the design and quality audit of 27 Oct 2026 (its issue numbers are given as
"audit #N") and from the new tests.

## How a defect is handled

1. **Record** it below: ID, where, steps, expected and actual result, severity.
2. **Write a test that shows it** before touching the code, and run it: it must fail.
   What a test can not see (a phone screen, browser storage) gets a manual check with numbers.
3. **Fix** it and run the test again: it must pass.
4. **Run every test** (regression): nothing that worked before may break.
5. **Retest by hand** in a browser on a copy of the site and write down the result.

Severity: **P0** critical, blocks publishing · **P1** high · **P2** medium · **P3** low.

## Summary

| ID | Defect | Where | Severity | Status | Proof of the fix |
|---|---|---|---|---|---|
| D-01 | The text of a request is lost when the sign-in runs out | Request form | P1 | Fixed, retested | Manual retest, 4 Nov |
| D-02 | Keyboard focus can not be seen on the top bar | Every page | P1 | Fixed, retested | `test_d02_*`, manual retest |
| D-03 | On a phone the menu fills the first screen | Every page | P1 | Fixed, retested | Manual retest at 360 px |
| D-04 | The request page shows the ID search above the request | Request page | P1 | Fixed, retested | Manual retest at 360 px |
| D-05 | The dashboard downloads the whole queue every 20 seconds | Dashboard | P1 | Fixed, retested | `test_d05_*`, manual retest |
| D-06 | Requests older than the newest 1000 disappear from the queue | Dashboard, server | P1 | Fixed, retested | `test_d06_*` |
| D-07 | Demo mode is on by default, also on a published site | Settings | P0 | Fixed, retested | `test_d07_*` |
| D-08 | Field borders and menu text are too pale; small fields on phones | Every page | P2 | Fixed, retested | `test_d08_*` (2), manual retest |
| D-09 | The FAQ editor stays empty for every staff member (found 7 Nov) | FAQ editor | P1 | Fixed, retested | `test_d09_*`, manual retest |
| D-10 | The same place is linked twice on a screen (found 17 Nov) | Student pages, top bar | P2 | Fixed, retested | `test_d10_*`, manual retest |
| D-11 | The top bar is two lines on a 360 px phone again (second audit, R1) | Every page, phones | P1 | Fixed, retested | Manual retest at 360 px |
| D-12 | The form of a student is pushed 64 px to the right on wide screens | Home page | P3 | Fixed, retested | Manual retest at 1920 px |
| D-13 | The FAQ search misses "не могу войти в портал" (second audit, N2) | FAQ search | P2 | Fixed, retested | `test_the_topic_of_the_text_finds_the_right_answer` |
| D-14 | A deadline can fall at night (second audit, N4) | Deadlines | P2 | Fixed, retested | `tests/test_working_days.py` (13 tests) |
| D-15 | A fire alarm or plain "smoke" in English got the priority Low (found 6 Dec) | AI urgency rules | P1 | Fixed, retested | `test_d15_*` (9 cases) |
| D-16 | On Vercel every API request fails: the server writes into a read-only folder (found 8 Dec) | Start-up, settings | P0 | Fixed; retested on Vercel together with D-17 | `test_d16_*` (2) |
| D-17 | On Vercel the server still stops at start: it looks for `public/`, which Vercel keeps on its CDN (found 8 Dec, D-16 retest) | Start-up | P0 | Fixed, retested on Vercel | `test_d17_*` (1) |
| D-18 | In a conversation the message of the other side appears only after up to 20 seconds (found 9 Dec) | Request page, dashboard | P1 | Fixed, retested on a copy; on Vercel after publishing | 2 tests (see D-18), manual retest with times |

Regression run after the fixes, 4 Nov 2026: **220 tests passed** (201 earlier tests and 19 new ones), 49 s.
After D-09, 7 Nov 2026: **286 tests passed**. After D-10, 17 Nov 2026: **290 tests passed**. After D-11–D-14, 17 Nov 2026: **293 tests passed**. After D-15 and the acceptance tests in Gherkin,
6 Dec 2026: **361 tests passed**. After D-16, 8 Dec 2026: **363 tests passed**; after D-17, the same day: **364 tests passed**.

## Defects

### D-01 The text of a request is lost when the sign-in runs out (audit #2, P1)

- **Steps:** sign in as a student → type a subject and a description → the sign-in ends (after
  8 hours, or the student signs out in another tab) → press "Send Request".
- **Expected:** after signing in again the text is still in the form.
- **Actual before the fix:** the page goes to the sign-in page and comes back with an empty form.
- **Fix:** `public/app.js` keeps the text in this browser tab (sessionStorage) while the student
  types and puts it back after the sign-in, only for the same student. It is forgotten after
  sending, after "Clear the form" and on "Log out" (`public/common.js`).
- **Retest, 4 Nov 2026** (copy of the site, 360 px): typed a request, ended the sign-in on the
  server, pressed Send → sign-in page → signed in → the subject and the description were back
  (91 / 4000 characters) → sent as HD-4BMNG-2T2VF; the kept text was removed. **Pass.**

### D-02 Keyboard focus can not be seen on the top bar (audit #4, P1)

- **Steps:** open any page and press Tab to move through the top bar.
- **Expected:** the focused item has a visible frame (WCAG 2.4.7, at least 3:1 to its background).
- **Actual before the fix:** a see-through purple frame: about 1:1 on the top bar, 2.14:1 on white.
- **Fix:** `public/styles.css`: `--focus` #6d35e8 (6.3:1 on white); on the top bar a white 2 px
  frame with a dark 4 px edge (5.4:1 and more).
- **Test:** `tests/test_accessibility.py::test_d02_keyboard_focus_is_visible_on_white_and_on_the_top_bar`
  failed before the fix (`--focus is not defined in styles.css`) and passes now.
- **Retest:** Tab on the admin's top bar: the white frame around "Analytics" is clearly seen. **Pass.**

### D-03 On a phone the menu fills the first screen (audit #3, P1)

- **Steps:** open the request form on a 360 px wide phone, signed in.
- **Expected:** the form starts on the first screen.
- **Actual before the fix:** the top bar was 168 px high for a student and 254 px for the admin;
  the first field of the form started at 419–460 px.
- **Fix:** below 760 px the menu folds under a "☰ Menu" button (`public/common.js`,
  `public/styles.css`); its items are 44 px high; Escape closes it.
- **Retest, 360 px:** top bar 58 px, first field at 348 px, the whole form is on the first screen;
  the open menu has 6 items of 44 px and `aria-expanded="true"`. **Pass.**

### D-04 The request page shows the ID search above the request (audit #5, P1)

- **Steps:** after sending a request press "Track request" (or open it from "My requests").
- **Expected:** the request is the first thing on the page.
- **Actual before the fix:** the search form came first; on a phone the request started at 557 px.
- **Fix:** `public/track.js` hides the search when the ID is in the address and shows it again
  only when that ID is not found.
- **Retest, 360 px:** the request starts at 155 px, no search above it. **Pass.**

### D-05 The dashboard downloads the whole queue every 20 seconds (audit #6, P1)

- **Steps:** sign in as the admin and open the dashboard.
- **Expected:** the page stays light however many requests there are.
- **Actual before the fix:** with 250 requests every refresh downloaded 289 KB; the page had
  10,613 elements, 756 menus and was 84,709 px high.
- **Fix:** `app/desk_queue.py` filters, orders and counts on the server;
  `GET /api/department/requests` answers one page of 25 (`status`, `order`, `priority`, `owner`,
  `department`, `q`, `page`); the dashboard asks for pages: "← Previous · Page 1 of 11 · Next →".
- **Test:** `tests/test_queue.py::test_d05_the_queue_comes_in_pages_of_25` failed before the fix
  (`KeyError: 'total'`: the server sent every request, without pages) and passes now.
- **Retest** (admin, 252 requests, "All requests"): 32.2 KB per refresh, 1,141 elements, 81 menus,
  page 9,625 px high; page 2 shows 25 other requests. **Pass.**

### D-06 Requests older than the newest 1000 disappear from the queue (audit #7, P1)

- **Found by** reading the code (`LIMIT 1000`), shown by a test.
- **Steps:** a department has one old open request and 1000 newer requests.
- **Expected:** the old open request is in the queue and in its numbers.
- **Actual before the fix:** the server read only the newest 1000 requests: the open request
  disappeared from the queue and the numbers counted 1000 instead of 1001.
- **Fix:** the queue reads every request of the department (`app/desk_queue.py`).
- **Test:** `tests/test_queue.py::test_d06_old_open_requests_are_not_cut_off_after_1000` failed
  before the fix (the queue held the 1000 newer requests, not the open one) and passes now.

### D-07 Demo mode is on by default, also on a published site (audit #1, P0)

- **Steps:** start the site with a public `BASE_URL` and no `DEMO_MODE` line in `.env`.
- **Expected:** no demo accounts and no password-reset link on the page.
- **Actual before the fix:** `DEMO_MODE` was on by default: the sign-in pages showed the demo
  passwords, and while email was not set up "Forgot password?" put the reset link on the page.
- **Fix:** `app/config.py`: without the line, demo mode is on only while `BASE_URL` is this
  computer (localhost, 127.0.0.1, ::1). `.env.example` no longer turns it on.
- **Test:** `tests/test_setup.py::test_d07_demo_mode_is_on_by_itself_only_on_this_computer` failed
  before the fix (`'True' == 'False'` for https://helpdesk.sdu.edu.kz) and passes now. A look-alike
  address such as http://localhost.example.com also keeps demo mode off.

### D-08 Field borders and menu text are too pale; small fields on phones (audit #10, #11, #12, P2)

- **Actual before the fix:** field borders 1.59:1 to white (WCAG 1.4.11 needs 3:1); white menu
  text 3.93:1 on the blue end of the top bar (4.5:1 needed); 14 px fields make an iPhone zoom in.
- **Fix:** `--field-border` #857ea0 (3.8:1), `--nav-backing` under the menu text (7.6:1 and
  more), 16 px fields below 760 px.
- **Tests:** `tests/test_accessibility.py::test_d08_field_borders_and_menu_buttons_can_be_seen` and
  `::test_d08_fields_use_16px_on_phones` failed before the fix and pass now.
- **Retest, 360 px:** field border rgb(133, 126, 160), field text 16 px. **Pass.**

### D-09 The FAQ editor stays empty for every staff member (found by the team on 7 November, P1)

- **Steps:** sign in as the admin or as a department and open FAQ (`/faq-admin.html`).
- **Expected:** the staff menu, the lists of categories and languages, the answers.
- **Actual before the fix:** only the empty form: no menu, empty "Category" and "Language", no
  answers. Since 4 November `public/common.js` declares `DRAFT_KEY` (the kept text of the request
  form, defect D-01) and `public/faq-admin.js` declared its own `DRAFT_KEY`. The scripts of a page
  share their names, so the browser refused to run the whole second script. No test loaded the
  scripts of a page together, so the tests did not see it.
- **Fix:** `public/faq-admin.js` calls its key `FAQ_DRAFT_KEY`.
- **Test:** `tests/test_pages.py::test_d09_the_scripts_of_a_page_never_declare_the_same_name_twice`
  reads the scripts of every page in their order and fails on a name declared twice. It failed
  before the fix (`faq-admin.html: DRAFT_KEY in common.js and faq-admin.js`) and passes now.
- **Retest, 7 November, admin account:** menu, 6 categories, 3 languages and the answers are
  there, no errors in the console. **Pass.**

### D-10 The same place is linked twice on a screen (found by the team on 17 November, P2)

- **Steps:** open the home page and the sign-in page as a guest; sign in as a student and open
  the form, My requests, a request, the account and the page after sending.
- **Expected:** every place of the site is linked once on a screen.
- **Actual before the fix:** a guest saw "Sign in" in the top bar and in the card, "FAQ" in the top
  bar and "All answers" under the frequent questions, "For staff" in the top bar and at the bottom
  of the page; the sign-in page had the FAQ and the staff sign-in twice. A signed-in student had
  "My requests" and "FAQ" in the top bar and again under the form, on My requests, on the request
  page and in the account; the page after sending had "My requests" and "Submit another request".
  The test found 7 such places in the HTML files; the top bars, drawn by `public/common.js`, were
  counted by hand.
- **Fix:** the top bar of a guest keeps only "For staff" (on the staff sign-in page "For students")
  and the language; signing in and the FAQ are on the page ("Open the FAQ page" under the frequent
  questions). The links and buttons under the cards that repeated the menu were removed
  (`public/index.html`, `student-login.html`, `department-login.html`, `my-requests.html`,
  `student-account.html`, `submitted.html`, `track.html`, `lang/ru.js`, `lang/kk.js`).
- **Menu on the left (asked by the team at the same time):** signed in, a student or a staff member
  has the sections in a column at the left edge (`sideNav` in `public/common.js`, `public/styles.css`):
  64 px of icons that slides out to 248 px with the names while the mouse is over it or the keyboard
  is in it. The admin pages are a group "Administration"; the account and "Log out" are at the
  bottom. On a phone or a tablet the menu opens from "☰ Menu" over the page; this replaces the
  folded top bar of D-03. Escape or a tap beside it closes it.
- **Test:** `tests/test_pages.py::test_d10_a_page_does_not_repeat_the_menu` failed before the fix
  (7 places) and passes now. It first missed the "＋ New request" button on My requests, because it
  did not count links to "/"; on the pages of a signed-in student "/" is "New request" of the menu,
  so the test counts it there now, and the button was removed too.
- **Retest, 17 November, on a copy of the site:** guest home and sign-in page: top bar "For staff"
  and the language, one link to the FAQ. Students David Brown and Polina Orlova: menu 64 px, 248 px
  under the mouse, the current section marked, no links under the cards, "Log out" works. Admin:
  8 sections with the group "Administration"; all 9 staff pages open with their section marked, no
  errors in the console. Keyboard: Tab reaches the menu after the language menu and opens it.
  Phone, 375 px: the page has the whole width, the top bar is 58 px, "☰ Menu" opens the menu under
  it, Escape and a tap beside it close it; the top bar of a guest has two lines (88 px in Russian),
  "For staff" and the language together on the right. **Pass.**

### D-11 The top bar is two lines on a 360 px phone again (second audit R1, P1)

- **Steps:** open any page on a 360 px wide phone, as a guest or signed in.
- **Expected:** the top bar is one line, at most 64 px (D-03).
- **Actual before the fix:** 104 px signed in ("☰ Menu" and the name of the site on the first
  line, the language menu on the second), 88 px for a guest; the first field of the form at
  468 px. The menu on the left of D-10 replaced the folded top bar of D-03, and the three items
  left in the top bar did not fit into 360 px. At 375 px they did, so the D-10 retest missed it.
- **Fix:** below 400 px the top bar does not wrap; the words of "☰ Menu", "For staff" and
  "For students" are kept for screen readers only, the icons stay (`public/styles.css`,
  `public/common.js`, `404.html`, `department-login.html`).
- **Retest, 17 November, 360 px:** top bar 58 px for a guest (Russian and Kazakh), a student and
  the admin; the first field of the form at 422 px; the first request of the queue at 583 px. **Pass.**

### D-12 The form of a student is pushed 64 px to the right on wide screens (found 17 November, P3)

- **Steps:** sign in as a student and open the home page at 1920 px.
- **Expected:** the form and the open requests side by side, in the middle.
- **Actual before the fix:** the two-column grid had 64 px on its left. The class `with-side` of
  the menu on the left (D-10) was already the class of that grid. The form card also stayed
  480 px wide in its 560 px column.
- **Fix:** the menu uses its own class `has-side-nav`; the form fills its column.
- **Retest, 1920 px:** grid padding 0, form 560 px, 20 px to the open requests. **Pass.**

### D-13 The FAQ search misses "не могу войти в портал" (second audit N2, P2)

- **Steps:** as a guest, type "не могу войти в портал" into the search of the home page.
- **Expected:** "Я забыл пароль от студенческого портала".
- **Actual before the fix:** nothing (score 0.09, threshold 0.12). "Не могу войти в студенческий
  портал" showed "Я потерял студенческий билет" first: the search compared words only.
- **Fix:** answers of the category the AI sees in the text get up to twice the weight
  (`CATEGORY_BOOST` in `app/faq.py`); the threshold is 0.14 (`app/config.py`).
- **Test:** `tests/test_faq.py::test_the_topic_of_the_text_finds_the_right_answer`, 7 phrasings:
  2 of 7 before the fix, 7 of 7 now. On the 30 check questions 27 of 30 (the test asks for 27).
- **Retest:** the search of the home page shows the password answer. **Pass.**

### D-14 A deadline can fall at night (second audit N4, P2)

- **Steps:** send a request on Tuesday at 01:08.
- **Expected:** a deadline in working hours.
- **Actual before the fix:** "by 18 Nov, 01:08": deadlines counted whole working days, 24 hours each.
- **Fix:** the clock runs only in the working hours (`WORK_HOURS`, 9:00–18:00) of the working
  days. The time to answer is 4 working hours, then 1, 3 and 5 working days (`app/config.py`,
  `app/workflow.py`). The pages show it as working days or hours, with "Only working time counts:
  9:00–18:00" next to the date.
- **Test:** `tests/test_working_days.py` (13 tests, rewritten). `test_a_request_sent_at_night_starts_to_count_at_nine`
  gives Tuesday 18:00, where the old code gave the 01:08 above; another test checks every hour
  of a week for every priority.
- **Retest:** a request sent on Tuesday at 01:50 with 3 working days is due "by 19 Nov, 18:00",
  with the note. **Pass.**

### D-15 A fire alarm and plain "smoke" were not urgent (found 6 December 2026, P1)

- **Steps:** send "The fire alarm is ringing and there is smoke on the third floor of the dormitory".
- **Expected:** the priority Urgent with the reason "safety risk", and the urgent workflow.
- **Actual before the fix:** the priority Low and the standard workflow. The English rules knew
  "on fire" and "smoke is coming", but not "fire alarm" or "there is smoke"; the Russian ones knew
  only "идёт дым", the Kazakh ones only "түтін шығ...". Found while writing the acceptance test of
  US2-2 (urgency detection).
- **Fix:** `app/ai/priority_rules.py`: "fire alarm", "there is smoke", "full of smoke", "smells of
  smoke", "smoky"; Russian "дым" as a word and "задымл..."; Kazakh "түтін" as a word. Complaints about
  smoking stay as they were: "My roommate smokes", "Сосед курит", "темекі түтіні" (cigarette smoke).
- **Test:** `tests/test_ai.py::test_d15_a_fire_alarm_and_smoke_are_urgent` (8 texts in three
  languages) and `test_d15_the_whole_request_follows_the_urgent_workflow`: 7 of the texts and the
  workflow test failed before the fix (the Kazakh "Өрт дабылы" was already found), all pass now.
- **Retest, 6 December 2026:** the whole suite, 361 tests, passed; the acceptance scenario US2-2
  uses the same text. **Pass.**

### D-16 On Vercel every API request fails (found on the published site on 8 December 2026, P0)

- **Steps:** publish the project from GitHub on Vercel and open https://helping-desk-2.vercel.app.
- **Expected:** step 2 of "How it works" shows the department and the deadline chosen by the AI,
  the FAQ search answers, the sign-in pages work.
- **Actual before the fix:** the pages opened (Vercel serves `public/` by itself), but every
  `/api/...` request answered 500 `FUNCTION_INVOCATION_FAILED` after about 6 seconds, so nothing
  behind the pages worked. On Vercel the project folder is read-only, and at start-up the server
  wrote its session key (`data/.session_secret`) and then its database (`data/helpdesk.sqlite3`)
  into it. A read-only copy of the project failed the same way on this computer
  (`PermissionError: data/.session_secret`; with the key given, `unable to open database file`).
- **Fix:** `app/config.py`: with `VERCEL=1` (Vercel sets it), and also whenever the project folder
  can not be written, the data folder is the temporary folder
  (`/tmp/helping-desk`), `BASE_URL` is the address Vercel gives, demo mode stays off without
  `DEMO_MODE=true` (as D-07 requires), and a file in a conversation may be at most 4 MB (Vercel
  takes requests of at most 4.5 MB). `app/main.py` and `scripts/seed_demo.py`: in demo mode a
  database without requests gets the demo data on the first request (`SEED_DEMO_DATA`, on by
  default on Vercel). Data on Vercel lives only until Vercel starts the server again.
- **Test:** `tests/test_vercel.py::test_d16_the_site_starts_from_a_read_only_folder_and_adds_the_demo_data`
  (a read-only copy of the project with `VERCEL=1` starts, gets the 36 example FAQ answers and the
  demo requests, a demo student signs in and sends a request, nothing is written into the project)
  and `test_d16_on_vercel_the_data_goes_to_the_temporary_folder`: both failed before the fix
  (`PermissionError` on `data/.session_secret`; no `SEED_DEMO_DATA` setting) and pass now.
- **Retest on Vercel, 8 Dec:** the new version (commit `c38fdaa`) was published, yet every
  `/api/...` request still answered `FUNCTION_INVOCATION_FAILED`: the server stopped at start for a
  second reason, D-17. **Fail** on Vercel; the D-16 tests pass. After the D-17 fix (commit
  `c9ed718`) the site works on Vercel, see D-17. **Pass.**

### D-17 On Vercel the server still stops at start (found in the D-16 retest on 8 December 2026, P0)

- **Steps:** publish the version with the D-16 fix (commit `c38fdaa`) on Vercel and open
  https://helping-desk-2.vercel.app.
- **Expected:** as in D-16: `/api/...` answers, the FAQ search and step 2 of "How it works" work.
- **Actual before the fix:** Vercel reported the deployment as completed, but every `/api/...`
  request still answered 500 `FUNCTION_INVOCATION_FAILED` after about 6 seconds. The same commit,
  unpacked from git into a read-only folder with Vercel's settings, starts on this computer and
  answers the FAQ. It fails in exactly this way only when the `public/` folder is missing
  (`RuntimeError: Directory '.../public' does not exist`, from `app.mount("/", Pages(...))`), and
  Vercel's FastAPI documentation says not to mount `public/`: Vercel sends those files from its own
  CDN. Vercel's error log was not read: the cause was found by reproducing the failure, and the
  retest on Vercel confirmed it.
- **Fix:** `app/main.py`: the pages of `public/` are mounted only when the folder is there, and
  `/favicon.ico` answers 404 instead of failing without it. On Vercel the pages still come from
  Vercel's CDN. Also a new file `.python-version` (`3.14`): Vercel uses Python 3.12 unless told
  otherwise, while the project is built and tested on Python 3.14.
- **Test:** `tests/test_vercel.py::test_d17_the_server_starts_without_the_public_folder` (a
  read-only copy without `public/` and with `VERCEL=1` starts; `/api/config` and `/api/faq` answer
  200, `/favicon.ico` and `/` answer 404): failed before the fix with that `RuntimeError`, passes
  now.
- **Retest on Vercel, 8 Dec:** commit `c9ed718` published. `/api/config` and `/api/faq` answer 200
  (demo mode on, the 36 example FAQ answers in three languages); step 2 of "How it works" shows
  the IT department and 1 working day; the FAQ search on the home page finds the dormitory
  answers; the student sign-in page shows the demo students; `/favicon.ico` answers 404, as the
  fix intends (the pages use `/favicon.svg` from Vercel's CDN). **Pass.**

### D-18 The message of the other side appears only after up to 20 seconds (found on the published site on 9 December 2026, P1)

- **Steps:** a student opens a request on the request page; a staff member of its department opens
  the conversation of the same request on the dashboard. One side sends a message.
- **Expected:** the other side sees it within a few seconds without reloading the page, also while
  writing an answer.
- **Actual before the fix:** reported by the team on https://helping-desk-2.vercel.app: the answer
  of the other side takes long, it does not come at once. The server was not the cause: the
  published site answered in about 0.5 s (measured from outside, without signing in). The cause
  was in the pages (read in the code): both asked the server for news only every 20 seconds
  (`REFRESH_SECONDS = 20` in `public/track.js` and `public/dashboard.js`), so a message waited
  10 seconds on average and up to 20; while the cursor stood in an answer field, the page did not
  refresh at all; the dashboard looked into an open conversation only when the queue had changed.
  A quicker refresh alone would have brought two more problems: every refresh of the request page
  wrote the "seen" mark into the database, and every refresh counted against the limit for
  guessing tracking codes (60 a minute per address), which students behind the one address of the
  university's Wi-Fi would reach together.
- **Fix:** `public/common.js` `keepFresh()`: while a conversation is open and somebody uses the
  page, it asks for news every 3 seconds; after 10 minutes without a click or a key, every 20
  seconds; a hidden tab asks nothing and asks at once when it is shown again or its window comes
  to the front. While somebody writes, only the list of messages is drawn again (`keepInPlace()`):
  the text, the cursor and the place on the screen stay. An answer of the server that comes after
  a newer one is ignored. `app/students.py` `mark_seen()` writes only when a new answer came;
  `app/security.py` and `app/routes_public.py`: only codes that opened nothing count as guessing,
  as with wrong passwords.
- **Test:** `tests/test_api.py::test_only_codes_that_open_nothing_count_as_guessing` and
  `tests/test_unread.py::test_asking_for_news_writes_only_a_new_answer_as_seen`. Both were written
  after the fix and then run on a copy with the server code from before it: they failed there
  (a valid code got 429 after 60 refreshes; 3 refreshes without news wrote the mark 3 times) and
  pass now. The timing inside the pages has no automatic test: see the retest.
- **Retest on a copy, 9 Dec:** a copy of the site with demo data and its database in the local
  Turso stand-in (`tests/turso_server.py`, each database request 3 ms late), a student and a
  dormitory staff member in two browser tabs. A student message appeared on the dashboard 2.95 s
  after sending; an answer of the desk appeared on the request page 1.46 s after sending. With
  half-written answers on both sides (cursor in the field), the new messages appeared and the
  text, the cursor and its position stayed. A hidden tab sent 0 requests in 8 s and asked 1 ms
  after it was shown again; after 10 minutes without use, 0 requests in 12 s and one 2 ms after a
  click. No errors in the browser console. **Pass.** On Vercel: to be retested after publishing.

## Mistakes found in the new tests themselves

The first run of the end-to-end test failed twice for reasons in the test, not in the site:
the student's history says "IT started working on it", not the status name; and a subject
"A question" made the AI 61% sure, so that request skipped the manual check. The test was
corrected; the site was not changed. After that all 6 end-to-end runs passed on the site as it
was, before any fix: the integrated flow itself had no defect.

## Still open

The other issues of the audit are planned for later stages and are not defects of this sprint.
Seen again during the retest: the admin's top bar is still 3 rows high at 1280 px (audit #13,
stage 2, task 2.4). Done since: one row from 7 November (the "Administration" menu); since
17 November the sections are in the menu on the left (D-10).

## Template for a new defect

```
### D-19 <what goes wrong, in a few words> (<where it was found>, P0–P3)

- **Steps:** ...
- **Expected:** ...
- **Actual before the fix:** ...
- **Fix:** <files and what changed>
- **Test:** <test name>: failed before the fix, passes now.
- **Retest, <date>:** ... **Pass / Fail.**
```
