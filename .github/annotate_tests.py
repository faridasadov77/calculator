"""Surface test failures in GitHub checks when job logs are unavailable."""

from pathlib import Path
from xml.etree import ElementTree

report = Path("test-results.xml")
if report.exists():
    root = ElementTree.parse(report).getroot()
    for test in root.iter("testcase"):
        for kind in ("failure", "error"):
            for failure in test.findall(kind):
                text = f"{test.get('classname')}.{test.get('name')}: {failure.text or failure.get('message', '')}"
                text = (
                    text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
                )
                print(f"::error::{text[:12000]}")
