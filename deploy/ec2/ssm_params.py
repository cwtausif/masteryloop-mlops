"""Build the --parameters JSON for `aws ssm send-command` (AWS-RunShellScript) that runs remote-deploy.sh.

Run Command executes with sh, so the script is written to a file first and run with bash explicitly.
Usage: python3 ssm_params.py <image> <region> <path/to/remote-deploy.sh>
"""
import json
import sys

image, region, script_path = sys.argv[1:4]
script = open(script_path, encoding="utf-8").read()
command = (
    "cat > /tmp/masteryloop-deploy.sh <<'MASTERYLOOP_EOF'\n" + script + "\nMASTERYLOOP_EOF\n"
    f"IMAGE='{image}' REGION='{region}' bash /tmp/masteryloop-deploy.sh"
)
print(json.dumps({"commands": [command], "executionTimeout": ["900"]}))
