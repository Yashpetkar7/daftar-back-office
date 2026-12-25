# evals/ in plain words

This is the exam. Each module gets questions where we already know the answer (made by the generator) and gets a mark.

- **dev** set: practice papers, used while building.
- **locked** set: the real exam, with layouts and wording the system never saw. Run only at milestones so we cannot
  quietly tune the answers to it.

`make eval` writes a dated scorecard to `evals/results/` and fails if any dev score drops by more than 2 points
compared with the last run. Every scorecard records the git commit and the pack version.
