# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)

from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestWlGroupPoolSlug(TransactionCase):
    """Testa a geração do identificador de URL do funil — precisa ser
    sempre uma URL válida, mesmo com acento/espaço/maiúscula no nome."""

    def test_slug_generated_from_name(self):
        pool = self.env["wl.group.pool"].create({
            "name": "Turma Tesouro Direto — Agosto/2026",
        })
        self.assertTrue(pool.slug)
        # Só letras minúsculas, números e hífen — nada de espaço,
        # acento, barra ou travessão sobrevive.
        self.assertRegex(pool.slug, r"^[a-z0-9-]+$")

    def test_slug_not_overwritten_if_provided(self):
        pool = self.env["wl.group.pool"].create({
            "name": "Outro Funil",
            "slug": "meu-slug-customizado",
        })
        self.assertEqual(pool.slug, "meu-slug-customizado")

    def test_slugify_handles_accents(self):
        result = self.env["wl.group.pool"]._slugify("Ação de Verão!")
        self.assertEqual(result, "acao-de-verao")

    def test_slugify_empty_falls_back_to_default(self):
        result = self.env["wl.group.pool"]._slugify("")
        self.assertEqual(result, "funil")

    def test_group_count_and_total_members_start_at_zero(self):
        pool = self.env["wl.group.pool"].create({"name": "Funil Vazio"})
        self.assertEqual(pool.group_count, 0)
        self.assertEqual(pool.total_members, 0)
