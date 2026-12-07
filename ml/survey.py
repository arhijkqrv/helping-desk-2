"""Real questions of students, taken from the university's survey.

    python -m ml.survey "copy of survey.xlsx"

The survey asked students which questions and confusions they had when they first
entered the university and, if they found one, the solution. Most answers are
numbered lists. This script:

1. splits every answer into single questions (one row per question);
2. pairs a question with the solution of the same number, when there is one;
3. removes email addresses, phone numbers and the names of people;
4. puts every respondent into train / dev / test, so that the questions of one
   person are never split between training and testing;
5. writes ml/data/survey_questions.csv.

The `category` column is filled in by hand, following the rules in LABELING_RULES.
When the script runs again (for example on a newer export of the survey), the
categories that were already filled in are kept.
"""

import csv
import hashlib
import re
import sys
from pathlib import Path

from ml.xlsx import read

OUT_PATH = Path(__file__).parent / "data" / "survey_questions.csv"
FIELDS = ["id", "response", "number", "split", "lang", "survey_group", "text", "answer", "category"]

LABELING_RULES = """
Academic        courses, credits, grades and points, exams and retakes, GPA, schedule, course
                registration, majors and minors, teachers, the English level test, exchange
                programmes, the dean's office
Finance         tuition and other payments, scholarship and stipend, discounts, paid courses
IT              the student portal, accounts and passwords, Wi-Fi and internet, Moodle/LMS, email,
                computers and printers, apps
Student Affairs clubs and events, volunteering, the psychologist, the medical centre, the
                military department, student ID, career centre and Work and Travel, complaints,
                bullying, visas
Accommodation   everything about the dormitory: places, rules, rooms, repairs, laundry, roommates
Other           canteen and food, campus places and directions, transport, ATM, wardrobe, gym and
                sports grounds, library, general facts about the university
"""

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
# "Why X advisor's group ...": a capitalised word right before "advisor" is somebody's name
NAME_BEFORE_ADVISOR = re.compile(r"\b[A-Z][a-z]+(?= advisor)")
# Answers that name teachers or other people (found while reading the survey). They are
# dropped as a whole; the questions stay.
ANSWERS_WITH_NAMES = {"S103-05", "S106-04"}
PHONE = re.compile(r"\+?\d[\d\s()-]{8,}\d")
NUMBERED = re.compile(r"^\s*(\d{1,2})\s*[.)\-:]+\s*(.*)$")
KAZAKH_LETTERS = set("әғқңөұүһіӘҒҚҢӨҰҮҺІ")


# --------------------------------------------------------------- one answer
def private_details_removed(text: str) -> str:
    text = PHONE.sub("[phone]", EMAIL.sub("[email]", text))
    return NAME_BEFORE_ADVISOR.sub("[name]", text)


# Kazakh words that students also type without the Kazakh letters ("калай" for "қалай")
KAZAKH_WORDS = re.compile(r"\b(болады|бола ма|болама|керек|калай|кайда|кайдан|деген|барма|бар ма|жок|кандай|"
                          r"неге|ушин|сабак|сабактар|универде|универге|жатахана|жатакхана|мугалим|мугалымдер)\b",
                          re.IGNORECASE)


CYRILLIC_WORD = re.compile(r"\b[А-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі]{2,}\b")


def language_of(text: str) -> str:
    """Students mix languages ("Withdrawal деген не?"), so:
    kk when Kazakh letters or typical Kazakh words are used; ru when there are at least two
    Russian words; otherwise en when most letters are Latin."""
    if any(letter in KAZAKH_LETTERS for letter in text) or KAZAKH_WORDS.search(text):
        return "kk"
    if len(CYRILLIC_WORD.findall(text)) >= 2:
        return "ru"
    latin = len(re.findall(r"[A-Za-z]", text))
    cyrillic = len(re.findall(r"[А-Яа-яЁё]", text))
    return "en" if latin > cyrillic else "ru"


def survey_group(value: str) -> str:
    """The coarse category the respondent chose: university, dormitory or both."""
    value = value.lower()
    university = any(word in value for word in ("universit", "универс", "portal", "портал", "кафедра"))
    dormitory = any(word in value for word in ("dormitor", "общежит", "жатақхана"))
    both = any(word in value for word in ("both", "екеу", "разные", "and", "және", " и "))
    if (university and dormitory) or both:
        return "both"
    if dormitory:
        return "dormitory"
    if university:
        return "university"
    return "other"


def items(text: str, min_length: int = 8) -> list[tuple[str, str]]:
    """Split an answer into (number, text) items. Unnumbered lines are separate items,
    unless the answer is a numbered list: then they continue the item above. Items shorter
    than min_length characters are dropped (a question needs a few words, a solution may not)."""
    text = text.replace("\r", "\n")
    # "1) ... 2) ... 3) ..." written on one line: put every number on its own line
    if len(re.findall(r"(?:^|\s)\d{1,2}[.)]\s", text)) >= 2:
        text = re.sub(r"\s(\d{1,2})[.)]\s", r"\n\1) ", text)
    lines = [line.strip(" \t•*-–—") for line in text.split("\n")]
    lines = [line for line in lines if line]
    numbered = sum(bool(NUMBERED.match(line)) for line in lines) >= 2
    result: list[list[str]] = []
    for line in lines:
        match = NUMBERED.match(line)
        if match and numbered:
            result.append([match.group(1), match.group(2)])
        elif numbered and result:
            result[-1][1] += " " + line           # the question goes on in the next line
        elif not numbered and line.count("?") >= 2:
            # several questions in one line: "Where is ...? How do I ...?"
            result.extend([str(len(result) + 1), part.strip() + "?"]
                          for part in line.split("?") if part.strip())
        else:
            result.append([str(len(result) + 1), line])
    cleaned = []
    for number, item in result:
        item = " ".join(private_details_removed(item).split())
        if len(item) >= min_length and re.search(r"[^\W\d_]", item):
            cleaned.append((number, item))
    return cleaned


def split_of(response: int) -> str:
    """test 35%, dev 15%, train 50%, decided by a hash of the respondent's number."""
    bucket = int(hashlib.md5(f"survey-{response}".encode()).hexdigest(), 16) % 20
    return "test" if bucket < 7 else "dev" if bucket < 10 else "train"


# ----------------------------------------------------------------- the file
def questions(path: str) -> list[dict]:
    rows = next(iter(read(path).values()))
    result = []
    for response, row in enumerate(rows[1:], start=1):
        row = row + [""] * (4 - len(row))
        asked, solved = items(row[2]), items(row[3], min_length=2)
        solutions = dict(solved) if len(solved) >= 2 else {}
        if not solutions and len(asked) == 1 and len(solved) == 1:
            solutions = {asked[0][0]: solved[0][1]}       # one question, one solution
        for number, text in asked:
            result.append({
                "id": f"S{response:03d}-{int(number):02d}",
                "response": response,
                "number": int(number),
                "split": split_of(response),
                "lang": language_of(text),
                "survey_group": survey_group(row[1]),
                "text": text,
                "answer": solutions.get(number, ""),
                "category": "",
            })
    # the same number twice in one answer (a list that starts again): keep the ids unique
    seen: dict[str, int] = {}
    for item in result:
        seen[item["id"]] = seen.get(item["id"], 0) + 1
        if seen[item["id"]] > 1:
            item["id"] += f"-{seen[item['id']]}"
        if item["id"] in ANSWERS_WITH_NAMES:
            item["answer"] = ""
    return result


def main(path: str) -> None:
    rows = questions(path)
    known = {}
    if OUT_PATH.exists():                    # keep the categories that were filled in by hand
        with OUT_PATH.open(encoding="utf-8", newline="") as handle:
            known = {row["id"]: row["category"] for row in csv.DictReader(handle)}
    for row in rows:
        row["category"] = known.get(row["id"], "")
    with OUT_PATH.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    labelled = sum(bool(row["category"]) for row in rows)
    print(f"Wrote {len(rows)} questions from {len({row['response'] for row in rows})} answers to {OUT_PATH}"
          f" ({labelled} with a category)")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit('Usage: python -m ml.survey "path/to/survey.xlsx"')
    main(sys.argv[1])
