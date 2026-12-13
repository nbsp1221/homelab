import os
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tasks.docker import deploy as docker


def test_upgrade_targets_installed_unheld_packages(tmp_path, monkeypatch):
    scripts = {
        "apt-mark": "echo docker-ce:amd64",
        "dpkg-query": 'case "$3" in docker-ce|docker-ce-cli) echo installed ;; esac',
        "apt-get": 'printf "%s\\n" "$@" > "$CAPTURE"',
    }
    for executable, body in scripts.items():
        shim = tmp_path / executable
        shim.write_text("#!/bin/sh\n" + body + "\n")
        shim.chmod(0o700)
    capture = tmp_path / "args"
    shell = Mock()
    monkeypatch.setattr(docker.server, "shell", shell)
    docker.upgrade._inner()
    subprocess.run(
        ["sh", "-c", shell.call_args.kwargs["commands"]],
        env={
            **os.environ,
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "CAPTURE": str(capture),
        },
        check=True,
    )
    assert capture.read_text().splitlines() == [
        "install",
        "-y",
        "--only-upgrade",
        "--no-remove",
        "docker-ce-cli",
    ]


@pytest.mark.parametrize(
    (
        "distribution",
        "release_meta",
        "architecture",
        "suite",
        "identity",
        "login_gids",
        "docker_group",
        "operator",
    ),
    [
        (
            "Debian",
            {"VERSION_CODENAME": "bookworm"},
            "amd64",
            "bookworm",
            "1001\nexample-operator",
            "31041",
            "docker:x:31042:",
            "example-operator",
        ),
        (
            "Ubuntu",
            {"VERSION_CODENAME": "example", "UBUNTU_CODENAME": "noble"},
            "arm64",
            "noble",
            "0\nroot",
            "0",
            None,
            None,
        ),
        (
            "Debian",
            {"VERSION_CODENAME": "bookworm"},
            "amd64",
            "bookworm",
            "1001\nexample-operator",
            "100 31042",
            "docker:x:31042:example-operator",
            None,
        ),
        (
            "Debian",
            {"VERSION_CODENAME": "bookworm"},
            "amd64",
            "bookworm",
            "1001\nexample-operator",
            "100",
            None,
            "example-operator",
        ),
    ],
)
def test_install_configures_official_packages_and_login_access(
    monkeypatch,
    distribution,
    release_meta,
    architecture,
    suite,
    identity,
    login_gids,
    docker_group,
    operator,
):
    facts = {
        docker.LinuxDistribution: {"name": distribution, "release_meta": release_meta},
        docker.DebArch: architecture,
        docker.DebPackages: {},
        docker.File: None,
    }

    def get_fact(fact, **kwargs):
        if fact is docker.Command:
            assert kwargs["_sudo"] is False
            if kwargs["command"] == "id -u && id -un":
                return identity
            if kwargs["command"].startswith("getent group docker"):
                return docker_group
            assert kwargs["command"] == "id -G -- example-operator"
            return login_gids
        return facts[fact]

    monkeypatch.setattr(docker, "host", SimpleNamespace(get_fact=get_fact))
    packages, source, download, user = Mock(), Mock(), Mock(), Mock()
    monkeypatch.setattr(docker.server, "shell", user)
    monkeypatch.setattr(docker.apt, "packages", packages)
    monkeypatch.setattr(docker.apt, "sources_file", source)
    monkeypatch.setattr(docker.files, "directory", Mock())
    monkeypatch.setattr(docker.files, "download", download)
    monkeypatch.setattr(docker.systemd, "service", Mock())

    docker.install._inner()

    source_args = source.call_args.kwargs
    assert source_args["uris"] == [
        f"https://download.docker.com/linux/{distribution.lower()}"
    ]
    assert source_args["suites"] == [suite]
    assert source_args["architectures"] == [architecture]
    assert source_args["signed_by"] == download.call_args.kwargs["dest"]
    assert download.call_args.kwargs["src"] == f"{source_args['uris'][0]}/gpg"
    assert download.call_args.kwargs["force"] is True
    for operation in packages.call_args_list:
        assert operation.kwargs["extra_install_args"] == "--no-remove"
        assert not operation.kwargs.get("latest")
    prerequisites, install = [operation.kwargs for operation in packages.call_args_list]
    assert set(prerequisites["packages"]) == {"ca-certificates", "curl"}
    assert "docker-compose-plugin" in install["packages"]
    assert install["update"] is True
    if operator is None:
        user.assert_not_called()
    else:
        user.assert_called_once()
        args = user.call_args.kwargs
        assert args["commands"] == f"usermod -aG docker -- {operator}"


def test_install_rejects_distribution_compose_before_any_apt_operation(monkeypatch):
    facts = {
        docker.LinuxDistribution: {
            "name": "Ubuntu",
            "release_meta": {"UBUNTU_CODENAME": "noble"},
        },
        docker.DebArch: "amd64",
        docker.DebPackages: {"docker-compose-v2": ["2.40.3"]},
    }
    monkeypatch.setattr(
        docker,
        "host",
        SimpleNamespace(data={}, get_fact=lambda fact, **kwargs: facts[fact]),
    )
    packages, download = Mock(), Mock()
    monkeypatch.setattr(docker.apt, "packages", packages)
    monkeypatch.setattr(docker.files, "download", download)

    with pytest.raises(docker.DeployError, match="manual removal: docker-compose-v2"):
        docker.install._inner()

    packages.assert_not_called()
    download.assert_not_called()


@pytest.mark.parametrize(
    ("missing_compose", "key_owner", "source_changed", "force_download"),
    [
        (False, "root", False, False),
        (True, "root", False, True),
        (False, "operator", False, True),
        (False, "root", True, False),
    ],
)
def test_reapply_refreshes_only_missing_packages_or_changed_repository(
    monkeypatch, missing_compose, key_owner, source_changed, force_download
):
    installed = {
        package: ["1"]
        for package in (*docker.DOCKER_PACKAGES, *docker.DOCKER_PREREQUISITES)
    }
    if missing_compose:
        del installed["docker-compose-plugin"]
    facts = {
        docker.LinuxDistribution: {
            "name": "Ubuntu",
            "release_meta": {"UBUNTU_CODENAME": "resolute"},
        },
        docker.DebArch: "amd64",
        docker.DebPackages: installed,
        docker.File: {"user": key_owner},
        docker.Command: "0\nroot",
    }
    monkeypatch.setattr(
        docker,
        "host",
        SimpleNamespace(data={}, get_fact=lambda fact, **kwargs: facts[fact]),
    )
    packages = Mock()
    download = Mock(return_value=SimpleNamespace(will_change=force_download))
    source = Mock(return_value=SimpleNamespace(will_change=source_changed))
    monkeypatch.setattr(docker.apt, "packages", packages)
    monkeypatch.setattr(docker.apt, "sources_file", source)
    monkeypatch.setattr(docker.files, "directory", Mock())
    monkeypatch.setattr(docker.files, "download", download)
    monkeypatch.setattr(docker.systemd, "service", Mock())

    docker.install._inner()

    prerequisites, engine = [op.kwargs for op in packages.call_args_list]
    assert prerequisites["update"] is False
    assert engine["update"] is (missing_compose or force_download or source_changed)
    assert download.call_args.kwargs["force"] is force_download
    assert download.call_args.kwargs["user"] == "root"
    assert download.call_args.kwargs["group"] == "root"
