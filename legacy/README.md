# legacy/

Files moved here from the repository root. Nothing in the application imports
them; they are kept (not deleted) because they are earlier copies of modules
that still exist under `modules/`:

* `root_bengali_nlp.py`  - earlier root-level copy of the rule-based Bengali analyser
  (the live version is `modules/bengali_rules.py`; the engine used by the app is `modules/bengali_nlp/`).
* `root_ai_recognizer.py` - earlier root-level copy of `modules/ai_recognizer.py`.

Delete them once you have confirmed you no longer need to diff against them.
