# ADR 0013: Your topics

Date: 2026-12-16 · Status: accepted (asked for by the owner for the open-source release: "remove the seed questions and answers that were highly customized for my needs; add a provision to add their own topics")

## Context
The question bank and topic catalog were files in `config/` and were written around one person's goals. Other people need to practise their own subjects without editing JSON.

## Decision
- The shipped bank is a generic starter set (at least two questions for every question mode). The vendor-specific catalog area was removed.
- On **Your topics** (`/topics`) a user adds a topic (name, kind: technical, leadership or behavioral, optional notes and extra keywords) and writes questions for it: the kind of question (one of the seven question modes), the question, what a strong answer covers (one to eight points), optional common mistakes, difficulty and an optional answer time.
- They are stored in two new tables, `user_topic` and `user_question` (migration 0007), and kept in an in-memory snapshot (`services/user_library.py`) that is rebuilt at startup and after every change. `taxonomy()` and `question_bank()` merge the snapshot with the shipped files, so user topics appear in the labs, the practice setup, interview plans (matched by the topic's name and keywords), Progress and goals with no special cases.
- A user topic sits in an area per kind (`your_technical`, `your_leadership`, `your_behavioral`). A user question becomes an ordinary question: version `1.0.0`, status `draft`, basis `conceptual`, rubric by mode. Its points are both its objectives and its answer key; its mistakes are the key's common errors.
- Questions are never edited once saved, so an earlier answer always keeps the wording it was given. Removing a topic or question archives it: it leaves every list and every new plan but stays readable for earlier answers.
- Everything is typed by the user; no model writes a topic or a question. When a user question is practised, the judges receive it exactly like a shipped one. The topic's notes never leave the computer. "Delete all my data" deletes user topics and questions too.

## Consequences
- Because user answer keys are `draft`, they guide the judges but never cap a score, the same as any unreviewed key.
- Renaming a topic changes the label shown for earlier answers; their comparability key (mode, role level, rubric version, input mode) does not change.
- Not built: editing a saved question in place, sharing topics between installs, importing a topic pack from a file.
