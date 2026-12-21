import io
import os
import unittest
from unittest.mock import patch

from redmine_tasks.cli import display
from redmine_tasks.ui import Style, pad_cell, progress_bar, render_table, visible_len


class FakeTTY(io.StringIO):
    def isatty(self):
        return True


class UiTests(unittest.TestCase):
    def test_style_respects_tty_and_no_color(self):
        with patch.dict(os.environ, {}, clear=True):
            plain = Style(io.StringIO())
            tty = Style(FakeTTY())
            self.assertFalse(plain.enabled)
            self.assertEqual(plain.bold("hola"), "hola")
            self.assertTrue(tty.enabled)
            self.assertEqual(tty.bold("hola"), "\x1b[1mhola\x1b[0m")
            self.assertEqual(visible_len(tty.bold("hola")), 4)

        with patch.dict(os.environ, {"NO_COLOR": "1"}, clear=True):
            disabled = Style(FakeTTY())
            self.assertFalse(disabled.enabled)
            self.assertEqual(disabled.status("En procés"), "En procés")

    def test_progress_bar_clamps_and_renders(self):
        self.assertEqual(progress_bar(0), "[░░░░░░░░░░] 0%")
        self.assertEqual(progress_bar(50), "[█████░░░░░] 50%")
        self.assertEqual(progress_bar(140), "[██████████] 100%")
        self.assertEqual(progress_bar(None), "[░░░░░░░░░░] 0%")

    def test_render_table_aligns_ansi_and_truncates_on_tty(self):
        tty = Style(FakeTTY())
        with patch.dict(os.environ, {"FORCE_COLOR": "1"}, clear=True):
            tty = Style(FakeTTY())
        rows = [
            [tty.bold("#1"), tty.status("Nova"), "Títol molt llarg que s'ha de retallar"],
            [tty.bold("#20"), tty.status("Tancada"), "Curt"],
        ]
        lines = render_table(["ID", "Estat", "Títol"], rows, style=tty, flex_col=2, max_width=32)
        self.assertEqual(len(lines), 4)
        self.assertEqual(visible_len(lines[0]), visible_len(lines[1]))
        self.assertEqual(visible_len(lines[2]), visible_len(lines[3]))
        self.assertIn("…", lines[2])

    def test_pad_cell_accounts_for_ansi(self):
        tty = Style(FakeTTY())
        cell = tty.green("OK")
        self.assertEqual(visible_len(pad_cell(cell, 6)), 6)

    def test_display_list_and_show_plain_output(self):
        out = io.StringIO()
        with patch("sys.stdout", out), patch.dict(os.environ, {}, clear=True):
            display({
                "total": 1,
                "issues": [{
                    "id": 42,
                    "subject": "Revisar còpies",
                    "status": {"id": 1, "name": "Nova"},
                    "priority": {"id": 2, "name": "Normal"},
                    "project": {"id": 10, "name": "Infra"},
                    "due_date": None,
                }],
            }, "list")
            display({
                "issue": {
                    "id": 42,
                    "subject": "Revisar còpies",
                    "project": {"name": "Infra"},
                    "status": {"name": "Nova"},
                    "tracker": {"name": "Tasca"},
                    "priority": {"name": "Normal"},
                    "assigned_to": {"name": "Anna"},
                    "due_date": "2026-12-01",
                    "done_ratio": 40,
                    "description": "Detall",
                    "custom_fields": [],
                    "allowed_statuses": [],
                    "journals": [],
                }
            }, "show")
        text = out.getvalue()
        self.assertIn("1 tasca", text)
        self.assertIn("#42", text)
        self.assertIn("Revisar còpies", text)
        self.assertIn("[████░░░░░░] 40%", text)

    def test_display_list_with_description(self):
        out = io.StringIO()
        with patch("sys.stdout", out), patch.dict(os.environ, {}, clear=True):
            display({
                "total": 2,
                "issues": [
                    {
                        "id": 42,
                        "subject": "Revisar còpies",
                        "status": {"id": 1, "name": "Nova"},
                        "priority": {"id": 2, "name": "Normal"},
                        "project": {"id": 10, "name": "Infra"},
                        "due_date": None,
                        "description": "Primera línia\nSegona línia",
                    },
                    {
                        "id": 43,
                        "subject": "Sense text",
                        "status": {"id": 1, "name": "Nova"},
                        "priority": {"id": 2, "name": "Normal"},
                        "project": {"id": 10, "name": "Infra"},
                        "due_date": "2026-12-01",
                        "description": "",
                    },
                ],
            }, "list", show_description=True)
        text = out.getvalue()
        self.assertIn("#42", text)
        self.assertIn("  Primera línia", text)
        self.assertIn("  Segona línia", text)
        self.assertIn("#43", text)
        self.assertIn("  (buida)", text)

    def test_display_list_groups_tasks_by_project(self):
        out = io.StringIO()
        issues = [
            {"id": 42, "subject": "Revisar còpies", "status": {"name": "Nova"},
             "priority": {"name": "Normal"}, "project": {"name": "Zeta"}, "due_date": None},
            {"id": 43, "subject": "Actualitzar manual", "status": {"name": "En procés"},
             "priority": {"name": "Alta"}, "project": {"name": "Alfa"}, "due_date": "2026-12-01"},
            {"id": 44, "subject": "Validar còpies", "status": {"name": "Nova"},
             "priority": {"name": "Normal"}, "project": {"name": "Zeta"}, "due_date": None},
        ]
        with patch("sys.stdout", out), patch.dict(os.environ, {}, clear=True):
            display({"total": len(issues), "issues": issues}, "list")
        text = out.getvalue()
        self.assertLess(text.index("Alfa · 1"), text.index("Zeta · 2"))
        self.assertIn("Actualitzar manual", text)
        self.assertIn("Revisar còpies", text)
        self.assertNotIn("Projecte  Venciment", text)

    def test_display_month_calendar_and_due_task_details(self):
        out = io.StringIO()
        with patch("sys.stdout", out), patch.dict(os.environ, {}, clear=True):
            display({
                "month": "2024-02",
                "total": 1,
                "issues": [{
                    "id": 29,
                    "subject": "Revisar lliurament",
                    "due_date": "2024-02-29",
                    "status": {"name": "En procés"},
                    "priority": {"name": "Normal"},
                    "project": {"name": "Infra"},
                }],
            }, "calendar")
        text = out.getvalue()
        self.assertIn("Febrer 2024 · 1 tasca", text)
        self.assertIn("29", text)
        self.assertIn("#29", text)
        self.assertIn("Revisar lliurament", text)
        self.assertIn("Infra", text)

    def test_display_projects_groups_by_parent_hierarchy(self):
        projects = [
            {"id": 30, "identifier": "solo", "name": "Solitari"},
            {"id": 10, "identifier": "zeta", "name": "Zeta"},
            {"id": 12, "identifier": "zeta-b", "name": "Beta", "parent": {"id": 10, "name": "Zeta"}},
            {"id": 11, "identifier": "zeta-a", "name": "Alfa", "parent": {"id": 10, "name": "Zeta"}},
            {"id": 13, "identifier": "zeta-a1", "name": "Subalfa", "parent": {"id": 11, "name": "Alfa"}},
            {"id": 21, "identifier": "ext-b", "name": "Dos", "parent": {"id": 99, "name": "Extern"}},
            {"id": 20, "identifier": "ext-a", "name": "Un", "parent": {"id": 99, "name": "Extern"}},
            {"id": 22, "identifier": "ext-a1", "name": "Subun", "parent": {"id": 20, "name": "Un"}},
        ]
        out = io.StringIO()
        with patch("sys.stdout", out), patch.dict(os.environ, {}, clear=True):
            display({"projects": projects}, "projects")
        text = out.getvalue()
        self.assertIn("8 projectes", text)
        self.assertLess(text.index("▸ Extern · 3"), text.index("▸ Zeta · 4"))
        self.assertLess(text.index("▸ Zeta · 4"), text.index("▸ Altres projectes · 1"))
        self.assertIn("├─ Alfa", text)
        self.assertIn("│  └─ Subalfa", text)
        self.assertIn("└─ Beta", text)
        self.assertIn("└─ Subun", text)
        self.assertLess(text.index("Dos"), text.index("Un"))
        self.assertIn("Solitari", text)

    def test_display_projects_flat_when_no_hierarchy_and_empty(self):
        out = io.StringIO()
        with patch("sys.stdout", out), patch.dict(os.environ, {}, clear=True):
            display({"projects": [
                {"id": 2, "identifier": "zeta", "name": "Zeta"},
                {"id": 1, "identifier": "alfa", "name": "Alfa"},
            ]}, "projects")
        text = out.getvalue()
        self.assertIn("2 projectes", text)
        self.assertNotIn("Altres projectes", text)
        self.assertLess(text.index("Alfa"), text.index("Zeta"))

        empty = io.StringIO()
        with patch("sys.stdout", empty), patch.dict(os.environ, {}, clear=True):
            display({"projects": []}, "projects")
        self.assertIn("0 projectes", empty.getvalue())
        self.assertIn("No hi ha projectes disponibles.", empty.getvalue())

    def test_display_projects_handles_parent_cycles(self):
        projects = [
            {"id": 1, "identifier": "a", "name": "Alpha", "parent": {"id": 2, "name": "Beta"}},
            {"id": 2, "identifier": "b", "name": "Beta", "parent": {"id": 1, "name": "Alpha"}},
        ]
        out = io.StringIO()
        with patch("sys.stdout", out), patch.dict(os.environ, {}, clear=True):
            display({"projects": projects}, "projects")
        text = out.getvalue()
        self.assertIn("2 projectes", text)
        self.assertIn("Alpha", text)
        self.assertIn("Beta", text)

    def test_display_project_shows_heading_and_assignee_column(self):
        data = {
            "project": {"id": 10, "identifier": "infra", "name": "Infra"},
            "total": 2,
            "issues": [
                {
                    "id": 42,
                    "subject": "Revisar còpies",
                    "status": {"name": "Nova"},
                    "priority": {"name": "Normal"},
                    "assigned_to": {"name": "Anna"},
                    "created_on": "2026-11-15T09:30:00Z",
                    "project": {"name": "Infra"},
                    "due_date": None,
                },
                {
                    "id": 43,
                    "subject": "Actualitzar manual",
                    "status": {"name": "En procés"},
                    "priority": {"name": "Alta"},
                    "project": {"name": "Infra"},
                    "due_date": "2026-12-01",
                },
            ],
        }
        out = io.StringIO()
        with patch("sys.stdout", out), patch.dict(os.environ, {}, clear=True):
            display(data, "project")
        text = out.getvalue()
        self.assertIn("Infra · 2 tasques", text)
        self.assertIn("Assignat", text)
        self.assertIn("Creada", text)
        self.assertIn("2026-11-15", text)
        self.assertIn("Anna", text)
        self.assertIn("—", text)

        list_with_assignee = io.StringIO()
        with patch("sys.stdout", list_with_assignee), patch.dict(os.environ, {}, clear=True):
            display({"total": 2, "issues": data["issues"]}, "list", show_assignee=True)
        self.assertIn("Assignat", list_with_assignee.getvalue())

        list_default = io.StringIO()
        with patch("sys.stdout", list_default), patch.dict(os.environ, {}, clear=True):
            display({"total": 2, "issues": data["issues"]}, "list")
        self.assertNotIn("Assignat", list_default.getvalue())
        self.assertNotIn("Creada", list_default.getvalue())


if __name__ == "__main__":
    unittest.main()
