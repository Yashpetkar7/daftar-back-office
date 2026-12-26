# engine/learning in plain words

Daftar flags problems and proposes fixes; a person says yes or no. If the person keeps saying no for the same small
reason ("a 3% price difference is fine, that is our agreed tolerance"), Daftar should stop asking. This folder turns
those no's into a suggested rule, and nothing more.

How it decides:

- It only looks at fixes where one check was the whole reason, so a "no" for another reason is not counted.
- It needs at least two such no's for the same check.
- It picks the smallest change that covers every no, and refuses if that change would also hide a fix a person said
  yes to. It never goes past a cap (10% for prices, AED 1.00 for rounding, 1 month for dates).

Before anyone is asked, `services_learning.py` tests the rule twice: on the dev test set (how many planted problems
would now be missed) and on the workspace's own history. The owner or an approver then approves or declines it on
the "What Daftar learned" screen. An approved rule changes only that workspace's settings, is written to the audit
log, and can be taken back, which puts the earlier value back.

Example: three rejected price fixes of 3%, 4% and 4.6%, and an approved one of 10%, give "accept differences up to
5.0% (now 0.5%)". The test then shows how many of the planted price problems in the test set had a drift under 5%.
