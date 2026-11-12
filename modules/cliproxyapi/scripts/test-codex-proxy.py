#!/usr/bin/env python3
import json
import os
import pathlib
import shutil
import signal
import subprocess
import tempfile


root = pathlib.Path(__file__).resolve().parent
wrapper = root / "codex-proxy"
node = shutil.which("node")
if not node:
    raise SystemExit("node is required to run the proxy test")

with tempfile.TemporaryDirectory(prefix="codex-proxy-test-") as temporary:
    temp = pathlib.Path(temporary)
    config = temp / "config"
    config.mkdir()
    secret = "test-client-key-do-not-print"
    (config / "credentials.json").write_text(json.dumps({"client": secret}))

    wrapper_bin = temp / "wrapper-bin"
    wrapper_bin.mkdir()
    native_capture = temp / "native-calls.jsonl"
    path_capture = temp / "path-calls.jsonl"
    native = temp / "fake-codex-native"
    native.write_text(
        "#!/usr/bin/python3\n"
        "import json, os, signal, sys\n"
        "record = {'argv': sys.argv[1:], 'key': os.environ.get('FLEET_PROXY_API_KEY')}\n"
        "with open(os.environ['FLEET_TEST_CAPTURE'], 'a') as output:\n"
        "    output.write(json.dumps(record) + '\\n')\n"
        "if os.environ.get('FLEET_TEST_SIGNAL'):\n"
        "    os.kill(os.getpid(), signal.SIGTERM)\n"
        "print('fake-upstream-ran')\n"
        "sys.exit(int(os.environ.get('FLEET_TEST_EXIT', '0')))\n"
    )
    native.chmod(0o755)
    path_codex = temp / "path-codex"
    path_codex.write_text(
        "#!/usr/bin/python3\n"
        "import os, sys\n"
        "with open(os.environ['FLEET_PATH_CAPTURE'], 'a') as output:\n"
        "    output.write('PATH codex invoked\\n')\n"
        "sys.exit(91)\n"
    )
    path_codex.chmod(0o755)
    (wrapper_bin / "codex").symlink_to(path_codex)

    base_env = {
        **os.environ,
        "CLIPROXY_CONFIG_DIR": str(config),
        "FLEET_CODEX_EXECUTABLE": str(native),
        "FLEET_TEST_CAPTURE": str(native_capture),
        "FLEET_PATH_CAPTURE": str(path_capture),
        "PATH": f"{wrapper_bin}:/usr/bin:/bin",
    }

    exit_env = {**base_env, "FLEET_TEST_EXIT": "23"}
    exit_run = subprocess.run(
        [node, str(wrapper), "--version"],
        env=exit_env,
        text=True,
        capture_output=True,
        check=False,
    )
    calls = [json.loads(line) for line in native_capture.read_text().splitlines()]
    assert exit_run.returncode == 23, exit_run.returncode
    assert len(calls) == 1, calls
    assert calls[0]["key"] == secret
    assert "--version" in calls[0]["argv"]
    assert secret not in calls[0]["argv"]
    assert secret not in exit_run.stdout + exit_run.stderr
    assert not path_capture.exists(), "PATH-resolved codex was invoked"

    signal_env = {**base_env, "FLEET_TEST_SIGNAL": "1"}
    signal_run = subprocess.run(
        [node, str(wrapper), "--version"],
        env=signal_env,
        text=True,
        capture_output=True,
        check=False,
    )
    calls = [json.loads(line) for line in native_capture.read_text().splitlines()]
    assert signal_run.returncode == -signal.SIGTERM, signal_run.returncode
    assert len(calls) == 2, calls
    assert not path_capture.exists(), "PATH-resolved codex was invoked"
    assert secret not in signal_run.stdout + signal_run.stderr

print("Codex proxy absolute executable, PATH isolation, exit/signal forwarding, and credential routing passed")
