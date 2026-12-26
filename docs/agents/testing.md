# Testing strategy

| Kind of change | Where it is checked | Kind of test | Not tested |
| --- | --- | --- | --- |
| Lab commands | lab.ps1 and lab.sh | CLI output and exit codes, including missing dependencies, catalog and hints | Internal functions |
| Container exercise | Real Docker Compose in an isolated copy | Learner access, symptom, workarounds, fix, reset and scoped cleanup | Other hypervisors |

Run `python -X utf8 labs/saint-john/tests/test_studio.py -v`. The lifecycle suite requires Docker with Linux containers. Run each available shell on its target host and report skips.
