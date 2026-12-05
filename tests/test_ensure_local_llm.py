from unittest.mock import patch

from tools import ensure_local_llm


def test_healthy_endpoint_skips_ssh():
    with (patch.object(ensure_local_llm, "model_is_ready", return_value=True) as probe,
          patch.object(ensure_local_llm.subprocess, "run") as ssh):
        assert ensure_local_llm.main(["--ssh-host", "test-host"]) == 0
    probe.assert_called_once_with(18100, "arknights-vl")
    ssh.assert_not_called()
