"""Command-line interface for Redmine task management."""

import argparse
import calendar as calendar_module
from datetime import date
import json
import re
import sys
import unicodedata

from .client import RedmineClient
from .config import Config, TaskError
from .ui import Style, pad_cell, progress_bar, render_table, terminal_width, truncate


class HelpFormatter(argparse.HelpFormatter):
    def add_usage(self, usage, actions, groups, prefix=None):
        super().add_usage(usage, actions, groups, prefix="ús: " if prefix is None else prefix)


class ArgumentParser(argparse.ArgumentParser):
    """Keep argparse help and common diagnostics in Catalan on any system locale."""

    def __init__(self, *args, **kwargs):
        add_help = kwargs.pop("add_help", True)
        kwargs.setdefault("formatter_class", HelpFormatter)
        super().__init__(*args, add_help=False, **kwargs)
        self._positionals.title = "arguments posicionals"
        self._optionals.title = "opcions"
        if add_help:
            self.add_argument("-h", "--help", action="help",
                              help="Mostra aquesta ajuda i surt")

    def error(self, message):
        translations = {
            "the following arguments are required:": "cal indicar els arguments següents:",
            "unrecognized arguments:": "arguments no reconeguts:",
            "invalid choice:": "opció no vàlida:",
            "choose from": "tria entre",
            "expected one argument": "cal indicar un valor",
            "expected at least one argument": "cal indicar almenys un valor",
            "expected at most one argument": "es pot indicar com a màxim un valor",
            "not allowed with argument": "no es pot combinar amb l’argument",
            "ambiguous option:": "opció ambigua:",
            "could match": "pot correspondre a",
            "ignored explicit argument": "valor explícit no admès",
        }
        for source, target in translations.items():
            message = message.replace(source, target)
        message = re.sub(r"expected (\d+) arguments?", r"cal indicar \1 valors", message)
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: error: {message}\n")


def positive(value):
    try:
        result = int(value)
        if result > 0:
            return result
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("Fes servir un identificador enter positiu.")


def percentage(value):
    try:
        result = int(value)
        if 0 <= result <= 100:
            return result
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("El percentatge ha d’estar entre 0 i 100.")


def due_date(value):
    if value == "":
        return ""
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return value
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("Fes servir una data AAAA-MM-DD.")


def year_month(value):
    try:
        parsed = date.fromisoformat(f"{value}-01")
        if parsed.strftime("%Y-%m") == value:
            return value
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("Fes servir un mes AAAA-MM.")


def custom_field(value):
    key, separator, content = value.partition("=")
    if not separator or not key.isdecimal() or int(key) <= 0:
        raise argparse.ArgumentTypeError("Fes servir --field ID=VALOR amb un ID positiu.")
    return {"id": int(key), "value": content}


def normalize(value):
    return "".join(c for c in unicodedata.normalize("NFD", str(value).casefold())
                   if not unicodedata.combining(c))


def resolve(value, options, label):
    matches = [item for item in options if str(item["id"]) == str(value)
               or normalize(item["name"]) == normalize(value)]
    if len(matches) != 1:
        choices = ", ".join(f"{item['id']}={item['name']}" for item in options)
        raise TaskError(f"{label} desconegut o ambigu: {value}. Opcions: {choices or '(cap)'}.")
    return matches[0]["id"]


def parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="Sortida JSON per a automatització")
    common.add_argument("--env-file", default=argparse.SUPPRESS, metavar="FITXER",
                        help="Fitxer de credencials (per defecte ~/.env)")
    root = ArgumentParser(description="Gestiona les teves tasques de Redmine.", parents=[common])
    root.add_argument("--description", "--descripcion", action="store_true", default=argparse.SUPPRESS,
                      help="Mostra la descripció de cada tasca (amb list)")
    commands = root.add_subparsers(dest="command", title="ordres", metavar="ORDRE")
    aliases = {"list": "listar", "show": "ver", "projects": "proyectos",
               "catalogs": "catalogos", "check": "comprobar", "create": "crear",
               "edit": "editar", "comment": "comentar", "status": "estado"}

    def command(name, help_text):
        item = commands.add_parser(name, aliases=[aliases[name]] if name in aliases else [], help=help_text,
                                   description=help_text, parents=[common])
        item.set_defaults(command=name)
        return item

    listing = command("list", "Llista les tasques (per defecte: les meves tasques obertes)")
    listing.add_argument("--project", "--proyecto", help="ID o identificador del projecte")
    listing.add_argument("--status", "--estado", default="open", help="open, all, closed, nom o ID")
    listing.add_argument("--priority", "--prioridad", help="Nom o ID de la prioritat")
    listing.add_argument("--assignee", "--asignado", default="me", help="me, all, none o ID d’usuari")
    listing.add_argument("--description", "--descripcion", action="store_true", default=argparse.SUPPRESS,
                         help="Mostra la descripció de cada tasca")
    listing.add_argument("--search", help="Filtra per text al títol, la descripció o l’ID")
    project_cmd = command("project", "Cerca les tasques obertes d’un projecte")
    project_cmd.add_argument("project", help="ID o identificador del projecte")
    project_cmd.add_argument("query", nargs="*", metavar="TEXT",
                             help="Text opcional per filtrar per títol, descripció o ID")
    project_cmd.add_argument("--status", "--estado", default="open", help="open, all, closed, nom o ID")
    project_cmd.add_argument("--priority", "--prioridad", help="Nom o ID de la prioritat")
    project_cmd.add_argument("--assignee", "--asignado", default="all",
                             help="all, me, none o ID d’usuari (per defecte: all)")
    project_cmd.add_argument("--description", "--descripcion", action="store_true", default=argparse.SUPPRESS,
                             help="Mostra la descripció de cada tasca")
    calendar = command("calendar", "Mostra el calendari mensual de venciments")
    calendar.add_argument("--month", type=year_month, default=date.today().strftime("%Y-%m"),
                          metavar="AAAA-MM", help="Mes que es mostrarà (per defecte: el mes actual)")
    calendar.add_argument("--project", "--proyecto", help="ID o identificador del projecte")
    detail = command("show", "Mostra els detalls, els comentaris i els estats permesos")
    detail.add_argument("id", type=positive, help="ID de la tasca")
    command("projects", "Llista els projectes accessibles")
    catalogs = command("catalogs", "Mostra els estats, els tipus, les prioritats i els camps")
    catalogs.add_argument("--project", "--proyecto", help="Limita els tipus i els camps a aquest projecte")
    command("check", "Comprova la connexió i l’usuari autenticat")

    for name, help_text in [("create", "Crea una tasca"), ("edit", "Edita una tasca")]:
        item = command(name, help_text)
        if name == "create":
            item.add_argument("--project", "--proyecto", help="ID o identificador del projecte")
            item.add_argument("--interactive", action="store_true", help="Obre l’assistent encara que s’indiquin tots els camps")
            item.add_argument("--review", action="store_true", help="Proposa una revisió amb Codex abans de confirmar")
        else:
            item.add_argument("id", type=positive, help="ID de la tasca")
        item.add_argument("--title", "--titulo", help="Títol de la tasca")
        item.add_argument("--description", "--descripcion", help="Descripció de la tasca")
        item.add_argument("--tracker", "--tipo", default="Tasca" if name == "create" else None,
                          help="Nom o ID del tipus (per defecte: Tasca en crear)")
        item.add_argument("--priority", "--prioridad", help="Nom o ID de la prioritat")
        item.add_argument("--assignee", "--asignado", help="me, none o ID d’usuari")
        item.add_argument("--due-date", "--vencimiento", type=due_date, help='AAAA-MM-DD; "" elimina la data')
        item.add_argument("--progress", "--porcentaje", type=percentage, help="Percentatge completat (0–100)")
        item.add_argument("--field", "--campo", type=custom_field, action="append", help="ID=VALOR; es pot repetir")
        item.add_argument("--dry-run", action="store_true", help="Mostra la petició sense enviar-la")

    comment = command("comment", "Afegeix un comentari")
    comment.add_argument("id", type=positive, help="ID de la tasca")
    comment.add_argument("text", help="Text del comentari en català")
    comment.add_argument("--dry-run", action="store_true", help="Mostra la petició sense enviar-la")
    status = command("status", "Canvia a l’estat permès indicat")
    status.add_argument("id", type=positive, help="ID de la tasca")
    status.add_argument("name", help="Nom o ID de l’estat")
    status.add_argument("--dry-run", action="store_true", help="Mostra la petició sense enviar-la")
    review = command("review", "Revisa un esborrany amb Codex sense crear cap tasca")
    review.add_argument("--title", required=True, help="Títol de l’esborrany")
    review.add_argument("--description", default="", help="Descripció de l’esborrany")
    review.add_argument("--project", help="Projecte opcional per donar context a la revisió")
    return root


def assignee(value, client):
    value = {"yo": "me", "sin": "none"}.get(value, value)
    if value == "me":
        return client.current_user()["id"]
    if value == "none":
        return None
    if str(value).isdecimal() and int(value) > 0:
        return int(value)
    raise TaskError("Assignació no vàlida. Fes servir me, none o un ID d’usuari positiu.")


def issue_fields(args, client):
    fields = {}
    for argument, field in [("title", "subject"), ("description", "description"),
                            ("due_date", "due_date"), ("progress", "done_ratio")]:
        value = getattr(args, argument)
        if value is not None:
            if argument == "title" and not value.strip():
                raise TaskError("El títol no pot estar buit.")
            fields[field] = value
    if args.priority is not None:
        fields["priority_id"] = resolve(args.priority, client.priorities(), "Prioritat")
    if args.assignee is not None or args.command == "create":
        fields["assigned_to_id"] = assignee(args.assignee or "me", client)
    if args.tracker is not None or args.command == "create" or args.field:
        reference = args.project if args.command == "create" else client.issue(args.id)["project"]["id"]
        project = client.project(reference)
        if args.command == "create":
            fields["project_id"] = project["id"]
        if args.tracker is not None:
            fields["tracker_id"] = resolve(args.tracker, project.get("trackers", []), "Tipus")
        if args.field:
            allowed = {field["id"] for field in project.get("issue_custom_fields", [])}
            selected = {}
            for custom in args.field:
                if custom["id"] not in allowed:
                    raise TaskError(f"El camp {custom['id']} no està disponible en aquest projecte.")
                if custom["id"] in selected:
                    raise TaskError(f"Camp personalitzat duplicat: {custom['id']}.")
                selected[custom["id"]] = custom
            fields["custom_fields"] = list(selected.values())
    if not fields:
        raise TaskError("Indica almenys un camp per editar.")
    return fields


def issue_url(base_url, issue_id):
    return f"{base_url}/issues/{issue_id}"


def _filter_issues(issues, query):
    if not query:
        return issues
    text = " ".join(query) if isinstance(query, (list, tuple)) else str(query)
    terms = [normalize(term) for term in text.split() if term.strip()]
    if not terms:
        return issues
    filtered = []
    for issue in issues:
        haystack = normalize(
            f"#{issue.get('id') or ''} {issue.get('subject') or ''} {issue.get('description') or ''}"
        )
        if all(term in haystack for term in terms):
            filtered.append(issue)
    return filtered


def run(args, client):
    review_result = None
    if args.command == "review":
        from .review import review_draft

        project = client.project(args.project) if args.project else None
        return {"review": review_draft(args.title, args.description, project)}
    if args.command == "create":
        interactive = (args.interactive or args.project is None or args.title is None
                       or (args.review and not args.dry_run))
        if interactive:
            from .workflow import prepare_issue

            if not sys.stdin.isatty():
                raise TaskError("L’assistent requereix un terminal. Indica --project i --title; "
                                "per revisar sense terminal, fes servir review o --review --dry-run.")
            if not prepare_issue(args, client):
                return {"result": "cancelled"}
        elif args.review:
            from .review import review_draft

            review_result = review_draft(args.title, args.description or "", client.project(args.project))
            args.title = review_result["title"]
            args.description = review_result["description"]
    if args.command == "check":
        user = client.current_user()
        return {"url": client.config.url, "user": {
            key: user.get(key) for key in ("id", "login", "firstname", "lastname")
        }}
    if args.command == "projects":
        return {"projects": client.pages("/projects.json", "projects")}
    if args.command == "catalogs":
        result = {"statuses": client.statuses(), "priorities": client.priorities()}
        if args.project:
            project = client.project(args.project)
            result.update(trackers=project.get("trackers", []),
                          fields=project.get("issue_custom_fields", []))
        else:
            result["trackers"] = client.get("/trackers.json")["trackers"]
        return result
    if args.command == "show":
        return {"issue": client.issue(args.id)}
    if args.command in {"list", "project"}:
        states = {"open": "open", "all": "*", "closed": "closed",
                  "abiertos": "open", "todos": "*", "cerrados": "closed"}
        status = states.get(args.status)
        if status is None:
            status = resolve(args.status, client.statuses(), "Estat")
        assigned = {"me": "me", "none": "!*", "yo": "me", "sin": "!*"}.get(args.assignee)
        if assigned is None and args.assignee not in {"all", "todos"}:
            assigned = assignee(args.assignee, client)
        params = {"status_id": status, "assigned_to_id": assigned, "sort": "priority:desc,updated_on:desc"}
        project = None
        if args.project:
            project = client.project(args.project)
            params["project_id"] = project["id"]
        if args.priority:
            params["priority_id"] = resolve(args.priority, client.priorities(), "Prioritat")
        issues = client.pages("/issues.json", "issues", **params)
        query = args.query if args.command == "project" else args.search
        issues = _filter_issues(issues, query)
        enriched = [
            {**issue, "url": issue_url(client.config.url, issue["id"])} for issue in issues
        ]
        if args.command == "project":
            return {
                "project": {
                    "id": project["id"],
                    "identifier": project.get("identifier"),
                    "name": project.get("name"),
                },
                "total": len(enriched),
                "issues": enriched,
            }
        return {"total": len(enriched), "issues": enriched}
    if args.command == "calendar":
        params = {
            "status_id": "open",
            "assigned_to_id": "me",
            "sort": "due_date:asc,priority:desc",
        }
        if args.project:
            params["project_id"] = client.project(args.project)["id"]
        issues = client.pages("/issues.json", "issues", **params)
        year, month = (int(value) for value in args.month.split("-"))
        month_issues = []
        for issue in issues:
            try:
                due = date.fromisoformat(str(issue.get("due_date") or ""))
            except ValueError:
                continue
            if due.year == year and due.month == month:
                month_issues.append(issue)
        return {"month": args.month, "total": len(month_issues), "issues": month_issues}

    method = "PUT"
    path = f"/issues/{args.id}.json" if args.command != "create" else "/issues.json"
    if args.command in {"create", "edit"}:
        fields = issue_fields(args, client)
        if args.command == "create":
            method = "POST"
    elif args.command == "comment":
        if not args.text.strip():
            raise TaskError("El comentari no pot estar buit.")
        fields = {"notes": args.text}
    else:
        issue = client.issue(args.id)
        allowed = issue.get("allowed_statuses")
        if allowed is None:
            raise TaskError("Redmine no informa de les transicions permeses per a aquesta tasca.")
        fields = {"status_id": resolve(args.name, allowed, "Estat permès")}
    body = {"issue": fields}
    if args.dry_run:
        result = {"dry_run": True, "method": method, "path": path, "body": body}
        if review_result is not None:
            result["review"] = review_result
        return result
    response = client.request(method, path, body=body)
    issue_id = response["issue"]["id"] if args.command == "create" else args.id
    return {"result": "created" if args.command == "create" else "updated",
            "id": issue_id, "url": issue_url(client.config.url, issue_id)}


def safe_text(value):
    # Strip terminal control sequences from server-provided content.
    return "".join(c if c >= " " or c == "\n" else " " for c in str(value)).replace("\x7f", " ")


def named(value):
    return value.get("name", "—") if isinstance(value, dict) else value or "—"


def _styled_due(value, style):
    due = safe_text(value or "")
    if not due:
        return style.dim("sense data")
    try:
        parsed = date.fromisoformat(due)
    except ValueError:
        return due
    if parsed < date.today():
        return style.red(due)
    if parsed == date.today():
        return style.yellow(due)
    return due


def _created_date(value, style):
    raw = safe_text(value or "").strip()
    if not raw:
        return style.dim("—")
    day = raw[:10]
    try:
        date.fromisoformat(day)
        return day
    except ValueError:
        return raw


def _display_list(data, style, show_description=False, show_assignee=False, show_created=False):
    total = data["total"]
    count_label = f"{total} {'tasca' if total == 1 else 'tasques'}"
    if data.get("project"):
        print(style.heading(f"{safe_text(named(data['project']))} · {count_label}"))
    else:
        print(style.heading(count_label))
    if not data["issues"]:
        print(style.dim("No s’han trobat tasques."))
        return
    groups = {}
    for issue in data["issues"]:
        project = safe_text(named(issue.get("project")))
        groups.setdefault(project if project != "—" else "Sense projecte", []).append(issue)
    for project in sorted(groups, key=normalize):
        issues = groups[project]
        print()
        print(style.cyan(style.bold(f"▸ {project} · {len(issues)}")))
        if show_description:
            for issue in issues:
                meta_parts = [
                    style.bold(f"#{issue['id']}"),
                    style.status(safe_text(named(issue.get("status")))),
                    style.priority(safe_text(named(issue.get("priority")))),
                ]
                if show_assignee:
                    meta_parts.append(safe_text(named(issue.get("assigned_to"))))
                if show_created:
                    meta_parts.append(_created_date(issue.get("created_on"), style))
                meta_parts.extend([
                    _styled_due(issue.get("due_date"), style),
                    style.bold(safe_text(issue["subject"])),
                ])
                print("  ".join(meta_parts))
                if issue.get("url"):
                    print(f"  {safe_text(issue['url'])}")
                description = safe_text(issue.get("description") or "")
                if description.strip():
                    for line in description.splitlines():
                        print(f"  {line}")
                else:
                    print(f"  {style.dim('(buida)')}")
            continue
        rows = []
        for issue in issues:
            row = [
                style.bold(f"#{issue['id']}"),
                style.status(safe_text(named(issue.get("status")))),
                style.priority(safe_text(named(issue.get("priority")))),
            ]
            if show_assignee:
                row.append(safe_text(named(issue.get("assigned_to"))))
            if show_created:
                row.append(_created_date(issue.get("created_on"), style))
            row.extend([
                _styled_due(issue.get("due_date"), style),
                safe_text(issue["subject"]),
                safe_text(issue.get("url", "")),
            ])
            rows.append(row)
        headers = ["ID", "Estat", "Prioritat"]
        if show_assignee:
            headers.append("Assignat")
        if show_created:
            headers.append("Creada")
        headers.extend(["Venciment", "Títol", "Enllaç"])
        for line in render_table(headers, rows, style=style, flex_col=headers.index("Títol")):
            print(line)


def _display_calendar(data, style):
    year, month = (int(value) for value in data["month"].split("-"))
    month_names = [
        "gener", "febrer", "març", "abril", "maig", "juny",
        "juliol", "agost", "setembre", "octubre", "novembre", "desembre",
    ]
    task_label = "tasca" if data["total"] == 1 else "tasques"
    print(style.heading(f"{month_names[month - 1].capitalize()} {year} · {data['total']} {task_label}"))

    by_day = {}
    for issue in data["issues"]:
        due = str(issue.get("due_date") or "")
        try:
            due_day = date.fromisoformat(due)
        except ValueError:
            continue
        by_day.setdefault(due_day.day, []).append(issue)

    width = max(8, min(20, (terminal_width() - 12) // 7))
    weekdays = ["Dl", "Dt", "Dc", "Dj", "Dv", "Ds", "Dg"]
    print("  ".join(style.bold(pad_cell(day, width)) for day in weekdays))
    for week in calendar_module.Calendar(firstweekday=0).monthdayscalendar(year, month):
        cells = []
        for day in week:
            if not day:
                cells.append([""])
                continue
            issues = by_day.get(day, [])
            label = f"{day:02d}" + (f" · {len(issues)}" if issues else "")
            lines = [style.cyan(style.bold(label)) if issues else style.dim(label)]
            for issue in issues:
                text = truncate(f"#{issue['id']} {safe_text(issue.get('subject', ''))}", width)
                try:
                    overdue = date.fromisoformat(str(issue.get("due_date"))) < date.today()
                except ValueError:
                    overdue = False
                lines.append(style.red(text) if overdue else text)
            cells.append(lines)
        for row in range(max(len(cell) for cell in cells)):
            print("  ".join(
                pad_cell(cell[row] if row < len(cell) else "", width)
                for cell in cells
            ))

    if by_day:
        print()
        print(style.heading("Detall per data"))
        for day in sorted(by_day):
            issues = by_day[day]
            task_label = "tasca" if len(issues) == 1 else "tasques"
            print(style.cyan(f"{day:02d}-{month:02d}-{year} · {len(issues)} {task_label}"))
            for issue in issues:
                project = safe_text(named(issue.get("project")))
                status = style.status(safe_text(named(issue.get("status"))))
                priority = style.priority(safe_text(named(issue.get("priority"))))
                issue_id = style.bold(f"#{issue['id']}")
                print(f"  {issue_id} {status} {priority} "
                      f"{project} — {safe_text(issue.get('subject', ''))}")


def _display_show(issue, style):
    print(style.heading(safe_text(f"#{issue['id']} — {issue['subject']}")))
    print(style.rule())
    for label, key in [("Projecte", "project"), ("Estat", "status"), ("Tipus", "tracker"),
                       ("Prioritat", "priority"), ("Assignat", "assigned_to"),
                       ("Venciment", "due_date")]:
        value = safe_text(named(issue.get(key)))
        if key == "status":
            value = style.status(value)
        elif key == "priority":
            value = style.priority(value)
        print(f"  {style.dim(f'{label:<14}')} {value}")
    done = issue.get("done_ratio") or 0
    print(f"  {style.dim('Completat'.ljust(14))} {progress_bar(done, style=style)}")

    print("\n" + style.bold("Descripció"))
    print(style.rule(40))
    description = safe_text(issue.get("description") or "")
    print(description if description.strip() else style.dim("(buida)"))

    custom_fields = issue.get("custom_fields", [])
    if custom_fields:
        print("\n" + style.bold("Camps personalitzats"))
        print(style.rule(40))
        for field in custom_fields:
            val = safe_text(field.get("value") or "—")
            print(safe_text(f"  {style.dim(str(field['id']))} {field['name']}: {val}"))

    allowed = issue.get("allowed_statuses", [])
    if allowed:
        print("\n" + style.bold("Estats permesos"))
        print(style.rule(40))
        for status in allowed:
            print(safe_text(f"  {style.dim(str(status['id']))} {style.status(safe_text(status['name']))}"))

    journals = issue.get("journals", [])
    if journals:
        print("\n" + style.bold("Historial i comentaris"))
        print(style.rule(40))
        for journal in journals:
            header = safe_text(f"{journal.get('created_on', '')} — {named(journal.get('user'))}")
            print(style.info(style.bold(header)))
            if journal.get("notes"):
                for note_line in safe_text(journal["notes"]).splitlines():
                    print(f"  {note_line}")
            for detail in journal.get("details", []):
                old_v = safe_text(detail.get("old_value") or "—")
                new_v = safe_text(detail.get("new_value") or "—")
                print(safe_text(f"  {style.dim(detail.get('name', ''))}: {old_v} → {new_v}"))


def _display_projects(data, style):
    projects = data["projects"]
    print(style.heading(f"{len(projects)} {'projecte' if len(projects) == 1 else 'projectes'}"))
    if not projects:
        print(style.dim("No hi ha projectes disponibles."))
        return

    by_id = {project["id"]: project for project in projects}
    raw_parent_of = {}
    for project in projects:
        parent = project.get("parent")
        raw_parent_of[project["id"]] = (
            parent["id"] if isinstance(parent, dict) and parent.get("id") is not None else None
        )

    parent_of = {}
    for project in projects:
        pid = project["id"]
        parent_id = raw_parent_of[pid]
        if parent_id == pid:
            parent_id = None
        elif parent_id is not None:
            seen = {pid}
            current = parent_id
            while current in by_id:
                if current in seen:
                    parent_id = None
                    break
                seen.add(current)
                current = raw_parent_of[current]
        parent_of[pid] = parent_id

    children_by_parent = {}
    for project in projects:
        parent_id = parent_of[project["id"]]
        if parent_id is not None:
            children_by_parent.setdefault(parent_id, []).append(project)
    for children in children_by_parent.values():
        children.sort(key=lambda project: (normalize(project.get("name", "")), project["id"]))

    def _row(project, prefix=""):
        return [
            style.bold(str(project["id"])),
            style.cyan(safe_text(project.get("identifier", ""))),
            prefix + safe_text(project.get("name", "")),
        ]

    def _append_children(parent_id, indent, rows):
        children = children_by_parent.get(parent_id, [])
        for idx, child in enumerate(children):
            is_last = idx == len(children) - 1
            branch = "└─ " if is_last else "├─ "
            rows.append(_row(child, prefix=indent + branch))
            next_indent = indent + ("   " if is_last else "│  ")
            _append_children(child["id"], next_indent, rows)

    groups = []
    standalone = []
    for project in projects:
        pid = project["id"]
        if parent_of[pid] is None:
            if pid in children_by_parent:
                rows = [_row(project)]
                _append_children(pid, "", rows)
                groups.append((safe_text(project.get("name", "")), pid, rows))
            else:
                standalone.append(project)

    for parent_id, children in children_by_parent.items():
        if parent_id not in by_id:
            first_parent = children[0].get("parent")
            parent_name = (
                first_parent.get("name")
                if isinstance(first_parent, dict) and first_parent.get("name")
                else f"Projecte #{parent_id}"
            )
            rows = []
            for child in children:
                rows.append(_row(child))
                _append_children(child["id"], "", rows)
            groups.append((safe_text(parent_name), parent_id, rows))

    groups.sort(key=lambda group: (normalize(group[0]), group[1]))
    standalone.sort(key=lambda project: (normalize(project.get("name", "")), project["id"]))

    headers = ["ID", "Identificador", "Nom"]
    if not groups:
        rows = [_row(project) for project in standalone]
        for line in render_table(headers, rows, style=style, flex_col=2):
            print(line)
        return

    if standalone:
        groups.append(("Altres projectes", 0, [_row(project) for project in standalone]))

    for group_name, _, rows in groups:
        print()
        print(style.cyan(style.bold(f"▸ {group_name} · {len(rows)}")))
        for line in render_table(headers, rows, style=style, flex_col=2):
            print(line)


def display(data, command, show_description=False, show_assignee=None, show_created=None):
    style = Style(sys.stdout)
    if command == "list":
        _display_list(data, style, show_description=show_description,
                      show_assignee=bool(show_assignee),
                      show_created=bool(show_created))
    elif command == "project":
        _display_list(data, style, show_description=show_description,
                      show_assignee=True if show_assignee is None else show_assignee,
                      show_created=True if show_created is None else show_created)
    elif command == "calendar":
        _display_calendar(data, style)
    elif command == "projects":
        _display_projects(data, style)
    elif command == "show":
        _display_show(data["issue"], style)
    elif command == "catalogs":
        labels = {"statuses": "Estats", "priorities": "Prioritats",
                  "trackers": "Tipus", "fields": "Camps"}
        for group, items in data.items():
            print(style.heading(labels[group]))
            if not items:
                print(style.dim("  (cap)"))
                continue
            for item in items:
                item_id = style.dim(str(item["id"]).rjust(4))
                print(safe_text(f"  {item_id}  {item['name']}"))
    elif command == "review":
        proposal = data["review"]
        print(style.heading("Proposta de revisió"))
        print(style.rule(40))
        print(style.bold("Títol proposat: ") + safe_text(proposal["title"]))
        print("\n" + safe_text(proposal["description"]))
        for warning in proposal["warnings"]:
            print(style.warn(safe_text(f"Pendent de concretar: {warning}")))
    elif data.get("dry_run"):
        print(style.warn("Simulació: no s’ha enviat cap canvi a Redmine."))
        print(safe_text(json.dumps(data, ensure_ascii=False, indent=2)))
    elif command == "check":
        user = data["user"]
        print(style.ok(safe_text(f"Connexió correcta: {data['url']}")))
        full_name = f"{user.get('firstname') or ''} {user.get('lastname') or ''}".strip()
        user_id = style.dim(f"(ID {user['id']})")
        print(f"  {style.dim('Usuari:')} {safe_text(full_name)} {user_id}")
    elif "result" in data:
        if data["result"] == "cancelled":
            print(style.warn("Operació cancel·lada. No s’ha creat cap tasca."))
            return
        message = "Tasca creada" if data["result"] == "created" else "Tasca actualitzada"
        print(style.ok(safe_text(f"{message}: #{data['id']} — {data['url']}")))
    else:
        print(safe_text(json.dumps(data, ensure_ascii=False, indent=2)))


def main(argv=None):
    cli = parser()
    args = cli.parse_args(argv)
    if args.command is None:
        args = cli.parse_args([*(argv if argv is not None else sys.argv[1:]), "list"])
    try:
        client = None
        if args.command != "review" or args.project:
            config = Config.load(getattr(args, "env_file", None))
            client = RedmineClient(config)
        result = run(args, client)
        if getattr(args, "json", False):
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            show_description = args.command in {"list", "project"} and bool(getattr(args, "description", False))
            show_assignee = args.command == "project" or (
                args.command == "list" and getattr(args, "assignee", "me") not in {"me", "yo"}
            )
            display(result, args.command, show_description=show_description, show_assignee=show_assignee)
        return 0
    except TaskError as exc:
        message = str(exc)
        if "config" in locals():
            message = message.replace(config.token, "[ocult]")
        err_style = Style(sys.stderr)
        prefix = err_style.err("Error: ") if err_style.enabled else "Error: "
        print(prefix + safe_text(message), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nOperació interrompuda.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
