# -*- coding: utf-8 -*-
"""Guarda: nenhum modelo da suíte mostra o nome TÉCNICO (26/09/2026).

Sem `name`, `_rec_name` ou `_compute_display_name`, o Odoo exibe
"gz.clinica.paciente.convenio,132" em todo campo que aponta para o
registro. Este teste percorre os modelos da suíte (e os de terceiros que
mantemos) com um registro real e acusa qualquer um que caia nisso —
inclusive modelos que ainda não existem hoje.
"""
from odoo.tests import TransactionCase, tagged

PREFIXOS = ("gz.", "wl.", "ai.")


@tagged("post_install", "-at_install", "gz_nome_exibicao")
class TestNomeExibicao(TransactionCase):

    def test_nenhum_modelo_mostra_nome_tecnico(self):
        tecnicos = []
        for nome, Modelo in self.env.registry.items():
            if not nome.startswith(PREFIXOS) or Modelo._abstract \
                    or Modelo._transient or not Modelo._auto:
                continue
            try:
                rec = self.env[nome].sudo().with_context(
                    active_test=False).search([], limit=1)
                if not rec:
                    continue
                exibido = rec.display_name or ""
            except Exception:  # noqa: BLE001 — modelo que não lê sem contexto
                continue
            if exibido == "%s,%s" % (nome, rec.id):
                tecnicos.append(nome)
        self.assertFalse(
            tecnicos,
            "Modelos mostrando o nome técnico — dê a eles `name`, "
            "`_rec_name` ou `_compute_display_name` (gz_base.rotulo): %s"
            % ", ".join(sorted(tecnicos)))

    def test_carteirinha_na_consulta_e_legivel(self):
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        vinculo = Vinculo.sudo().search(
            [("numero_identificacao", "!=", False)], limit=1)
        if not vinculo:
            self.skipTest("base sem vínculo com carteirinha")
        self.assertIn(vinculo.numero_identificacao, vinculo.display_name)
        self.assertNotIn("gz.clinica", vinculo.display_name)
