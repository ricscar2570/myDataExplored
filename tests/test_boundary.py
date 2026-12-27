from pathlib import Path
import re


def test_local_runtime():
    workflow, = Path(".github/workflows").glob("*.y*ml")
    assert "contents: read" in workflow.read_text()
    for path in [workflow, *Path("explorer").glob("*.py")]:
        assert not re.search(r"aws-actions|boto3|s3://|id-token:|aws_access_key|terraform apply|"
                             r"\bsecrets\.|load_dotenv|0\.0\.0\.0", path.read_text(), re.I)
    assert 'HTTPServer(("127.0.0.1"' in Path("explorer/service.py").read_text()
