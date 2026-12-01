import shlex

import pytest

from marketingiq.jobs.print_htaccess_env import export_lines, main

HTACCESS = """
# DO NOT REMOVE. CLOUDLINUX PASSENGER CONFIGURATION BEGIN
PassengerAppRoot "/home/u/app"
SetEnv DATABASE_URL mysql+pymysql://u:p%40ss@localhost:3306/db?charset=utf8mb4
SetEnv AUTH_SECRET "quoted value with spaces"
SetEnv lowercase ignored
  SetEnv MARKETINGIQ_PUBLIC_URL https://marketingiq.example
"""


def test_export_lines_quote_values_and_skip_other_directives():
    lines = export_lines(HTACCESS)
    assert lines == [
        "export DATABASE_URL="
        + shlex.quote("mysql+pymysql://u:p%40ss@localhost:3306/db?charset=utf8mb4"),
        "export AUTH_SECRET='quoted value with spaces'",
        "export MARKETINGIQ_PUBLIC_URL=https://marketingiq.example",
    ]


def test_main_reads_htaccess_from_root(tmp_path, capsys):
    (tmp_path / ".htaccess").write_text(HTACCESS)
    main([str(tmp_path)])
    assert "export MARKETINGIQ_PUBLIC_URL=" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main([str(tmp_path / "missing")])


def test_settings_kept_only_in_cpanel_config_are_exported(tmp_path, monkeypatch, capsys):
    import json
    import subprocess

    from marketingiq.jobs import print_htaccess_env

    home = tmp_path / "home"
    app = home / "marketingiq"
    app.mkdir(parents=True)
    (app / ".htaccess").write_text("SetEnv DATABASE_URL from-htaccess\n")
    payload = {
        "available_versions": {
            "3.12": {
                "users": {
                    "u": {
                        "applications": {
                            "marketingiq": {
                                "env_vars": {
                                    "DATABASE_URL": "from-cpanel",
                                    "IMAP_HOST": "mail.example.com",
                                    "lower": "skipped",
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps(payload))

    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(print_htaccess_env.subprocess, "run", fake_run)
    main([str(app)])
    out = capsys.readouterr().out.splitlines()
    assert "export DATABASE_URL=from-htaccess" in out
    assert "export IMAP_HOST=mail.example.com" in out
    assert not any("lower" in line or "from-cpanel" in line for line in out)
