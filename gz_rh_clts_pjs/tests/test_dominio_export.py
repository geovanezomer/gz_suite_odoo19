# -*- coding: utf-8 -*-
"""O TXT da Domínio bate byte a byte com os exemplos do manual.

Os três exemplos vêm do manual oficial "Importação de Lançamentos"
da Domínio (competência 05/2006, funcionário 88, empresa 11):
  rubrica 37,  valor 33,33  → 1000000000882006050037110000033330000000011
  rubrica 40,  valor 14,66  → 1000000000882006050040110000014660000000011
  rubrica 8111, valor 166,78 → 1000000000882006058111110000166780000000011
"""
import base64
import io
import zipfile
from datetime import date

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_rh_clts_pjs")
class TestDominioExport(TransactionCase):

    def test_linha_bate_com_manual(self):
        F = self.env["gz.ponto.fechamento"]
        comp = date(2006, 5, 1)
        casos = (
            ("37", 33.33, "1000000000882006050037110000033330000000011"),
            ("40", 14.66, "1000000000882006050040110000014660000000011"),
            ("8111", 166.78,
             "1000000000882006058111110000166780000000011"),
        )
        for rubrica, valor, esperado in casos:
            linha = F._gz_linha_dominio("88", comp, rubrica, valor, "11")
            self.assertEqual(linha, esperado,
                             "Linha divergente do manual da Domínio")
            self.assertEqual(len(linha), 43)

    def test_zip_estruturado(self):
        Param = self.env["ir.config_parameter"].sudo()
        Param.set_param("gz_rh.dominio_rubrica_faltas", "0500")
        Param.set_param(
            "gz_rh.dominio_empresa_%s" % self.env.company.id, "77")

        emp = self.env["hr.employee"].create({
            "name": "Func Dominio",
            "company_id": self.env.company.id,
            "gz_codigo_dominio": "123",
        })
        f = self.env["gz.ponto.fechamento"].create({
            "employee_id": emp.id,
            "competencia": date(2026, 8, 1),
        })
        f.action_apurar()
        f.with_context(gz_fechar_parcial=True).action_fechar()
        self.assertGreater(f.horas_faltantes, 0)

        acao = f.action_gz_exportar_dominio()
        anexo_id = int(acao["url"].split("/")[-1].split("?")[0])
        anexo = self.env["ir.attachment"].browse(anexo_id)
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(anexo.datas)))
        nomes = z.namelist()

        self.assertIn("RESUMO.txt", nomes)
        pasta_txt = [n for n in nomes
                     if n.startswith("ARQUIVOS DOMINIO_08_2026/")]
        self.assertTrue(pasta_txt, "pasta de TXT ausente")
        conteudo = z.read(pasta_txt[0]).decode()
        self.assertIn("202608", conteudo)
        self.assertIn("0500", conteudo)
        # 43 chars por linha
        primeira = conteudo.splitlines()[0]
        self.assertEqual(len(primeira), 43)
        # termina com empresa 77 em 9 dígitos
        self.assertTrue(primeira.endswith("000000077"))

    def test_sem_rubrica_configurada_recusa(self):
        Param = self.env["ir.config_parameter"].sudo()
        for chave in ("he50", "he100", "noturno", "faltas"):
            Param.set_param("gz_rh.dominio_rubrica_%s" % chave, "")
        emp = self.env["hr.employee"].create({
            "name": "Func SemRubrica",
            "company_id": self.env.company.id})
        f = self.env["gz.ponto.fechamento"].create({
            "employee_id": emp.id,
            "competencia": date(2026, 8, 1)})
        from odoo.exceptions import UserError
        with self.assertRaises(UserError):
            f.action_gz_exportar_dominio()
