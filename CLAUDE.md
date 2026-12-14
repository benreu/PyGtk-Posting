# PyGtk-Posting

- Work on `develop`, and plan each change to end in a commit there: approving
  the plan approves that commit. Outside an approved plan, commit only when
  asked; such a request covers only the work done up to then. Push only when
  asked.
- Other sessions may share this checkout. Before starting, look for them:
  uncommitted changes that are not yours, a branch other than `develop`
  checked out, or extra entries in `git worktree list`. If there are any, ask
  before using a worktree or a branch.
- Database changes ship as a new block in `src/db/update_db_minor.sql` plus a
  `VERSION_MINOR` bump in `src/db/version.py`; the app applies them at startup.
  Never apply SQL to a database by hand.
- Every window has a help page in `help/C/pygtk-posting`, the one its
  `user_manual.bind_f1` call names. When a change alters what a window does,
  update that page; a new window needs a page and a `bind_f1` line. Run
  `python3 -m unittest discover -s tests/help` before finishing.
- Bugs not yet fixed are listed in the memory note
  `posting-bugs-found-writing-help`, and their help pages describe them as
  limitations. When you fix one, update its page and remove its line from the
  note.
