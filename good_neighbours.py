#!/usr/bin/env python3
"""Add, remove, and list good neighbours in the bot's store JSON.

The file stays outside the repo. A missing file is an empty list. The list
is uncapped unless --cap or config good_neighbours_cap is a positive integer.
Adding someone who is already there changes nothing.

  python3 good_neighbours.py --file PATH add <handle|id> [--id ID] [--name NAME]
  python3 good_neighbours.py --file PATH remove <handle>
  python3 good_neighbours.py --file PATH list
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone


def resolve_cap(value):
    """None or 0 means uncapped. A positive integer is the list cap."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("good_neighbours_cap must be a positive integer, 0, or null")
    if isinstance(value, float) and value != int(value):
        raise ValueError("good_neighbours_cap must be a positive integer, 0, or null")
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "good_neighbours_cap must be a positive integer, 0, or null"
        ) from exc
    if number < 0:
        raise ValueError("good_neighbours_cap must not be negative")
    if number == 0:
        return None
    return number


def cap_from_config(path):
    if not path or not os.path.isfile(path):
        raise ValueError(f"{path} not found")
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    if not isinstance(doc, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return resolve_cap(doc.get("good_neighbours_cap"))


def load(path, cap=None):
    cap = resolve_cap(cap)
    if not path or not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    rows = doc.get("neighbours") if isinstance(doc, dict) else None
    if not isinstance(rows, list):
        return []
    people = []
    for item in rows:
        if not isinstance(item, dict) or not item.get("id") or not item.get("username"):
            continue
        people.append({
            "id": str(item["id"]),
            "username": str(item["username"]).lstrip("@"),
            "name": item.get("name") or str(item["username"]).lstrip("@"),
            "added": item.get("added") or "",
        })
        if cap is not None and len(people) >= cap:
            break
    return people


def save(path, people, cap=None):
    cap = resolve_cap(cap)
    folder = os.path.dirname(os.path.abspath(path))
    if folder:
        os.makedirs(folder, exist_ok=True)
    rows = people if cap is None else people[:cap]
    doc = {"version": 1, "neighbours": rows}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    return doc


def same_person(person, user_id, username):
    if user_id and person["id"] == str(user_id):
        return True
    if username and person["username"].lower() == username.lower():
        return True
    return False


def emit(payload):
    print(json.dumps(payload, ensure_ascii=False))


def cmd_list(path, cap):
    people = load(path, cap=cap)
    emit({"ok": True, "version": 1, "neighbours": people})
    return 0


def cmd_add(path, who, user_id, name, cap):
    token = (who or "").strip().lstrip("@")
    if not token:
        emit({"ok": False, "error": "Pass a username or a numeric id."})
        return 1
    if user_id:
        username = token
        user_id = str(user_id)
    elif token.isdigit():
        username = None
        user_id = token
    else:
        username = token
        user_id = None
    people = load(path, cap=cap)
    found = next((person for person in people if same_person(person, user_id, username)), None)
    if found:
        emit({"ok": True, "already": True, "neighbour": found, "neighbours": people})
        return 0
    if not username or not user_id:
        emit({
            "ok": False,
            "error": "Need both a username and an id. Look the handle up, then pass --id.",
        })
        return 1
    if cap is not None and len(people) >= cap:
        emit({"ok": False, "error": f"The list is full ({cap}). Remove someone first."})
        return 2
    person = {
        "id": str(user_id),
        "username": username,
        "name": name or username,
        "added": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    }
    people.append(person)
    save(path, people, cap=cap)
    emit({"ok": True, "already": False, "neighbour": person, "neighbours": people})
    return 0


def cmd_remove(path, handle, cap):
    token = (handle or "").strip().lstrip("@")
    if not token:
        emit({"ok": False, "error": "Pass a username."})
        return 1
    people = load(path, cap=cap)
    kept = [person for person in people if not same_person(person, token if token.isdigit() else None, token)]
    removed = len(kept) != len(people)
    if removed:
        save(path, kept, cap=cap)
    emit({"ok": True, "removed": removed, "neighbours": kept})
    return 0


def main():
    parser = argparse.ArgumentParser(description="Edit the good neighbours list.")
    parser.add_argument("--file", required=True, help="path to good_neighbours.json")
    parser.add_argument("--config", help="optional config.json; reads good_neighbours_cap")
    parser.add_argument("--cap", type=int, default=None,
                        help="optional list cap; 0 means uncapped and overrides config")
    sub = parser.add_subparsers(dest="cmd", required=True)
    add = sub.add_parser("add", help="add a person, or do nothing if they are already listed")
    add.add_argument("who", help="username, or a numeric id")
    add.add_argument("--id", help="numeric user id, when who is a username")
    add.add_argument("--name", help="display name")
    remove = sub.add_parser("remove", help="remove a person by username or id")
    remove.add_argument("handle")
    sub.add_parser("list", help="print the list")
    args = parser.parse_args()
    try:
        if args.cap is not None:
            cap = resolve_cap(args.cap)
        elif args.config:
            cap = cap_from_config(args.config)
        else:
            cap = None
    except json.JSONDecodeError as exc:
        emit({"ok": False, "error": f"{args.config} is not JSON ({exc})"})
        return 1
    except ValueError as exc:
        emit({"ok": False, "error": str(exc)})
        return 1
    try:
        if args.cmd == "list":
            code = cmd_list(args.file, cap)
        elif args.cmd == "add":
            code = cmd_add(args.file, args.who, args.id, args.name, cap)
        else:
            code = cmd_remove(args.file, args.handle, cap)
    except json.JSONDecodeError as exc:
        emit({"ok": False, "error": f"{args.file} is not JSON ({exc})"})
        return 1
    return code


if __name__ == "__main__":
    sys.exit(main())
