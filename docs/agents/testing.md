# Testing strategy

For each new kind of change, agree with the owner on what to test and where, then add a row for future tasks.

| Kind of change | Where it is checked | Kind of test | Not tested |
| --- | --- | --- | --- |
| Agent skills | Independent session with temporary files | Run representative scenarios and check responses and file changes. Add automated tests for any accompanying scripts. | Live infrastructure unless covered separately |
| Lab commands | lab.ps1 and lab.sh | CLI output and exit codes, including missing dependencies, catalog and hints | Internal functions |
| Container exercise | Real Docker Compose in an isolated copy | Learner access, symptom, workarounds, fix, reset and scoped cleanup | Other hypervisors |
| VM selection | lab.ps1 and lab.sh | CLI selection, incompatible hosts, missing dependencies and refusal with simulated external tools | Guest boot |
| VM exercise | Real hypervisor in an isolated copy | SSH, HTTP outage, temporary workaround, persistent fix after reboot, reset and recovery, base image integrity | Unavailable host/architecture combinations |
| Mixed exercise | Clean copy on VMware with Compose inside the guest | Check the complete request path, reject partial recovery, reset, interrupt after VM and DB creation and verify scoped cleanup | Other providers |

Run `python -X utf8 labs/linux-service/tests/test_vm.py -v`. See the lab README for the opt-in real VM suite. Report the exact host and tool versions tested.

Run each available shell on its target host and report skips.

- Saint John: `python -X utf8 labs/saint-john/tests/test_studio.py -v`.
- HTTP 502: `python -X utf8 labs/nginx-502/tests/test_grade.py -v` for the HTTP checker and `python -X utf8 labs/nginx-502/tests/test_orders.py -v` for the Linux x86-64 lifecycle. Reserve localhost ports 18080, 19090 and 13000 for this suite. Run only one copy at a time.

The Saint John and HTTP 502 suites require Docker with Linux containers and Compose.

For orders-gateway run `python -X utf8 labs/orders-gateway/tests/test_gateway.py -v` on Windows. Set STUDIO_TEST_PROVIDER=vmware and STUDIO_IMAGE_DIR to the Ubuntu VMDK directory to opt into the isolated VM and container lifecycle, including failed setup after VM and database creation. Run serially. Compare the host VM inventory before and after the suite.
