"""The `fcon` command.

Every problem it stops for is said through the error helper (fcon_cli.problems) on stderr, with exit code 2.
"""

import argparse
import os
import sys
import traceback
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, NoReturn

from fcon_cli import data as data_commands
from fcon_cli import problems
from fcon_cli import users as user_commands
from fcon_cli.db import show_status, upgrade_database
from fcon_cli.logs import configure_logging
from fcon_cli.problems import ProblemError
from fcon_cli.server import run_server
from fcon_cli.settings import Settings, load_database_settings, load_settings
from fcon_server.store.clock import Clock, SystemClock
from fcon_server.users.rights import Role

PROBLEM_EXIT = 2  # a mistake only a person can fix
BUG_EXIT = 1


TEXT_WIDTH = 100  # usage and help wrap here, whatever the terminal's width


class Formatter(argparse.HelpFormatter):
    """argparse's help layout, wrapped at TEXT_WIDTH whatever the terminal's width."""

    def __init__(self, prog: str) -> None:
        super().__init__(prog, width=TEXT_WIDTH)


class Parser(argparse.ArgumentParser):
    """argparse, with its usage errors said through the error helper.

    Its text is the same on a terminal, in CI and in a log: no colour (Python 3.14 colours it when FORCE_COLOR is set)
    and a fixed width.
    """

    def __init__(self, **kwargs: Any) -> None:
        kwargs["color"] = False
        kwargs.setdefault("formatter_class", Formatter)
        super().__init__(**kwargs)

    def error(self, message: str) -> NoReturn:
        """Stop with a usage problem: argparse's message and the command's usage."""
        raise ProblemError(problems.usage(message, self.format_usage()))


def _parser() -> argparse.ArgumentParser:
    """The command line's parser: `server`, `db upgrade|status` and `users add|list|disable|enable|set-role`."""
    parser = Parser(prog="fcon", description="Feather Connect's command line.")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")
    server = commands.add_parser("server", help="start the server")
    server.add_argument("--host", help="the address to listen on (FCON_HOST, default 127.0.0.1)")
    server.add_argument("--port", type=int, help="the port to listen on (FCON_PORT, else PORT, default 8080)")
    db = commands.add_parser("db", help="upgrade the database, or see what has been applied")
    db_commands = db.add_subparsers(dest="db_command", required=True, metavar="command")
    db_commands.add_parser(
        "upgrade", help="apply every waiting upgrade (FCON_MIGRATION_DATABASE_URL, else FCON_DATABASE_URL)"
    )
    db_commands.add_parser("status", help="list the upgrades applied, with when they ran, and those waiting")
    users = commands.add_parser("users", help="add the people who sign in to the dashboard")
    users_commands = users.add_subparsers(dest="users_command", required=True, metavar="command")
    add = users_commands.add_parser(
        "add", help="add a user; the password is asked for, or read as one line of stdin when not a terminal"
    )
    add.add_argument("name", help="1 to 64 lowercase letters, digits and . _ - @ +; an email address works")
    role = add.add_mutually_exclusive_group()
    role.add_argument("--admin", action="store_true", help="an administrator (the first user always is)")
    role.add_argument("--role", choices=[r.value for r in Role], help="the user's role (default viewer)")
    add.add_argument("--display-name", help="the name shown beside the user name")
    users_commands.add_parser("list", help="list the users, with their role and state")
    disable = users_commands.add_parser("disable", help="disable a user: every session of theirs ends at once")
    disable.add_argument("name", help="the user's name")
    enable = users_commands.add_parser("enable", help="let a disabled user sign in again")
    enable.add_argument("name", help="the user's name")
    set_role = users_commands.add_parser("set-role", help="give a user another role, from their next page")
    set_role.add_argument("name", help="the user's name")
    set_role.add_argument("role", choices=[r.value for r in Role], help="the new role")
    _add_data_commands(commands)
    return parser


def _add_data_commands(commands: Any) -> None:
    """The `fcon data read|versions|record` commands (stored-versions, design decision 12)."""
    data = commands.add_parser("data", help="read records into a dataset, list its versions, follow a record")
    data_commands = data.add_subparsers(dest="data_command", required=True, metavar="command")
    read = data_commands.add_parser("read", help="read a JSON-lines file into the dataset as one read")
    read.add_argument("dataset", help="the dataset's full name in the catalog")
    read.add_argument("file", type=Path, help="the records: one JSON object a line")
    read.add_argument("--key", required=True, help="the field that identifies a record")
    read.add_argument(
        "--by", default="", help="the slices, in order: shop, day:ordered_at, month:ordered_at, bucket:32"
    )
    read.add_argument("--time-zone", default="UTC", help="the zone days and months are in (default UTC)")
    read.add_argument("--fields", help="the fields a record's fingerprint covers, comma-separated (default all)")
    read.add_argument("--complete", action="store_true", help="a complete read of the slices named by --slice")
    read.add_argument(
        "--slice", action="append", default=[], help="a slice read in full, such as shop=12,day=2026-10-18"
    )
    read.add_argument("--allow-empty", action="store_true", help="a complete read may empty a slice")
    versions = data_commands.add_parser("versions", help="list the dataset's slices and their versions")
    versions.add_argument("dataset", help="the dataset's full name in the catalog")
    versions.add_argument("--records", action="store_true", help="each version's records, under it")
    record = data_commands.add_parser("record", help="follow one record by its key")
    record.add_argument("dataset", help="the dataset's full name in the catalog")
    record.add_argument("key", help="the record's key")
    record.add_argument("--as-of", type=int, metavar="N", help="the record as it was at commit N")


def _data_command(args: argparse.Namespace) -> None:
    """Run the `fcon data` command in `args` against the database the settings name."""
    settings = load_database_settings(os.environ, Path.cwd())
    data_commands.printable(sys.stdout)
    if args.data_command == "versions":
        data_commands.versions(settings, args.dataset, sys.stdout, with_records=args.records)
        return
    if args.data_command == "record":
        data_commands.record(settings, args.dataset, args.key, sys.stdout, args.as_of)
        return
    fields = tuple(name.strip() for name in args.fields.split(",")) if args.fields else None
    options = data_commands.ReadOptions(
        args.dataset, args.file, args.key, args.by, args.time_zone, fields, tuple(args.slice), args.complete,
        args.allow_empty,
    )  # fmt: skip
    data_commands.read(settings, options, sys.stdout)


def _users_command(args: argparse.Namespace) -> None:
    """Run the `fcon users` command in `args` against the database the settings name."""
    settings = load_database_settings(os.environ, Path.cwd())
    match args.users_command:
        case "add":
            role = Role.ADMINISTRATOR if args.admin else Role(args.role or Role.VIEWER)
            user_commands.add(settings, args.name, role, args.display_name, sys.stdin, sys.stdout)
        case "list":
            user_commands.show_list(settings, sys.stdout)
        case "disable":
            user_commands.disable(settings, args.name, sys.stdout)
        case "enable":
            user_commands.enable(settings, args.name, sys.stdout)
        case _:
            user_commands.change_role(settings, args.name, Role(args.role), sys.stdout)


def _database_command(command: str, clock: Clock) -> None:
    """Run `fcon db upgrade`, or `fcon db status` for any other command, against the database the settings name."""
    settings = load_database_settings(os.environ, Path.cwd())
    if command == "upgrade":
        upgrade_database(settings, clock, sys.stdout, sys.stderr)
    else:
        show_status(settings, sys.stdout)


def main(
    argv: Sequence[str] | None = None, serve: Callable[[Settings], None] = run_server, clock: Clock | None = None
) -> int:
    """Run the command in `argv` (else the process's arguments) and give its exit code.

    0 when it succeeds, 2 for a problem a person can fix, 1 for a bug, said on stderr with its traceback. `serve`
    starts the server once the settings are read, and `clock` says when upgrades ran (a test gives its own of each).
    """
    try:
        args = _parser().parse_args(argv)
        if args.command == "db":
            _database_command(args.db_command, clock or SystemClock())
            return 0
        if args.command == "users":
            _users_command(args)
            return 0
        if args.command == "data":
            _data_command(args)
            return 0
        settings = load_settings(os.environ, Path.cwd(), host=args.host, port=args.port)
        configure_logging(settings.log_format, sys.stderr)
        serve(settings)
    except ProblemError as err:
        print(err.problem.text(), file=sys.stderr)
        return PROBLEM_EXIT
    except Exception:  # noqa: BLE001 - any other failure is a bug, said as one
        print(problems.bug().text(), file=sys.stderr)
        print(traceback.format_exc().rstrip(), file=sys.stderr)
        return BUG_EXIT
    # A stop signal ends the server with SystemExit(0) (fcon_cli.server), so
    # Uvicorn returns here only if it could not start the app.
    return BUG_EXIT  # pragma: no cover - no test makes Uvicorn fail to start on a bound socket


def entry() -> NoReturn:
    """Run the command and end the process with its exit code."""
    sys.exit(main())
