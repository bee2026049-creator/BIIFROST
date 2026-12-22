"""
BIFROST - manage.py
===================

A small command-line tool for the administrative jobs that should NOT
happen through the web: creating the first system administrator and
maintaining staff accounts. Passwords are typed at a hidden prompt and
are stored only as salted hashes - they never appear in files.

Why a separate tool? The web app deliberately has no public sign-up and
no first-run "create admin" page, so nobody can bootstrap a privileged
account over HTTP. Only someone who can already run commands on this
computer can create the first administrator.

Typical first setup:

    D:\\BIFROST\\.venv\\Scripts\\python.exe manage.py create-admin

Other commands (run them the same way):

    manage.py list-users
    manage.py create-user --role manager
    manage.py create-user --role responder
    manage.py create-user --role auditor
    manage.py set-password <username>
    manage.py assign-manager <manager_username> <shelter_id>

Every command writes an entry to the audit log, so account changes are
traceable later in the auditor portal.
"""

import argparse
import getpass
import sys

import database
import security


def prompt_password(confirm=True):
    """Read a password twice at a hidden prompt and check basic strength."""
    while True:
        first = getpass.getpass("Password (at least 8 characters): ")
        if len(first) < 8:
            print("Password must be at least 8 characters. Try again.")
            continue
        if not confirm:
            return first
        second = getpass.getpass("Repeat password: ")
        if first != second:
            print("Passwords did not match. Try again.")
            continue
        return first


def command_create_admin(args):
    """Create the first (or an additional) system administrator."""
    username = args.username or input("Administrator username: ").strip()
    if len(username) < 3:
        print("Username must be at least 3 characters.")
        sys.exit(1)
    if database.get_user_by_username(username) is not None:
        print(f"An account named '{username}' already exists.")
        sys.exit(1)
    password = prompt_password()
    database.create_user(username, security.hash_password(password), "admin")
    database.log_action(username, "admin", "administrator account created",
                        "via manage.py")
    print(f"Administrator '{username}' created. You can now sign in at /login.")


def command_create_user(args):
    """Create a staff account with the chosen least-privilege role."""
    if args.role not in ("manager", "responder", "admin", "auditor"):
        print("Role must be manager, responder, admin or auditor.")
        sys.exit(1)
    username = (args.username or input("Username: ")).strip()
    if len(username) < 3:
        print("Username must be at least 3 characters.")
        sys.exit(1)
    if database.get_user_by_username(username) is not None:
        print(f"An account named '{username}' already exists.")
        sys.exit(1)
    password = prompt_password()
    database.create_user(username, security.hash_password(password), args.role)
    database.log_action(username, args.role, "account created",
                        "via manage.py")
    print(f"Account '{username}' created with role '{args.role}'.")


def command_set_password(args):
    user = database.get_user_by_username(args.username)
    if user is None:
        print("No such account.")
        sys.exit(1)
    database.set_user_password(user["id"],
                               security.hash_password(prompt_password()))
    database.log_action(user["username"], user["role"], "password reset",
                        "via manage.py")
    print(f"Password updated for '{user['username']}'.")


def command_list_users(_args):
    users = database.list_users()
    if not users:
        print("No accounts exist yet. Create one with 'create-admin'.")
        return
    print(f"{'id':>4}  {'username':<24} {'role':<10} active")
    for user in users:
        print(f"{user['id']:>4}  {user['username']:<24} "
              f"{user['role']:<10} {'yes' if user['active'] else 'NO'}")


def command_assign_manager(args):
    user = database.get_user_by_username(args.username)
    if user is None or user["role"] != "manager":
        print("That username is not a shelter manager account.")
        sys.exit(1)
    shelter = database.get_shelter(args.shelter_id)
    if shelter is None:
        print("No shelter has that id.")
        sys.exit(1)
    database.assign_manager(user["id"], shelter["id"])
    database.log_action(user["username"], "manager", "manager assigned",
                        f"{shelter['name']} (via manage.py)")
    print(f"'{user['username']}' now manages {shelter['name']}.")


def main():
    # Make sure every table exists before touching accounts.
    database.init_db()

    parser = argparse.ArgumentParser(
        description="BIFROST administrative account tool")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("create-admin", help="create a system administrator")
    p.add_argument("--username", help="administrator username")
    p.set_defaults(func=command_create_admin)

    p = sub.add_parser("create-user", help="create a staff account")
    p.add_argument("--username", help="account username")
    p.add_argument("--role", required=True,
                   help="manager | responder | admin | auditor")
    p.set_defaults(func=command_create_user)

    p = sub.add_parser("set-password", help="reset an account password")
    p.add_argument("username")
    p.set_defaults(func=command_set_password)

    p = sub.add_parser("list-users", help="list staff accounts")
    p.set_defaults(func=command_list_users)

    p = sub.add_parser("assign-manager",
                       help="assign a manager to a shelter id")
    p.add_argument("username")
    p.add_argument("shelter_id", type=int)
    p.set_defaults(func=command_assign_manager)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
