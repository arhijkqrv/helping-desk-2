# Helping Desk — AI Student Request Routing and Support System

**Helping Desk** is a support website for university students. A student writes a request in
Kazakh, Russian or English, and an AI model works out the **category, the urgency and the
department** that should answer it, and sets a **response deadline**. The department answers
right in the request; the student follows its status, replies and rates the answer. Common
questions are covered by the FAQ: a similar answer appears before the request is even sent.

The site works without internet access and without paid APIs: the AI model is our own and runs
right on the site's server. The interface is in three languages too.

A course project by a team of five: seven user stories, seven sprints (September–December 2026).

**Live demo:** https://helping-desk-2.vercel.app — its data is kept in a free
[Turso](https://turso.tech) cloud database, so requests, accounts and files survive restarts of
the server ([setup](docs/guide.md#база-turso-данные-не-пропадают), in Russian).

<table>
  <tr>
    <td valign="top"><img src="docs/screenshots/request-form-faq.jpg" width="360" alt="Student request form with similar FAQ answers"><br><sub>A student writes a request; similar FAQ answers appear under the form</sub></td>
    <td valign="top"><img src="docs/screenshots/staff-queue.jpg" width="360" alt="Department queue with the AI's decision"><br><sub>Department queue: category, urgency and deadline from the AI</sub></td>
  </tr>
  <tr>
    <td valign="top"><img src="docs/screenshots/conversation.jpg" width="360" alt="A staff member's conversation with a student"><br><sub>Conversation with the student right in the request</sub></td>
    <td valign="top"><img src="docs/screenshots/analytics.jpg" width="360" alt="Analytics page"><br><sub>Analytics: deadlines, response speed, student ratings</sub></td>
  </tr>
</table>

## Why it is needed

A student does not always know where to take a problem: the dean's office, accounting, the
dormitory or IT. A message can go to the wrong place, and the student does not know whether
anyone has read it or when to expect an answer. It is hard for a department to see at once which
requests are urgent, and for an administrator to see how many requests come in and where they
get stuck.

Helping Desk collects all requests in one place. The AI sends each request to the right
department straight away, every request has a status and a response deadline, and simple
questions are settled by FAQ answers without a staff member.

## How it works

```mermaid
flowchart LR
    A["Student writes<br>a request"] --> B{"Did a similar<br>FAQ answer help?"}
    B -->|yes| Z["No request<br>needed"]
    B -->|no| C["AI: language, category,<br>urgency"]
    C -->|sure| D["Department and<br>response deadline"]
    C -->|not sure| M["A staff member<br>reads it first"]
    M --> D
    D --> E["Conversation<br>with the department"]
    E --> F["Answer rating<br>and analytics"]
```

1. The **student** signs in with a university email and writes a subject and a description.
   While they type, similar FAQ answers appear under the form; if one helps, no request is
   needed.
2. The **AI** detects the language, the category and the urgency. If the model is less than 60%
   sure, a staff member reads the request first and chooses the department. Meaningless text
   (for example, `ngkjekjjgdlknfgdkf`) goes back to the student before it is sent.
3. **Routing.** Following the rules the admin sets, the request goes to a department and gets a
   response deadline. Only working hours count: Urgent — 4 working hours, High — 1 working day,
   Medium — 3, Low — 5.
4. The **department** answers in the request with its own text or a ready-made answer, and can
   attach a file or ask the student a question; the deadline then stops until the student
   replies.
5. The **student** sees the answer on the request page (and gets an email if mail is set up),
   replies, rates the answer from 1 to 5 or reopens the request.
6. **Analytics** shows the number of requests, deadlines, response speed, student ratings, the
   AI's quality and how much the FAQ helps.

## Who uses what

| Role | What they do on the site |
|---|---|
| **Student** | writes requests (a file can be attached), sees similar FAQ answers, gets an ID and a response deadline, follows the status in **My requests**, talks to the department, rates the answer |
| **Department staff** | work through their department's queue: see the AI's decision and the deadline, take a request, answer, ask the student a question, leave internal notes, move a request to another department, keep the FAQ answers up to date, view analytics |
| **Admin** | sees all departments, sets the routing rules, manages staff and student accounts, views analytics and exports it to CSV, checks the model's quality |

## How accurate the AI is

The model was tested on requests it had not seen during training. Picking a category at random
would be right 17% of the time.

| What was tested | Result |
|---|---|
| Category: 335 real student questions from a survey | 70% correct |
| Category: 108 requests written by hand for testing | 72% correct |
| Urgent requests that were marked Urgent | 75% |
| Language of the request | 100% |
| FAQ: the right answer for test questions | 34 of 37 |

The FAQ test questions were written together with the example answers, so the result on real
questions will be lower. Where the model goes wrong and how everything was counted is in the
[guide](docs/guide.md#ai-часть-данные-обучение-качество) (in Russian).

## Team: who did what

Five people worked on the project. Each user story had its own owner, as recorded in the team's
user stories file. The table lists what went into each story.

| Sprint | User story | Owner | What was done |
|:---:|---|---|---|
| 1 | Submit Student Request | **Amir Khanbibi** | student sign-up and sign-in with a university email and email confirmation; the request form: subject, description, additional details, buttons for common requests; checks of required fields that highlight the empty one; a unique ID and a confirmation; the **My requests** list |
| 2 | AI Classify and Prioritize Request | **Usmanov Kairat** | language detection; the category model (TF-IDF and logistic regression); urgency: a second model plus rules (safety threats, a fire alarm, hard deadlines); a confidence threshold; training on real student questions from a survey with personal data removed; a fair test on data the model never saw; an "are these real words?" check |
| 3 | Route Request to Responsible Unit | **Rakymzhanov Niyazvbek** | "category → department" rules that the admin changes on the Routing page; a manual review department when there is no rule or the model is unsure; workflows: standard, urgent, manual review, unclear text; an email to the department about a new request; the response deadline in working hours; staff take a request, pass it to a colleague or move it to another department; escalation of overdue requests |
| 4 | Track Request Status and Analyze Requests | **Iskak Tomiris** | the statuses New → In Progress → Waiting for student → Resolved and the history of changes; the request page for the student; a student sees only their own requests; the department queue with counters, filters and search; analytics by day, category, department and status: response speed, the share answered on time, ratings, the AI's quality; CSV export |
| 5 | Self-Service FAQ and Answer Suggestions | **Kursakpaev Arkhat** | the FAQ page by department with search; up to three similar answers under the form while the student types; if an answer helps, no request is created and analytics counts it; the FAQ editor (a department keeps its own answers, the admin all of them); an answer from a conversation can be saved as an FAQ answer; the search also uses the topic the AI detects; machine translation of answers into the other two languages (Tilmash) |
| 6 | Two-Way Communication and Student Feedback | **Amir Khanbibi** | department replies in the request and ready-made answers (templates); internal notes the student does not see; the Waiting for student status: the deadline stops until the student replies; PNG, JPG and PDF files up to 5 MB; the **New answer** label and emails to the student; a rating from 1 to 5 and reopening within 7 days; a reminder and automatic closing if the student goes quiet |
| 7 | System Integration & Quality Validation | **Amir Khanbibi** | end-to-end tests of a request's path from the form to analytics; the defect log D-01–D-18: every defect has a test that failed before the fix; the **System check** page for the defense; the QA scenarios from the user stories file as Gherkin acceptance tests (25 scenarios); 376 automated tests in total |

**Shared by all stories:** the interface in three languages, with the Kazakh text checked against
the emle.kz dictionary; personal staff accounts and the admin role; password reset and Google
sign-in; security and the removal of personal data after a set time; two interface audits and the
fixes after them (phone screens, keyboard use, contrast); interface mockups in Figma and the
project documentation.

## How to run it

You need 64-bit Python 3.11–3.14: https://www.python.org/downloads/ (on Windows, tick
**Add python.exe to PATH** during installation). The project was built and tested with
Python 3.14 on macOS.

1. Open the project folder in VS Code: **File → Open Folder**. Open the folder that contains
   `run.py` and `requirements.txt`.
2. Open a terminal: **Terminal → New Terminal**.
3. Run the commands one at a time.

**Windows**

```bash
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m scripts.seed_demo --reset
.venv\Scripts\python run.py
```

**macOS / Linux**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m scripts.seed_demo --reset
.venv/bin/python run.py
```

4. Open http://localhost:3000 in a browser. To stop the server, press `Ctrl+C` in the terminal.

The first three commands are needed only once: the installation (a few minutes) and the demo
data — requests and example FAQ answers. After that, the last command alone starts the site.
The very first start can take up to a minute: wait for the line
`Uvicorn running on http://127.0.0.1:3000` in the terminal.

While demo mode is on (on your own computer it is on by itself), the sign-in pages show demo
accounts: click a person and the form fills in.

- **students** (the **Sign in** button on the home page): three demo students, one per language;
  each already has several requests in **My requests**;
- **staff** (the **For staff** button at the top): two people in each department and one admin.
  The admin sees all departments and the notification log, and manages accounts.

If something goes wrong:

- **`python` is not found (Windows)**: type `py` instead of `python`, or reinstall Python with
  **Add python.exe to PATH** ticked and restart VS Code.
- **Port 3000 is taken**: create a file named `.env` next to `run.py` with the line `PORT=3001`
  and open http://localhost:3001.
- **scikit-learn does not install** (for example, "No matching distribution found"): the Python
  is 32-bit or not version 3.11–3.14. Install 64-bit Python 3.11–3.14.

The repository does not include the database and the files from conversations (`data/`: they
hold personal data) or the translation model (`models/`, 1.4 GB). The site creates the database
by itself on the first start. Without the translation model everything works except the
**Translate** button; how to install it is in the
[guide](docs/guide.md#машинный-перевод-ответов-tilmash). Mail, Google sign-in and the other
`.env` settings are in the guide too, in the section
[«Настройка» (configuration)](docs/guide.md#настройка).

## Technologies

| Part | Built with |
|---|---|
| Server | Python 3.11–3.14, FastAPI, Uvicorn |
| Database | SQLite; on Vercel, Turso (an SQLite-compatible cloud database) |
| AI | scikit-learn: TF-IDF and logistic regression, our own urgency rules |
| Pages | HTML, CSS and JavaScript, no frameworks |
| FAQ translation (optional) | Tilmash, a model by ISSAI (Nazarbayev University) |
| Tests | pytest and Gherkin scenarios: 376 automated tests |

## Project structure

```
run.py      starts the server
app/        the server: API, request handling, AI (app/ai), routing, email, database
ml/         AI data and model training, the quality report (ml/model/metrics.json)
public/     site pages and interface translations (public/lang)
scripts/    demo data, example FAQ answers, translation model setup
tests/      automated tests; the user story QA scenarios are in tests/acceptance
docs/       guide, changelog, defect log, screenshots
```

## Documents

- [Detailed guide](docs/guide.md) (in Russian): every page of the site, languages, a request's
  path, accounts and passwords, the FAQ and translation, the AI and its quality, `.env` settings,
  mail and Google sign-in, the defense demo, tests, limitations.
- [Changelog](docs/changelog.md) (in Russian): changes by date.
- [Defect log](docs/defect-log.md): what was found, how it was fixed and how it was retested.
- [Acceptance scenarios](tests/acceptance): the QA scenarios of the seven user stories in Gherkin.
