# Testing strategy

No test suites exist yet. For each new kind of change, agree with the owner on what to test and where, then add a row for future tasks.

| Kind of change | Where it is checked | Kind of test | Not tested |
| --- | --- | --- | --- |
| Agent skills | Independent session with temporary files | Run representative scenarios and check responses and file changes. Add automated tests for any accompanying scripts. | Live infrastructure unless covered separately |

Data and services tests may use: to be decided with the first test for each integration.
