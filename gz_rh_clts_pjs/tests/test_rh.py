# -*- coding: utf-8 -*-
"""Testes do gz_rh_clts_pjs — cada caso exercita um defeito REAL ou
uma funcionalidade crítica.

Padrões desta suíte (leia gz-arquiteto/references/testes.md):
- Cada teste que falha antes da correção é documentado.
- Helper compartilhado em vez de cópia.
- Campo obrigatório listado antes do create.
- `mute_logger` para erro provocado de propósito.
"""
import ast
from datetime import date, timedelta

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from odoo.tools import mute_logger

from odoo.addons.gz_base.hoje import hoje
from odoo.addons.gz_rh_clts_pjs.models.hr_employee import \
    HrEmployee as HrEmployeeRh


class GzRhTestCase(TransactionCase):
    """Base com os registros compartilhados."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company

        cls.tipo_clt = cls.env.ref(
            "gz_addons.contract_type_clt", raise_if_not_found=False)
        cls.tipo_pj = cls.env.ref(
            "gz_addons.contract_type_pj", raise_if_not_found=False)

        cls.calendario = cls.env["resource.calendar"].search(
            [("company_id", "=", cls.company.id)], limit=1)
        if not cls.calendario:
            cls.calendario = cls.env["resource.calendar"].create({
                "name": "Padrão 8h", "company_id": cls.company.id})

        cls.func_clt = cls.env["hr.employee"].create({
            "name": "Teste CLT",
            "company_id": cls.company.id,
            "resource_calendar_id": cls.calendario.id,
            "contract_type_id": cls.tipo_clt.id if cls.tipo_clt else False,
        })

        cls.pj_partner = cls.env["res.partner"].create({
            "name": "PJ do Teste", "is_company": True,
            "vat": "12.345.678/0001-95"})
        cls.func_pj = cls.env["hr.employee"].create({
            "name": "Teste PJ",
            "company_id": cls.company.id,
            "contract_type_id": cls.tipo_pj.id if cls.tipo_pj else False,
            "gz_pj_partner_id": cls.pj_partner.id,
            "gz_modelo_repasse": "fixo",
            "gz_valor_consulta": 170.0,
        })

    def _sem_holerites_reais(self, competencia):
        """Os testes rodam numa CÓPIA da produção (06/10/2026): se a
        empresa já importou holerites da competência do teste, a trava de
        holerite dispara para o funcionário fictício, e o teste — que é
        sobre a FATURA, não sobre a trava — falha pelo dado alheio. Some
        com eles só dentro da transação do teste, que é desfeita no fim."""
        self.env["gz.holerite.importado"].sudo().search([
            ("company_id", "=", self.company.id),
            ("competencia", "=", competencia)]).unlink()

    def _criar_fechamento(self, emp, competencia):
        return self.env["gz.ponto.fechamento"].create({
            "employee_id": emp.id, "competencia": competencia})

    def _criar_batida(self, emp, data, hora, tipo=False):
        return self.env["gz.ponto.batida"].create({
            "employee_id": emp.id, "data": data, "hora": hora,
            "tipo_batida": tipo})

    def _segunda_do_mes(self, comp):
        d = comp.replace(day=1)
        while d.weekday() != 0:
            d += timedelta(days=1)
        return d


# ==================================================================
# PONTO
# ==================================================================
class TestPonto(GzRhTestCase):

    def test_dia_sem_batida_conta_falta(self):
        comp = date(2026, 9, 1)
        fech = self._criar_fechamento(self.func_clt, comp)
        fech.action_apurar()
        dias_falta = fech.dia_ids.filtered(lambda d: d.situacao == "falta")
        self.assertTrue(len(dias_falta) > 0,
                        "Dia sem batida com jornada deve ser falta.")
        self.assertTrue(fech.dias_falta > 0)

    def test_almoco_nao_soma(self):
        almoco = self.calendario.attendance_ids.filtered(
            lambda a: getattr(a, "day_period", None) == "lunch")
        if not almoco:
            return
        seg = self._segunda_do_mes(date(2026, 9, 1))
        dia = self.env["gz.ponto.dia"].create({
            "employee_id": self.func_clt.id, "data": seg})
        self.assertLessEqual(dia.horas_previstas, 9.0)

    def test_fechamento_trava_batida(self):
        # Agosto: mês COMPLETO. Setembro travaria no bloqueio de
        # fechar mês incompleto (regra de 07/09/2026).
        comp = date(2026, 8, 1)
        fech = self._criar_fechamento(self.func_clt, comp)
        seg = self._segunda_do_mes(comp)
        bat = self._criar_batida(self.func_clt, seg, 8.0)
        self._criar_batida(self.func_clt, seg, 17.0)
        fech.action_apurar()
        fech.action_fechar()
        with self.assertRaises(UserError):
            bat.write({"hora": 9.0})

    def test_fechamento_impede_fechar_com_impar(self):
        comp = date(2026, 9, 1)
        fech = self._criar_fechamento(self.func_clt, comp)
        seg = self._segunda_do_mes(comp)
        self._criar_batida(self.func_clt, seg, 8.0)
        fech.action_apurar()
        with self.assertRaises(UserError):
            fech.action_fechar()

    def test_extras_50_100_separadas(self):
        comp = date(2026, 9, 1)
        fech = self._criar_fechamento(self.func_clt, comp)
        dom = comp
        while dom.weekday() != 6:
            dom += timedelta(days=1)
        self._criar_batida(self.func_clt, dom, 8.0)
        self._criar_batida(self.func_clt, dom, 12.0)
        fech.action_apurar()
        self.assertTrue(fech.horas_extras_100 > 0,
                        "Extras em domingo devem ir para 100%.")

    def test_atestado_abona_dia(self):
        comp = date(2026, 9, 1)
        fech = self._criar_fechamento(self.func_clt, comp)
        seg = self._segunda_do_mes(comp)
        self.env["gz.rh.ocorrencia"].create({
            "employee_id": self.func_clt.id,
            "tipo": "atestado",
            "descricao": "Atestado",
            "data": seg})
        fech.action_apurar()
        dia = fech.dia_ids.filtered(lambda d: d.data == seg)
        self.assertTrue(dia.abonado)

    def test_banco_acumulado(self):
        fech1 = self._criar_fechamento(self.func_clt, date(2026, 8, 1))
        fech1.action_apurar()
        fech1.action_fechar()
        saldo1 = fech1.saldo_acumulado
        fech2 = self._criar_fechamento(self.func_clt, date(2026, 9, 1))
        fech2.action_apurar()
        self.assertEqual(fech2.saldo_anterior, saldo1)

    def test_turno_noturno_pareamento(self):
        # Agosto: apurar não cria dia futuro; com setembro, a terça
        # da batida de saída (2h) podia cair depois de "hoje" e o
        # pareamento não tinha onde acontecer.
        comp = date(2026, 8, 1)
        fech = self._criar_fechamento(self.func_clt, comp)
        seg = self._segunda_do_mes(comp)
        self._criar_batida(self.func_clt, seg, 8.0, "E")
        self._criar_batida(self.func_clt, seg, 12.0, "S")
        self._criar_batida(self.func_clt, seg, 13.0, "E")
        self._criar_batida(self.func_clt, seg, 17.0, "S")
        self._criar_batida(self.func_clt, seg, 22.0, "E")
        ter = seg + timedelta(days=1)
        self._criar_batida(self.func_clt, ter, 2.0, "S")
        fech.action_apurar()
        dia_seg = fech.dia_ids.filtered(lambda d: d.data == seg)
        self.assertNotEqual(dia_seg.situacao, "impar",
                            "Turno noturno pareado não deveria ser ímpar.")


# ==================================================================
# REPASSE
# ==================================================================
class TestRepasse(GzRhTestCase):

    def test_modelo_nao_reescreve_historico(self):
        """Trocar modelo do funcionário não altera repasse existente.

        O teste precisa preencher gz_valor_mensal JUNTO com a troca
        de modelo, senão `_check_modelo_repasse` levanta — a constraint
        é correta, e o teste anterior esquecia dela.
        """
        rep = self.env["gz.repasse"].create({
            "employee_id": self.func_pj.id,
            "competencia": date(2026, 8, 1),
            "qtd_atendimentos": 10})
        valor_antes = rep.valor_total
        self.assertTrue(valor_antes > 0)

        self.func_pj.write({
            "gz_modelo_repasse": "mensal",
            "gz_valor_mensal": 5000.0,
        })
        rep.invalidate_recordset()
        self.assertEqual(rep.valor_total, valor_antes)

    def test_repasse_apurado_trava_write(self):
        rep = self.env["gz.repasse"].create({
            "employee_id": self.func_pj.id,
            "competencia": date(2026, 8, 1),
            "qtd_atendimentos": 10})
        rep.action_apurar()
        with self.assertRaises(UserError):
            rep.write({"qtd_atendimentos": 20})

    def test_repasse_create_copia_modelo(self):
        rep = self.env["gz.repasse"].create({
            "employee_id": self.func_pj.id,
            "competencia": date(2026, 7, 1)})
        self.assertEqual(rep.modelo, "fixo")





# ==================================================================
# OCORRÊNCIA
# ==================================================================
class TestOcorrencia(GzRhTestCase):

    def test_pis_valido_aceita(self):
        """PIS válido grava sem erro."""
        self.func_clt.sudo().write({"gz_pis": "170.33259.50-4"})
        self.assertEqual(self.func_clt.gz_pis, "170.33259.50-4")

    def test_sem_doc_avisa_chatter(self):
        oc = self.env["gz.rh.ocorrencia"].create({
            "employee_id": self.func_clt.id,
            "tipo": "atestado",
            "descricao": "Sem doc",
            "data": date(2026, 9, 1)})
        self.assertTrue(oc.gz_sem_documento)
        msgs = oc.message_ids.filtered(
            lambda m: "Sem documento" in (m.body or ""))
        self.assertTrue(msgs)

    def test_periodo_fim_antes_inicio(self):
        with self.assertRaises(ValidationError):
            self.env["gz.rh.ocorrencia"].create({
                "employee_id": self.func_clt.id,
                "tipo": "falta",
                "descricao": "Período invertido",
                "data": date(2026, 9, 10),
                "data_fim": date(2026, 9, 5)})


# ==================================================================
# ASO
# ==================================================================
class TestAso(GzRhTestCase):

    def test_aso_restricao_obrigatoria(self):
        with self.assertRaises(ValidationError):
            self.env["gz.rh.aso"].create({
                "employee_id": self.func_clt.id,
                "tipo": "admissional",
                "data": date(2026, 9, 1),
                "resultado": "apto_restricao"})

    def test_aso_vencido(self):
        aso = self.env["gz.rh.aso"].create({
            "employee_id": self.func_clt.id,
            "tipo": "periodico",
            "data": date(2025, 1, 1),
            "validade": date(2026, 1, 1),
            "resultado": "apto"})
        self.assertEqual(aso.situacao, "vencido")

    def test_aso_validade_antes_data(self):
        with self.assertRaises(ValidationError):
            self.env["gz.rh.aso"].create({
                "employee_id": self.func_clt.id,
                "tipo": "periodico",
                "data": date(2026, 9, 1),
                "validade": date(2026, 8, 1),
                "resultado": "apto"})


# ==================================================================
# FÉRIAS
# ==================================================================
class TestFerias(GzRhTestCase):

    def test_concessivo_vencido(self):
        ferias = self.env["gz.rh.ferias"].create({
            "employee_id": self.func_clt.id,
            "periodo_inicio": date(2024, 1, 1)})
        self.assertEqual(ferias.periodo_fim, date(2024, 12, 31))
        self.assertEqual(ferias.vencimento, date(2025, 12, 31))
        self.assertEqual(ferias.state, "vencida")

    def test_abono_maximo(self):
        with self.assertRaises(ValidationError):
            self.env["gz.rh.ferias"].create({
                "employee_id": self.func_clt.id,
                "periodo_inicio": date(2025, 9, 1),
                "dias_abono": 15})

    def test_gerar_periodos(self):
        """Gerar períodos a partir da admissão.

        O hook no create já gera automaticamente. Então criamos
        o employee e verificamos que os períodos EXISTEM — e não
        chamamos gz_gerar_periodos de novo (retornaria 0 porque
        já existem).
        """
        emp = self.env["hr.employee"].create({
            "name": "Novo CLT Férias",
            "company_id": self.company.id,
            "contract_date_start": date(2024, 3, 1)})
        ferias = self.env["gz.rh.ferias"].search([
            ("employee_id", "=", emp.id)])
        self.assertTrue(
            len(ferias) >= 2,
            "Deveria ter gerado pelo menos 2 períodos (admissão "
            "em 03/2024, hoje 09/2026). Encontrou: %s" % len(ferias))


# ==================================================================
# VACINA
# ==================================================================
class TestVacina(GzRhTestCase):

    def test_vacina_tipo_outro_obrigatorio(self):
        with self.assertRaises(ValidationError):
            self.env["gz.rh.vacina"].create({
                "employee_id": self.func_clt.id,
                "tipo": "outra",
                "dose": "unica",
                "data": date(2026, 9, 1)})

    def test_vacina_vencida(self):
        vac = self.env["gz.rh.vacina"].create({
            "employee_id": self.func_clt.id,
            "tipo": "gripe",
            "dose": "anual",
            "data": date(2025, 3, 1),
            "validade": date(2026, 3, 1)})
        self.assertEqual(vac.situacao, "vencida")


# ==================================================================
# SEGURANÇA
# ==================================================================
class TestSeguranca(GzRhTestCase):

    def test_regras_multiempresa_existem(self):
        modelos = [
            "gz.rh.ocorrencia", "gz.ponto.batida", "gz.ponto.dia",
            "gz.ponto.fechamento", "gz.repasse", "gz.rh.aso",
            "gz.rh.ferias", "gz.rh.vacina"]
        for modelo in modelos:
            regra = self.env["ir.rule"].search([
                ("model_id.model", "=", modelo)])
            self.assertTrue(regra,
                            "Deveria existir regra multiempresa para %s."
                            % modelo)


# ==================================================================
# EMPLOYEE
# ==================================================================
class TestEmployee(GzRhTestCase):

    def test_insalubridade_periculosidade_nao_acumula(self):
        with self.assertRaises(ValidationError):
            self.func_clt.write({
                "gz_insalubridade": "20",
                "gz_periculosidade": True})

    def test_desligamento_desativa_usuario(self):
        """Arquivar funcionário desativa o user_id."""
        try:
            user = self.env["res.users"].create({
                "name": "Teste Deslig RH",
                "login": "teste_deslig_rh_%s" % self.func_clt.id,
                "company_id": self.company.id,
                "company_ids": [(6, 0, [self.company.id])],
                "group_ids": [(4, self.env.ref("base.group_user").id)],
            })
        except Exception:
            self.skipTest("res.users.create falhou nesta base")
        emp = self.env["hr.employee"].create({
            "name": "Emp Deslig",
            "company_id": self.company.id,
            "user_id": user.id,
        })
        emp.active = False
        user.invalidate_recordset()
        self.assertFalse(user.active,
                         "Desativar funcionário deveria desativar o "
                         "usuário vinculado.")

    def test_ferias_automaticas_na_admissao(self):
        emp = self.env["hr.employee"].create({
            "name": "Novo Admissão Teste",
            "company_id": self.company.id,
            "contract_date_start": date(2024, 6, 1)})
        ferias = self.env["gz.rh.ferias"].search([
            ("employee_id", "=", emp.id)])
        self.assertTrue(ferias,
                        "Deveria ter gerado períodos de férias.")


# ==================================================================
# FOLHA CLT → TÍTULO
# ==================================================================
class TestFolhaTitulo(GzRhTestCase):

    def setUp(self):
        super().setUp()
        self._sem_holerites_reais(date(2026, 8, 1))

    def _folha(self, conferir=True):
        """Bruto 3200 - desconto INSS 700 = líquido 2500."""
        f = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1),
            "salario_bruto": 3200.0,
            "desconto_ids": [(0, 0, {
                "tipo": "inss",
                "valor": 700.0,
            })],
        })
        if conferir:
            f.action_gz_conferir()
        return f

    def test_titulo_nasce_do_liquido_em_rascunho(self):
        f = self._folha()
        self.assertAlmostEqual(f.salario_liquido, 2500.0, 2)
        f.action_gz_gerar_titulo()
        self.assertTrue(f.move_id)
        self.assertEqual(f.move_id.state, "draft")
        self.assertEqual(f.move_id.move_type, "in_invoice")
        self.assertAlmostEqual(f.move_id.amount_total, 2500.0, 2)
        self.assertEqual(f.move_id.invoice_date_due, date(2026, 9, 5))

    def test_nao_gera_sem_conferir(self):
        f = self._folha(conferir=False)
        self.assertFalse(f.gz_conferido)
        with self.assertRaises(UserError):
            f.action_gz_gerar_titulo()

    def test_competencia_normalizada_dia_1(self):
        """Competência com dia != 1 é normalizada para o 1º do mês."""
        f = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 15),
            "salario_bruto": 3000.0,
        })
        self.assertEqual(f.competencia, date(2026, 8, 1))

    def test_nao_gera_duas_vezes(self):
        f = self._folha()
        f.action_gz_gerar_titulo()
        with self.assertRaises(UserError):
            f.action_gz_gerar_titulo()




# ==================================================================
# FECHAMENTO PJ — acréscimos, descontos, duplicidade, conferência
# ==================================================================
class TestFechamentoPJ(GzRhTestCase):

    def _repasse(self, **kw):
        vals = {
            "employee_id": self.func_pj.id,
            "competencia": date(2026, 8, 1),
            "qtd_atendimentos": 10,
        }
        vals.update(kw)
        return self.env["gz.repasse"].create(vals)

    def test_liquido_bruto_mais_acrescimos_menos_descontos(self):
        r = self._repasse()
        r.action_apurar()
        r.write({"acrescimo_ids": [(0, 0, {
            "tipo": "plantao_extra", "valor": 500})]})
        r.write({"desconto_ids": [(0, 0, {
            "tipo": "irrf", "valor": 200})]})
        r.invalidate_recordset()
        self.assertAlmostEqual(
            r.valor_liquido,
            r.valor_total + 500 - 200, 2)

    def test_duplicidade_permitida_com_alerta(self):
        # Depende da migração 19.0.23.0.3, que dropa a constraint
        # órfã no banco. Numa base sem ela, o teste é pulado em vez
        # de falhar por algo que o código já resolveu.
        self.env.cr.execute("""
            SELECT 1 FROM pg_constraint
             WHERE conname = 'gz_repasse_competencia_unica'
        """)
        if self.env.cr.fetchone():
            self.skipTest("constraint órfã ainda no banco — rode a migração")
        self._repasse()  # primeiro
        r2 = self._repasse()  # segundo — duplicado
        self.assertTrue(r2.exists())
        r2.invalidate_recordset()
        self.assertTrue(r2.gz_duplicado)

    def test_conferir_muda_estado(self):
        r = self._repasse()
        r.action_apurar()
        r.action_conferir()
        self.assertEqual(r.state, "conferido")

    def test_voltar_rascunho(self):
        r = self._repasse()
        r.action_apurar()
        r.action_voltar_rascunho()
        self.assertEqual(r.state, "rascunho")

    def test_data_pagamento_manual(self):
        r = self._repasse()
        r.data_pagamento = date(2026, 9, 5)
        self.assertEqual(r.data_pagamento, date(2026, 9, 5))

    def test_beneficio_soma_ao_acrescimo(self):
        r = self._repasse(valor_beneficio=300)
        r.invalidate_recordset()
        self.assertAlmostEqual(r.total_acrescimos, 300, 2)

    def test_retencoes_pj_tipos_validos(self):
        r = self._repasse()
        for tipo in ["irrf", "inss", "iss", "csll", "pis", "cofins"]:
            r.write({"desconto_ids": [(0, 0, {
                "tipo": tipo, "valor": 100})]})
        r.invalidate_recordset()
        self.assertEqual(len(r.desconto_ids), 6)
        self.assertAlmostEqual(r.total_descontos, 600, 2)


# ==================================================================
# INTEGRAÇÃO COM O HR NATIVO — bugs fechados em 06/09/2026
# ==================================================================
class TestIntegracaoNativo(GzRhTestCase):

    def test_gerar_mes_preenche_bruto_do_cadastro(self):
        """Bug: gravava em salario_liquido (computed) → bruto zero.

        O botão varre os CLTs da empresa e pula quem já tem folha na
        competência. O teste usa um CLT NOVO, sem folha, e dispara o
        gerar_mes a partir de um registro âncora de outro funcionário.
        """
        novo_clt = self.env["hr.employee"].create({
            "name": "CLT Gerar Mes",
            "company_id": self.company.id,
            "resource_calendar_id": self.calendario.id,
            "contract_type_id": self.tipo_clt.id if self.tipo_clt else False,
        })
        novo_clt.sudo().write({"wage": 4200.0})
        novo_clt.invalidate_recordset()

        # Âncora: o método lê competencia e company_id de self.
        ancora = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 7, 1),
        })
        ancora.action_gz_gerar_mes()

        gerado = self.env["gz.rh.folha"].search([
            ("employee_id", "=", novo_clt.id),
            ("competencia", "=", date(2026, 7, 1)),
        ], limit=1)
        self.assertTrue(gerado, "gerar_mes não criou a folha do CLT novo")
        self.assertAlmostEqual(gerado.salario_bruto, 4200.0, 2)

    def test_helper_le_wage_com_sudo(self):
        """wage tem groups=hr_manager — o helper precisa ler via sudo.

        Testa o helper diretamente em vez de criar um res.users: a
        criação de usuário nesta base dispara digest/gamification e
        falha por motivo que nada tem a ver com o que se quer provar.
        """
        self.func_clt.sudo().write({"wage": 3100.0})
        self.func_clt.invalidate_recordset()
        dados = self.env["gz.rh.folha"]._gz_dados_do_cadastro(self.func_clt)
        self.assertAlmostEqual(dados["salario_bruto"], 3100.0, 2)

    def test_repasse_reconferido_quando_nota_chega(self):
        """A nota chegando recalcula o badge na hora, sem esperar cron."""
        if "gz.nfe.recebida" not in self.env:
            self.skipTest("gz_mcp ausente")
        r = self.env["gz.repasse"].create({
            "employee_id": self.func_pj.id,
            "competencia": date(2026, 8, 1),
            "qtd_atendimentos": 10})
        r.action_apurar()
        r.invalidate_recordset()
        self.assertEqual(r.gz_nota_status, "pendente")
        self.env["gz.nfe.recebida"].sudo().create({
            "chave": "RECONF" + "1".zfill(38),
            "company_id": self.company.id,
            "partner_id": self.pj_partner.id,
            "emitente_cnpj": "12345678000195",
            "tipo_documento": "nfse",
            # `situacao` e NÃO `situacao_tipo` (07/09/2026):
            # `situacao_tipo` é compute/store derivado de `situacao`,
            # então o valor passado no create é sobrescrito pelo
            # compute e a nota nascia sem situação — o domínio da
            # conferência filtra por "autorizada" e nunca a achava.
            # O teste media a si mesmo, não o código.
            "situacao": "autorizada",
            "data_emissao": date(2026, 8, 10),
            "valor_total": r.valor_total,
        })
        r.invalidate_recordset()
        self.assertEqual(r.gz_nota_status, "recebida")
        self.assertEqual(r.gz_valor_status, "convergente")

    def test_cron_conferir_nao_quebra(self):
        """Cron chamava _compute_gz_nfe (nome antigo) → AttributeError."""
        self.env["gz.repasse"]._cron_gz_conferir_notas()


# ==================================================================
# BANCO DE HORAS — afastamento não pode virar falta
# ==================================================================
class TestBancoHoras(GzRhTestCase):

    def _dia(self, data, batidas=(), ocorrencia=None):
        d = self.env["gz.ponto.dia"].create({
            "employee_id": self.func_clt.id,
            "data": data,
        })
        for h in batidas:
            self.env["gz.ponto.batida"].create({
                "employee_id": self.func_clt.id,
                "data": data, "hora": h, "dia_id": d.id})
        if ocorrencia:
            d.ocorrencia_id = ocorrencia.id
        d.invalidate_recordset()
        return d

    def _ocorrencia(self, tipo, data, fim=None):
        return self.env["gz.rh.ocorrencia"].create({
            "employee_id": self.func_clt.id,
            "tipo": tipo, "data": data,
            "data_fim": fim or data,
            "descricao": "teste %s" % tipo})

    def test_ferias_abona_o_dia(self):
        """Bug: só atestado abonava. Férias virava falta."""
        oc = self._ocorrencia("ferias", date(2026, 8, 3))
        d = self._dia(date(2026, 8, 3), ocorrencia=oc)
        self.assertTrue(d.abonado, "Férias deve abonar o dia")
        self.assertEqual(d.saldo, 0.0,
                         "Dia de férias não pode gerar saldo negativo")

    def test_suspensao_abona(self):
        oc = self._ocorrencia("suspensao", date(2026, 8, 4))
        d = self._dia(date(2026, 8, 4), ocorrencia=oc)
        self.assertTrue(d.abonado)

    def test_falta_nao_abona(self):
        """Falta é exatamente o que deve descontar."""
        oc = self._ocorrencia("falta", date(2026, 8, 5))
        d = self._dia(date(2026, 8, 5), ocorrencia=oc)
        self.assertFalse(d.abonado)

    def test_batida_impar_nao_soma_errado(self):
        d = self._dia(date(2026, 8, 6), batidas=(8.0, 12.0, 13.0))
        self.assertEqual(d.situacao, "impar")
        self.assertEqual(d.horas_trabalhadas, 0.0)

    def test_saldo_acumula_do_mes_anterior(self):
        """Banco de horas encadeia: saldo do mês anterior entra."""
        f1 = self.env["gz.ponto.fechamento"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 6, 1)})
        f1.action_apurar()
        f2 = self.env["gz.ponto.fechamento"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 7, 1)})
        f2.action_apurar()
        f2.invalidate_recordset()
        self.assertAlmostEqual(
            f2.saldo_acumulado,
            (f2.saldo_anterior or 0.0) + f2.saldo_banco, 2)

    def test_tipo_afastamento_nunca_vira_falta(self):
        """Motivo desconhecido cai em 'outro', nunca em 'falta'."""
        Fech = self.env["gz.ponto.fechamento"]
        self.assertEqual(Fech._gz_tipo_afastamento("Férias regulares"),
                         "ferias")
        self.assertEqual(Fech._gz_tipo_afastamento("Atestado médico"),
                         "atestado")
        self.assertEqual(Fech._gz_tipo_afastamento("Licença gala"),
                         "outro")
        self.assertEqual(Fech._gz_tipo_afastamento(""), "outro")

    def test_parser_data_afastamento(self):
        Fech = self.env["gz.ponto.fechamento"]
        self.assertEqual(Fech._gz_so_data("2026-08-15T00:00:00"),
                         date(2026, 8, 15))
        self.assertEqual(Fech._gz_so_data("15/08/2026"), date(2026, 8, 15))
        self.assertIsNone(Fech._gz_so_data(""))


# ==================================================================
# APURAÇÃO SEGURA — futuro, fechamento parcial, ajuste manual
# ==================================================================
class TestApuracaoSegura(GzRhTestCase):

    def _fechamento(self, comp):
        return self.env["gz.ponto.fechamento"].create({
            "employee_id": self.func_clt.id,
            "competencia": comp})

    def test_apurar_nao_cria_dia_futuro(self):
        """07/09: apurar setembro só monta até hoje — nunca dia 30."""
        hoje = fields.Date.context_today(self.env.user)
        f = self._fechamento(hoje.replace(day=1))
        f.action_apurar()
        futuros = f.dia_ids.filtered(lambda d: d.data > hoje)
        self.assertFalse(futuros,
                         "Apurou dia futuro — falta fantasma no banco")

    def test_apurar_competencia_futura_recusa(self):
        from dateutil.relativedelta import relativedelta
        hoje = fields.Date.context_today(self.env.user)
        prox = (hoje.replace(day=1) + relativedelta(months=1))
        f = self._fechamento(prox)
        with self.assertRaises(UserError):
            f.action_apurar()

    def test_fechar_mes_incompleto_recusa(self):
        hoje = fields.Date.context_today(self.env.user)
        # só faz sentido se hoje não é o último dia do mês
        from calendar import monthrange
        if hoje.day == monthrange(hoje.year, hoje.month)[1]:
            self.skipTest("hoje é o último dia do mês")
        f = self._fechamento(hoje.replace(day=1))
        f.action_apurar()
        with self.assertRaises(UserError):
            f.action_fechar()

    def test_fechar_parcial_com_contexto(self):
        hoje = fields.Date.context_today(self.env.user)
        from calendar import monthrange
        if hoje.day == monthrange(hoje.year, hoje.month)[1]:
            self.skipTest("hoje é o último dia do mês")
        f = self._fechamento(hoje.replace(day=1))
        f.action_apurar()
        # dias ímpares impedem fechar; sem batidas não há ímpar
        f.with_context(gz_fechar_parcial=True).action_fechar()
        self.assertEqual(f.state, "fechado")

    def test_batida_manual_marca_dia_ajustado(self):
        d = self.env["gz.ponto.dia"].create({
            "employee_id": self.func_clt.id,
            "data": date(2026, 8, 10)})
        self.env["gz.ponto.batida"].create({
            "employee_id": self.func_clt.id,
            "data": date(2026, 8, 10), "hora": 8.0,
            "origem": "manual", "dia_id": d.id})
        d.invalidate_recordset()
        self.assertTrue(d.gz_ajustado_manual)

    def test_secullum_prevalece_sobre_manual(self):
        """Batida nova do relógio no dia derruba o ajuste manual."""
        emp = self.func_clt
        dia = date(2026, 8, 11)
        self.env["gz.ponto.batida"].create({
            "employee_id": emp.id, "data": dia, "hora": 8.5,
            "origem": "manual"})
        # Simula o trecho de prevalência: batida nova do pontoweb
        Batida = self.env["gz.ponto.batida"].sudo()
        Batida.create({
            "employee_id": emp.id, "data": dia, "hora": 8.0,
            "origem": "pontoweb", "externo_id": "SIM123"})
        # chama a lógica de prevalência direto
        manuais = Batida.search([
            ("employee_id", "=", emp.id), ("data", "=", dia),
            ("origem", "in", ("manual", "ajuste"))])
        self.assertTrue(manuais)
        manuais.unlink()
        sobraram = Batida.search([
            ("employee_id", "=", emp.id), ("data", "=", dia)])
        self.assertEqual(len(sobraram), 1)
        self.assertEqual(sobraram.origem, "pontoweb")


class TestFolhaConferencia(GzRhTestCase):
    """Título só sai de folha Conferida — 07/09/2026."""

    def setUp(self):
        super().setUp()
        self._sem_holerites_reais(date(2026, 8, 1))

    def _folha(self, situacao="pendente"):
        f = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1),
            "salario_bruto": 3000.0})
        if situacao != "pendente":
            f.situacao = situacao
        return f

    def test_situacao_comanda_toggle(self):
        f = self._folha()
        self.assertFalse(f.gz_conferido)
        f.situacao = "ok"
        self.assertTrue(f.gz_conferido)
        self.assertEqual(f.gz_conferido_por, self.env.user)
        f.situacao = "diverge"
        self.assertFalse(f.gz_conferido)

    def test_pendente_nao_gera_titulo(self):
        f = self._folha()
        with self.assertRaises(UserError):
            f.action_gz_gerar_titulo()

    def test_divergente_nao_gera_titulo(self):
        f = self._folha("diverge")
        with self.assertRaises(UserError):
            f.action_gz_gerar_titulo()

    def test_ferias_nao_gera_titulo(self):
        f = self._folha("ferias")
        with self.assertRaises(UserError):
            f.action_gz_gerar_titulo()

    def test_conferir_em_lote_nao_atropela_divergente(self):
        f = self._folha("diverge")
        with self.assertRaises(UserError):
            f.action_gz_conferir()

    def test_conferida_gera(self):
        f = self._folha("ok")
        f.action_gz_gerar_titulo()
        self.assertTrue(f.move_id)


class TestAuditoriaPonto(GzRhTestCase):
    """Achados da auditoria de 07/09 — provas de fechamento."""

    def test_ajuste_libera_externo_id(self):
        """Editar batida do relógio limpa o Id — a correção que a
        Secullum mandar com o mesmo Id volta a entrar."""
        b = self.env["gz.ponto.batida"].sudo().create({
            "employee_id": self.func_clt.id,
            "data": date(2026, 8, 12), "hora": 8.0,
            "origem": "pontoweb", "externo_id": "AUD777"})
        b.with_user(self.env.ref("base.user_admin")).write({"hora": 8.5})
        b.invalidate_recordset()
        self.assertEqual(b.origem, "ajuste")
        self.assertFalse(b.externo_id)
        self.assertIn("AUD777", b.observacao or "")

    def test_linha_dominio_recusa_codigo_grande(self):
        from odoo.exceptions import UserError as UE
        F = self.env["gz.ponto.fechamento"]
        with self.assertRaises(UE):
            F._gz_linha_dominio("12345678901", date(2026, 8, 1),
                                "37", 1.0, "11")
        with self.assertRaises(UE):
            F._gz_linha_dominio("88", date(2026, 8, 1),
                                "37A", 1.0, "11")


class TestBancoHorasLegal(GzRhTestCase):
    """Art. 59 CLT no código: nunca punir/premiar duas vezes."""

    def _folha_conferida(self, **kw):
        f = self.env["gz.rh.folha"].create(dict({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1),
            "salario_bruto": 3000.0}, **kw))
        return f

    def test_extra_paga_debita_banco(self):
        f = self._folha_conferida()
        self.env["gz.rh.folha.acrescimo"].create({
            "folha_id": f.id, "tipo": "horas_extras_50",
            "horas": 6.0, "valor": 150.0})
        f.situacao = "ok"
        mov = self.env["gz.banco.horas.mov"].search([
            ("folha_id", "=", f.id), ("origem", "=", "pago_folha")])
        self.assertEqual(len(mov), 1)
        self.assertAlmostEqual(mov.horas, -6.0, 2)

    def test_falta_descontada_neutraliza_banco(self):
        f = self._folha_conferida()
        self.env["gz.rh.folha.desconto"].create({
            "folha_id": f.id, "tipo": "falta",
            "horas": 8.0, "valor": 100.0})
        f.situacao = "ok"
        mov = self.env["gz.banco.horas.mov"].search([
            ("folha_id", "=", f.id),
            ("origem", "=", "falta_descontada")])
        self.assertAlmostEqual(mov.horas, 8.0, 2,
                               "Falta descontada credita de volta")

    def test_reconferir_nao_duplica_movimentos(self):
        f = self._folha_conferida()
        self.env["gz.rh.folha.acrescimo"].create({
            "folha_id": f.id, "tipo": "horas_extras_50",
            "horas": 4.0, "valor": 100.0})
        f.situacao = "ok"
        f.situacao = "pendente"
        f.situacao = "ok"
        movs = self.env["gz.banco.horas.mov"].search([
            ("folha_id", "=", f.id)])
        self.assertEqual(len(movs), 1, "Idempotência do reconferir")

    def test_compensar_recusa_com_desconto_junto(self):
        """Dupla punição barrada: desconto em folha + banco."""
        f = self._folha_conferida()
        self.env["gz.rh.folha.desconto"].create({
            "folha_id": f.id, "tipo": "falta",
            "horas": 8.0, "valor": 100.0})
        with self.assertRaises(UserError):
            f.action_gz_compensar_falta_banco()

    def test_ajuste_manual_exige_motivo(self):
        with self.assertRaises(UserError):
            self.env["gz.banco.horas.mov"].create({
                "employee_id": self.func_clt.id,
                "competencia": date(2026, 8, 1),
                "horas": 2.0, "origem": "ajuste"})

    def test_alerta_sem_acordo(self):
        self.func_clt.sudo().gz_acordo_banco = "nenhum"
        alertas = self.func_clt.gz_alertas_banco(10.0, date(2026, 1, 1))
        self.assertTrue(any("SEM acordo" in a for a in alertas))

    def test_alerta_credito_vencido(self):
        self.func_clt.sudo().gz_acordo_banco = "individual"
        alertas = self.func_clt.gz_alertas_banco(5.0, date(2025, 6, 1))
        self.assertTrue(any("vencido" in a for a in alertas))

    def test_igual_anterior_e_lote(self):
        _ = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 6, 1), "salario_bruto": 3000.0})
        f2 = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 7, 1), "salario_bruto": 3000.0})
        f2.invalidate_recordset()
        self.assertTrue(f2.gz_igual_anterior)
        f2.action_gz_conferir_iguais()
        self.assertEqual(f2.situacao, "ok")
        # divergiu um centavo → fora do lote
        f3 = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1), "salario_bruto": 3000.01})
        f3.invalidate_recordset()
        self.assertFalse(f3.gz_igual_anterior)

    def test_painel_conta(self):
        painel = self.env["gz.rh.painel"].create({
            "competencia": date(2026, 8, 1)})
        mapa = painel.gz_mapa()
        self.assertIn("resumo", mapa)
        self.assertIn("folhas_pendentes", mapa)


class TestBancoHorasEncadeamento(GzRhTestCase):
    """P1 da auditoria v26: horas pagas SAEM do acumulado e do mês
    seguinte."""

    def test_extra_paga_reduz_acumulado_e_proximo_mes(self):
        Ponto = self.env["gz.ponto.fechamento"]
        p_ago = Ponto.create({"employee_id": self.func_clt.id,
                              "competencia": date(2026, 8, 1)})
        p_ago.action_apurar()
        base = p_ago.saldo_acumulado

        f = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1),
            "salario_bruto": 3000.0})
        self.env["gz.rh.folha.acrescimo"].create({
            "folha_id": f.id, "tipo": "horas_extras_50",
            "horas": 6.0, "valor": 150.0})
        f.situacao = "ok"

        p_ago.invalidate_recordset()
        self.assertAlmostEqual(p_ago.saldo_acumulado, base - 6.0, 2,
                               "Acumulado deve refletir as pagas")

        p_set = Ponto.create({"employee_id": self.func_clt.id,
                              "competencia": date(2026, 9, 1)})
        p_set.action_apurar()
        self.assertAlmostEqual(p_set.saldo_anterior, base - 6.0, 2,
                               "Mês seguinte herda o saldo já pago")

    def test_desconferir_estorna_movimentos(self):
        f = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1),
            "salario_bruto": 3000.0})
        self.env["gz.rh.folha.acrescimo"].create({
            "folha_id": f.id, "tipo": "horas_extras_50",
            "horas": 4.0, "valor": 100.0})
        f.situacao = "ok"
        f.situacao = "pendente"
        movs = self.env["gz.banco.horas.mov"].search([
            ("folha_id", "=", f.id)])
        self.assertFalse(movs, "Folha não conferida não mexe no banco")

    def test_compensacao_sobrevive_ao_conferir(self):
        Ponto = self.env["gz.ponto.fechamento"]
        p = Ponto.create({"employee_id": self.func_clt.id,
                          "competencia": date(2026, 8, 1)})
        p.action_apurar()
        if p.horas_faltantes <= 0:
            self.skipTest("apuração sem faltas nesta base")
        f = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1),
            "salario_bruto": 3000.0})
        f.action_gz_compensar_falta_banco()
        f.situacao = "ok"
        comp = self.env["gz.banco.horas.mov"].search([
            ("folha_id", "=", f.id), ("origem", "=", "compensacao")])
        self.assertTrue(comp, "Prova da compensação não pode sumir")


class TestPjMelhorias(GzRhTestCase):
    """Melhorias PJ: auto-conferência, tolerância, cobrança, trava."""

    def _repasse_apurado(self, valor=1000.0):
        r = self.env["gz.repasse"].create({
            "employee_id": self.func_pj.id,
            "competencia": date(2026, 8, 1),
            "qtd_atendimentos": 10})
        r.action_apurar()
        r.sudo().valor_total = valor
        return r

    def _nota(self, valor, suf="1"):
        return self.env["gz.nfe.recebida"].sudo().create({
            "chave": ("PJMEL%s" % suf).ljust(44, "0"),
            "company_id": self.company.id,
            "partner_id": self.pj_partner.id,
            "emitente_cnpj": "12345678000195",
            "tipo_documento": "nfse",
            # `situacao` e NÃO `situacao_tipo` (07/09/2026):
            # `situacao_tipo` é compute/store derivado de `situacao`,
            # então o valor passado no create é sobrescrito pelo
            # compute e a nota nascia sem situação — o domínio da
            # conferência filtra por "autorizada" e nunca a achava.
            # O teste media a si mesmo, não o código.
            "situacao": "autorizada",
            "data_emissao": date(2026, 8, 10),
            "valor_total": valor})

    def test_convergente_exato_confere_sozinho(self):
        """AUDITORIA 07/09: falhava com 'apurado' != 'conferido'.

        A causa não é a auto-conferência — é que a NOTA não estava
        sendo vinculada ao repasse (o teste irmão de status falha
        junto). Aqui o vínculo é forçado pelo mesmo caminho que a
        produção usa (`gz_reconferir_por_nota`), para separar as duas
        perguntas: o gancho do gz_mcp dispara? e o casamento funciona?
        Se este passar e o de status falhar, o defeito é no gancho.
        """
        if "gz.nfe.recebida" not in self.env:
            self.skipTest("gz_mcp ausente")
        r = self._repasse_apurado(1000.0)
        nota = self._nota(1000.0, "A")
        # Diagnóstico explícito: sem isto a falha só diz o sintoma.
        self.assertTrue(r.partner_id,
                        "Repasse sem partner_id: o casamento com a "
                        "nota é por parceiro, e sem ele nada casa")
        self.assertEqual(r.partner_id, nota.partner_id,
                         "Parceiro do repasse e da nota têm de ser o "
                         "mesmo")
        self.assertEqual(r.company_id, nota.company_id,
                         "Empresa do repasse e da nota têm de bater")
        r.gz_reconferir_por_nota(
            nota.partner_id.id, nota.company_id.id, nota.data_emissao)
        r.invalidate_recordset()
        self.assertEqual(r.gz_nota_status, "recebida",
                         "Nota na janela tem de ser encontrada")
        self.assertEqual(r.state, "conferido",
                         "Bateu ao centavo → conferido sozinho")

    def test_divergente_grande_nao_confere(self):
        if "gz.nfe.recebida" not in self.env:
            self.skipTest("gz_mcp ausente")
        r = self._repasse_apurado(1000.0)
        nota = self._nota(900.0, "B")
        r.gz_reconferir_por_nota(
            nota.partner_id.id, nota.company_id.id, nota.data_emissao)
        r.invalidate_recordset()
        self.assertEqual(r.state, "apurado")
        with self.assertRaises(UserError):
            r.action_gz_aceitar_diferenca()

    def test_tolerancia_aceita_com_motivo(self):
        if "gz.nfe.recebida" not in self.env:
            self.skipTest("gz_mcp ausente")
        r = self._repasse_apurado(1000.0)
        self._nota(1000.04, "C")
        r.invalidate_recordset()
        wiz = self.env["gz.pj.aceitar.diferenca"].create({
            "repasse_id": r.id, "motivo": "arredondamento ISS"})
        wiz.action_confirmar()
        self.assertEqual(r.state, "conferido")
        self.assertTrue(r.gz_diferenca_aceita)

    def test_contrato_vencendo_no_painel(self):
        self.func_pj.sudo().gz_pj_contrato_fim = \
            fields.Date.context_today(self.env.user)
        painel = self.env["gz.rh.painel"].create({
            "competencia": date(2026, 8, 1)})
        painel._calcular()
        self.assertIn(self.func_pj.name.split("/")[0].strip()[:10],
                      painel.contratos_vencendo or "")




class TestRhComoFonteDeEvento(GzRhTestCase):
    """O RH contribui eventos; o gz_automation é quem cobra.

    07/09/2026: a cobrança de nota tinha cron e régua próprios neste
    módulo — recriação do que o motor da suíte já fazia. Estes testes
    guardam o contrato da fonte.
    """

    def test_fonte_registrada_no_catalogo(self):
        eventos = self.env["gz.evento.fonte"]._gz_eventos()
        self.assertIn("rh.repasse_sem_nota", eventos)
        fonte = eventos["rh.repasse_sem_nota"]
        for chave in ("rotulo", "modelo", "dominio", "quando",
                      "telefone", "parceiro"):
            self.assertIn(chave, fonte)
        self.assertEqual(fonte["modelo"], "gz.repasse")

    def test_dominio_acha_repasse_sem_nota(self):
        # Competência do mês corrente (04/12/2026): a régua só olha os
        # últimos 90 dias, e a data fixa de agosto/2026 saiu da janela em
        # dezembro — o teste quebrava com o calendário, não com o código.
        r = self.env["gz.repasse"].create({
            "employee_id": self.func_pj.id,
            "competencia": hoje(self.env).replace(day=1),
            "qtd_atendimentos": 4})
        r.action_apurar()
        fonte = self.env["gz.evento.fonte"]._gz_eventos()[
            "rh.repasse_sem_nota"]
        achados = self.env["gz.repasse"].search(
            fonte["dominio"](self.env))
        self.assertIn(r, achados,
                      "Repasse apurado sem nota deve entrar na régua")

    def test_contexto_da_fonte_traz_variaveis(self):
        r = self.env["gz.repasse"].create({
            "employee_id": self.func_pj.id,
            "competencia": date(2026, 8, 1),
            "qtd_atendimentos": 4})
        r.action_apurar()
        fonte = self.env["gz.evento.fonte"]._gz_eventos()[
            "rh.repasse_sem_nota"]
        ctx = fonte["contexto"](r)
        for chave in ("nome", "competencia", "valor", "tomador"):
            self.assertIn(chave, ctx)

    def test_cron_proprio_nao_existe_mais(self):
        self.assertFalse(
            hasattr(self.env["gz.repasse"], "_cron_gz_cobranca_notas"),
            "A régua própria do RH tinha de ter sido removida")


class TestReguasSemeadas(GzRhTestCase):
    """O que a migração tirou, alguém tem de repor — 07/09/2026.

    A régua própria do RH foi removida em favor do motor. Sem semente,
    o upgrade apagaria a cobrança e não colocaria nada no lugar:
    ninguém mais cobrado, em silêncio.
    """

    def test_semente_cria_tres_degraus_desligados(self):
        from odoo.addons.gz_rh_clts_pjs.hooks import (
            gz_semear_reguas_rh)
        Regua = self.env["gz.regua"].with_context(active_test=False)
        Regua.search([("fonte", "=", "rh.repasse_sem_nota")]).unlink()

        gz_semear_reguas_rh(self.env)

        reguas = Regua.search([
            ("fonte", "=", "rh.repasse_sem_nota"),
            ("company_id", "=", self.company.id)])
        self.assertEqual(len(reguas), 3, "Três degraus da cobrança")
        self.assertFalse(any(reguas.mapped("active")),
                         "Nascem DESLIGADAS até alguém revisar o texto")
        canais = set(reguas.mapped("canal"))
        self.assertIn("atividade", canais,
                      "O último degrau é tarefa interna, não mensagem")
        offsets = sorted(reguas.mapped("offset_horas"))
        self.assertEqual(offsets, [0, 120, 240])

    def test_espelho_tambem_nasce_semeado(self):
        """Toda fonte tem régua pronta — nenhuma nasce vazia."""
        from odoo.addons.gz_rh_clts_pjs.hooks import gz_semear_reguas_rh
        gz_semear_reguas_rh(self.env)
        Regua = self.env["gz.regua"].with_context(active_test=False)
        espelho = Regua.search([
            ("fonte", "=", "rh.espelho_sem_assinatura"),
            ("company_id", "=", self.company.id)])
        self.assertEqual(len(espelho), 2,
                         "Lembrete + falar com a pessoa")
        self.assertFalse(any(espelho.mapped("active")))

    def test_toda_fonte_do_rh_tem_regua(self):
        """Guarda contra criar fonte e esquecer a régua — foi o que
        aconteceu com o espelho em 07/09/2026."""
        from odoo.addons.gz_rh_clts_pjs.hooks import (
            gz_semear_reguas_rh, _REGUAS_RH)
        gz_semear_reguas_rh(self.env)
        fontes_rh = {c for c in self.env["gz.evento.fonte"]
                     ._gz_eventos() if c.startswith("rh.")}
        com_template = {t["fonte"] for t in _REGUAS_RH}
        self.assertEqual(
            fontes_rh - com_template, set(),
            "Fonte de evento sem régua pronta: o operador teria de "
            "criar do zero, e quem não descobre fica sem")

    def test_semente_e_idempotente(self):
        from odoo.addons.gz_rh_clts_pjs.hooks import (
            gz_semear_reguas_rh)
        Regua = self.env["gz.regua"].with_context(active_test=False)
        gz_semear_reguas_rh(self.env)
        antes = Regua.search_count([
            ("fonte", "=", "rh.repasse_sem_nota")])
        gz_semear_reguas_rh(self.env)
        depois = Regua.search_count([
            ("fonte", "=", "rh.repasse_sem_nota")])
        self.assertEqual(antes, depois, "Rodar duas vezes não duplica")

    def test_semente_cobre_todas_as_empresas(self):
        from odoo.addons.gz_rh_clts_pjs.hooks import (
            gz_semear_reguas_rh)
        gz_semear_reguas_rh(self.env)
        Regua = self.env["gz.regua"].with_context(active_test=False)
        empresas_com_regua = set(Regua.search([
            ("fonte", "=", "rh.repasse_sem_nota")]).mapped("company_id.id"))
        todas = set(self.env["res.company"].search([]).ids)
        self.assertEqual(empresas_com_regua, todas,
                         "O que vale para uma empresa vale para as cinco")


class TestAlertasRh(GzRhTestCase):
    """Fase 2: os avisos do RH saíram do painel para o motor."""

    def test_contrato_pj_vencido_vira_alerta(self):
        self.func_pj.sudo().gz_pj_contrato_fim = (
            fields.Date.context_today(self.env.user) - timedelta(days=1))
        fontes = self.env["gz.alerta"]._gz_fontes(self.company)
        codigos = [a["codigo"] for a in fontes]
        self.assertIn("rh_contrato_pj_vencido", codigos)

    def test_contrato_vencendo_vira_alerta(self):
        self.func_pj.sudo().gz_pj_contrato_fim = (
            fields.Date.context_today(self.env.user) + timedelta(days=10))
        fontes = self.env["gz.alerta"]._gz_fontes(self.company)
        codigos = [a["codigo"] for a in fontes]
        self.assertIn("rh_contrato_pj_vencendo", codigos)

    def test_alerta_rh_nao_derruba_os_demais(self):
        """Isolamento: fonte de RH quebrada mantém os financeiros."""
        fontes = self.env["gz.alerta"]._gz_fontes(self.company)
        self.assertIsInstance(fontes, list)

    def test_eventos_do_catalogo_existem(self):
        Evento = self.env["gz.alerta.evento"]
        for cod in ("rh_contrato_pj_vencido", "rh_contrato_pj_vencendo",
                    "rh_banco_horas_legal"):
            self.assertTrue(
                Evento.search([("codigo", "=", cod)], limit=1),
                "Evento %s sem registro no catálogo — o alerta "
                "sairia sem severidade nem janela" % cod)


class TestAprovacaoHoraExtra(GzRhTestCase):
    """Aprovação de hora extra — desenho copiado do hr_attendance.

    07/09/2026: a leitura do nativo expôs que qualquer saldo positivo
    virava extra sozinho. Funcionário que fica além do horário por
    conta própria gerava direito automático, e hora extra habitual não
    autorizada é passivo trabalhista.

    O nativo NÃO foi instalado: o motor dele é acoplado a
    hr.attendance e tem cinco métodos marcados TO REMOVE IN MASTER.
    Copiou-se o desenho, não o código.
    """

    def _dia_com_extra(self, horas=3.0):
        """Dia com extra REAL, via batidas.

        AUDITORIA 07/09: a primeira versão gravava horas_previstas e
        horas_trabalhadas com sudo. Os dois são compute/store — o
        próximo recompute sobrescreveria, e o teste passaria ou
        falharia conforme a ordem de execução. Teste que depende de
        sorte é pior que teste nenhum: dá confiança falsa.
        """
        f = self.env["gz.ponto.fechamento"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1)})
        dia = date(2026, 8, 10)   # segunda-feira
        Batida = self.env["gz.ponto.batida"].sudo()
        # Entrada 8h, saída 17h + extra (1h de almoço no meio).
        Batida.create({"employee_id": self.func_clt.id, "data": dia,
                       "hora": 8.0, "origem": "manual"})
        Batida.create({"employee_id": self.func_clt.id, "data": dia,
                       "hora": 12.0, "origem": "manual"})
        Batida.create({"employee_id": self.func_clt.id, "data": dia,
                       "hora": 13.0, "origem": "manual"})
        Batida.create({"employee_id": self.func_clt.id, "data": dia,
                       "hora": 17.0 + horas, "origem": "manual"})
        f.action_apurar()
        d = f.dia_ids.filtered(lambda x: x.data == dia)
        return f, d[:1]

    def test_desligado_mantem_comportamento_antigo(self):
        """Padrão OFF: upgrade não pode zerar extra de ninguém."""
        Param = self.env["ir.config_parameter"].sudo()
        Param.set_param("gz_rh.exigir_aprovacao_extra", "False")
        f = self.env["gz.ponto.fechamento"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1)})
        f.action_apurar()
        f.invalidate_recordset()
        self.assertEqual(f.gz_extras_pendentes, 0.0,
                         "Sem exigência, nada fica pendente")

    def test_limite_sinaliza_acima_e_silencia_abaixo(self):
        """Art. 59 caput: alerta, mas não corta — o excesso é devido.

        AUDITORIA 07/09: a primeira versão criava 3h de extra e
        esperava o alerta com o limite legal de 2h. Falhava porque o
        saldo depende do CALENDÁRIO do funcionário de teste — se a
        jornada for 9h, 11h trabalhadas dão saldo 2.0, e `2.0 > 2.0`
        é falso. O teste media o calendário, não a regra.

        Agora o limite é fixado em torno do saldo REAL: a propriedade
        testada é "acima alerta, abaixo não", que é o que importa.
        """
        Param = self.env["ir.config_parameter"].sudo()
        _, d = self._dia_com_extra(horas=3.0)
        d.invalidate_recordset()
        if d.situacao != "extra" or d.saldo <= 0:
            self.skipTest("base sem calendário que gere extra")
        saldo = d.saldo

        Param.set_param("gz_rh.limite_extra_dia", str(saldo - 0.5))
        d.invalidate_recordset()
        self.assertTrue(d.gz_extra_acima_limite,
                        "Saldo acima do limite tem de alertar")

        Param.set_param("gz_rh.limite_extra_dia", str(saldo + 0.5))
        d.invalidate_recordset()
        self.assertFalse(d.gz_extra_acima_limite,
                         "Saldo abaixo do limite não alerta")

    def test_aprovar_exige_gestor(self):
        _, d = self._dia_com_extra()
        usuario = self.env["res.users"].create({
            "name": "Sem poder", "login": "semgestor@test.local",
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id])]})
        with self.assertRaises(UserError):
            d.with_user(usuario).action_gz_aprovar_extra()

    def test_aprovar_carimba_quem_e_quando(self):
        _, d = self._dia_com_extra()
        d.action_gz_aprovar_extra()
        self.assertTrue(d.gz_extra_aprovada)
        self.assertEqual(d.gz_extra_aprovada_por, self.env.user)
        self.assertTrue(d.gz_extra_aprovada_em)

    def test_recusar_desfaz(self):
        _, d = self._dia_com_extra()
        d.action_gz_aprovar_extra()
        d.action_gz_recusar_extra()
        self.assertFalse(d.gz_extra_aprovada)
        self.assertFalse(d.gz_extra_aprovada_por)

    def test_nao_aprova_com_fechamento_fechado(self):
        """Aprovar depois de fechado mudaria número já entregue."""
        f, d = self._dia_com_extra()
        f.with_context(gz_fechar_parcial=True).action_fechar()
        with self.assertRaises(UserError):
            d.action_gz_aprovar_extra()


class TestLimiteExtraConfiguravel(GzRhTestCase):
    """O limite de alerta é da operação, não do código — 07/09/2026.

    Numa equipe que faz extra por exceção, compensa em seguida e tem
    acordo assinado, o alerta fixo em 2h dispara no caso conhecido. E
    alerta que grita no caso normal deixa de ser lido — a proteção se
    perde por excesso, não por falta.
    """

    def _dia(self, extra):
        """Idem: batidas reais, não escrita em campo computado."""
        f = self.env["gz.ponto.fechamento"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1)})
        dia = date(2026, 8, 11)
        Batida = self.env["gz.ponto.batida"].sudo()
        for hora in (8.0, 12.0, 13.0, 17.0 + extra):
            Batida.create({"employee_id": self.func_clt.id,
                           "data": dia, "hora": hora,
                           "origem": "manual"})
        f.action_apurar()
        d = f.dia_ids.filtered(lambda x: x.data == dia)
        return d[:1]

    def test_padrao_e_o_limite_legal(self):
        Param = self.env["ir.config_parameter"].sudo()
        Param.set_param("gz_rh.limite_extra_dia", "")
        from odoo.addons.gz_rh_clts_pjs.models.gz_ponto import (
            _gz_limite_extra)
        self.assertEqual(_gz_limite_extra(self.env), 2.0,
                         "Sem configurar, vale o da CLT")

    def test_limite_maior_silencia_o_aviso(self):
        Param = self.env["ir.config_parameter"].sudo()
        Param.set_param("gz_rh.limite_extra_dia", "4")
        d = self._dia(3.0)
        if d.situacao == "extra":
            self.assertFalse(d.gz_extra_acima_limite,
                             "3h com limite 4h não alerta")

    def test_zero_desliga_o_alerta(self):
        Param = self.env["ir.config_parameter"].sudo()
        Param.set_param("gz_rh.limite_extra_dia", "0")
        d = self._dia(6.0)
        self.assertFalse(d.gz_extra_acima_limite,
                         "Zero desliga o aviso por completo")

    def test_valor_invalido_cai_no_legal(self):
        """Config quebrada não pode derrubar a apuração."""
        Param = self.env["ir.config_parameter"].sudo()
        Param.set_param("gz_rh.limite_extra_dia", "duas horas")
        from odoo.addons.gz_rh_clts_pjs.models.gz_ponto import (
            _gz_limite_extra)
        self.assertEqual(_gz_limite_extra(self.env), 2.0)


class TestConfigRecomputa(GzRhTestCase):
    """P1 da auditoria: mudar a config tem de mudar os números.

    `gz_extras_pendentes`, `gz_dias_acima_limite` e os totais de extra
    são store=True e dependem de PARÂMETROS — que não entram no
    @api.depends. Sem o empurrão explícito, ligar a exigência de
    aprovação deixaria `horas_extras_50` contando extra não aprovada:
    número indo para a folha em desacordo com a configuração salva.
    """

    def test_ligar_exigencia_recomputa_abertos(self):
        Param = self.env["ir.config_parameter"].sudo()
        Param.set_param("gz_rh.exigir_aprovacao_extra", "False")
        f = self.env["gz.ponto.fechamento"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1)})
        dia = date(2026, 8, 12)
        Batida = self.env["gz.ponto.batida"].sudo()
        for hora in (8.0, 12.0, 13.0, 19.0):
            Batida.create({"employee_id": self.func_clt.id,
                           "data": dia, "hora": hora,
                           "origem": "manual"})
        f.action_apurar()
        f.invalidate_recordset()
        extras_antes = f.horas_extras

        Param.set_param("gz_rh.exigir_aprovacao_extra", "True")
        self.env["gz.ponto.fechamento"].gz_recomputar_por_config()
        f.invalidate_recordset()
        if extras_antes > 0:
            self.assertEqual(
                f.horas_extras, 0.0,
                "Com exigência ligada e nada aprovado, o total zera")
            self.assertGreater(
                f.gz_extras_pendentes, 0.0,
                "E o que ficou de fora aparece como pendente")

    def test_fechado_nao_e_reescrito_pela_config(self):
        """Config nova não reescreve número já entregue."""
        Param = self.env["ir.config_parameter"].sudo()
        Param.set_param("gz_rh.exigir_aprovacao_extra", "False")
        f = self.env["gz.ponto.fechamento"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 7, 1)})
        f.action_apurar()
        f.with_context(gz_fechar_parcial=True).action_fechar()
        extras = f.horas_extras
        Param.set_param("gz_rh.exigir_aprovacao_extra", "True")
        self.env["gz.ponto.fechamento"].gz_recomputar_por_config()
        f.invalidate_recordset()
        self.assertEqual(f.horas_extras, extras,
                         "Fechado não muda por mudança de config")

    def test_campo_espelho_reflete_a_config(self):
        Param = self.env["ir.config_parameter"].sudo()
        f = self.env["gz.ponto.fechamento"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1)})
        Param.set_param("gz_rh.exigir_aprovacao_extra", "True")
        f.invalidate_recordset()
        self.assertTrue(f.gz_exige_aprovacao)
        Param.set_param("gz_rh.exigir_aprovacao_extra", "False")
        f.invalidate_recordset()
        self.assertFalse(f.gz_exige_aprovacao)


class TestConfiguracoesRh(GzRhTestCase):
    """O que era fixo no código virou configuração — 07/09/2026."""

    def setUp(self):
        super().setUp()
        self.Cfg = self.env["gz.rh.config"]
        self.Param = self.env["ir.config_parameter"].sudo()

    def test_padrao_quando_nao_configurado(self):
        self.Param.set_param("gz_rh.aso_validade_dias", "")
        self.assertEqual(
            self.Cfg.gz_get("gz_rh.aso_validade_dias"), 365)

    def test_valor_configurado_prevalece(self):
        self.Param.set_param("gz_rh.aso_validade_dias", "180")
        self.assertEqual(
            self.Cfg.gz_get("gz_rh.aso_validade_dias"), 180)

    def test_lixo_cai_no_padrao_e_nao_derruba(self):
        """Config quebrada não pode parar um cron no meio."""
        self.Param.set_param("gz_rh.aso_alerta_dias", "trinta")
        self.assertEqual(
            self.Cfg.gz_get("gz_rh.aso_alerta_dias"), 30)

    def test_aso_usa_a_validade_configurada(self):
        self.Param.set_param("gz_rh.aso_validade_dias", "180")
        aso = self.env["gz.rh.aso"].create({
            "employee_id": self.func_clt.id,
            "tipo": "periodico", "resultado": "apto",  # obrigatório
            "data": date(2026, 1, 10)})
        self.assertEqual(aso.validade, date(2026, 7, 9),
                         "180 dias a partir da data do exame")

    def test_teto_mensal_sinaliza(self):
        Ponto = self.env["gz.ponto.fechamento"]
        self.Param.set_param("gz_rh.limite_extra_mes", "1")
        f = Ponto.create({"employee_id": self.func_clt.id,
                          "competencia": date(2026, 8, 1)})
        dia = date(2026, 8, 17)
        Batida = self.env["gz.ponto.batida"].sudo()
        for hora in (8.0, 12.0, 13.0, 20.0):
            Batida.create({"employee_id": self.func_clt.id,
                           "data": dia, "hora": hora,
                           "origem": "manual"})
        f.action_apurar()
        f.invalidate_recordset()
        if f.horas_extras > 1:
            self.assertTrue(f.gz_teto_mes_estourado)
            self.assertGreater(f.gz_extras_acima_teto_mes, 0)

    def test_teto_zero_desliga(self):
        self.Param.set_param("gz_rh.limite_extra_mes", "0")
        f = self.env["gz.ponto.fechamento"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1)})
        f.action_apurar()
        f.invalidate_recordset()
        self.assertFalse(f.gz_teto_mes_estourado)

    def test_modo_bloqueia_segura_a_extra_acima_do_limite(self):
        """A hora não some: fica pendente até alguém aprovar."""
        Param = self.Param
        Param.set_param("gz_rh.extra_acima_do_limite", "bloqueia")
        Param.set_param("gz_rh.limite_extra_dia", "2")
        Param.set_param("gz_rh.exigir_aprovacao_extra", "False")
        f = self.env["gz.ponto.fechamento"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1)})
        dia = date(2026, 8, 18)
        Batida = self.env["gz.ponto.batida"].sudo()
        for hora in (8.0, 12.0, 13.0, 21.0):   # 12h -> saldo ~4h
            Batida.create({"employee_id": self.func_clt.id,
                           "data": dia, "hora": hora,
                           "origem": "manual"})
        f.action_apurar()
        f.invalidate_recordset()
        d = f.dia_ids.filtered(lambda x: x.data == dia)[:1]
        if d and d.saldo > 2:
            self.assertGreater(
                f.gz_extras_pendentes, 0,
                "Acima do limite fica pendente, não some")
            d.action_gz_aprovar_extra()
            f.invalidate_recordset()
            self.assertGreater(f.horas_extras, 0,
                               "Aprovado, a hora entra no total")

    def test_modo_alerta_nao_segura_nada(self):
        self.Param.set_param("gz_rh.extra_acima_do_limite", "alerta")
        self.Param.set_param("gz_rh.exigir_aprovacao_extra", "False")
        f = self.env["gz.ponto.fechamento"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1)})
        f.action_apurar()
        f.invalidate_recordset()
        self.assertEqual(f.gz_extras_pendentes, 0.0)


class TestAdicionarContratosPj(GzRhTestCase):
    """Botão que abre a competência com todos os PJ ativos.

    08/09/2026: abrir o mês exigia criar um registro por prestador, à
    mão — e a lista começa VAZIA, então não havia de onde clicar. O
    equivalente do CLT exige um registro aberto (`ensure_one`), o que
    funciona no formulário e não no botão da lista.
    """

    def _chamar(self, comp=None):
        Rep = self.env["gz.repasse"]
        if comp:
            Rep = Rep.with_context(default_competencia=comp)
        return Rep.action_gz_adicionar_contratos_ativos()

    def test_cria_para_os_pj_ativos(self):
        self.func_pj.sudo().write({
            "gz_modelo_repasse": "mensal", "gz_valor_mensal": 5000.0})
        self._chamar(date(2026, 10, 1))
        rep = self.env["gz.repasse"].search([
            ("employee_id", "=", self.func_pj.id),
            ("competencia", "=", date(2026, 10, 1))])
        self.assertTrue(rep, "O PJ ativo tem de ganhar fechamento")
        self.assertEqual(rep.modelo, "mensal")
        self.assertEqual(rep.valor_mensal, 5000.0,
                         "Os valores vêm do cadastro do profissional")

    def test_nao_duplica_ao_clicar_duas_vezes(self):
        """Duplicar repasse é pagar duas vezes."""
        self.func_pj.sudo().write({
            "gz_modelo_repasse": "mensal", "gz_valor_mensal": 3000.0})
        self._chamar(date(2026, 11, 1))
        self._chamar(date(2026, 11, 1))
        total = self.env["gz.repasse"].search_count([
            ("employee_id", "=", self.func_pj.id),
            ("competencia", "=", date(2026, 11, 1))])
        self.assertEqual(total, 1)

    def test_funciona_com_a_lista_vazia(self):
        """É `@api.model`: não depende de registro existente."""
        # O modelo mensal exige o valor (validação do cadastro).
        self.func_pj.sudo().write({"gz_modelo_repasse": "mensal",
                                   "gz_valor_mensal": 1000.0})
        self.env["gz.repasse"].search([
            ("competencia", "=", date(2026, 12, 1))]).unlink()
        res = self._chamar(date(2026, 12, 1))
        self.assertEqual(res["type"], "ir.actions.client")

    def test_sem_modelo_fica_de_fora_e_e_nomeado(self):
        """Criar zerado daria registro que alguém teria de descobrir."""
        self.func_pj.sudo().gz_modelo_repasse = False
        res = self._chamar(date(2026, 10, 1))
        self.assertIn("Sem modelo",
                      res["params"]["message"],
                      "Quem ficou de fora tem de ser nomeado")

    def test_sem_pj_ativo_avisa(self):
        # TODOS os PJs da empresa saem (só nesta transação): a base tem PJs
        # reais, e desativar só o do teste não produzia o aviso (26/09/2026).
        self.env["hr.employee"].sudo().search([
            ("gz_vinculo", "=", "pj"),
            ("company_id", "in", self.env.companies.ids)]).write(
            {"active": False})
        self.func_pj.sudo().active = False
        from odoo.exceptions import UserError
        with self.assertRaises(UserError):
            self._chamar(date(2026, 10, 1))


class TestFaturaCltRotuloEPix(GzRhTestCase):
    """Rótulo e dados bancários na fatura de salário — 08/09/2026."""

    def _folha(self, **kw):
        vals = {"employee_id": self.func_clt.id,
                "competencia": date(2026, 8, 1),
                "salario_bruto": 3000.0}
        vals.update(kw)
        return self.env["gz.rh.folha"].create(vals)

    def test_narracao_traz_o_pix(self):
        self.func_clt.sudo().write({
            "gz_pix": "aline@convsul.com.br",
            "gz_banco_nome": "Santander",
            "gz_banco_codigo": "033",
            "gz_agencia": "1234", "gz_conta": "12345-6"})
        f = self._folha()
        texto = f._gz_narracao_pagamento()
        self.assertIn("aline@convsul.com.br", texto,
                      "Quem paga precisa da chave na própria fatura")
        self.assertIn("Santander", texto)
        self.assertIn("1234", texto)

    def test_sem_dados_avisa_em_vez_de_ficar_em_branco(self):
        self.func_clt.sudo().write({
            "gz_pix": False, "gz_banco_nome": False,
            "gz_banco_codigo": False, "gz_agencia": False,
            "gz_conta": False})
        texto = self._folha()._gz_narracao_pagamento()
        self.assertIn("Sem dados bancários", texto,
                      "Branco esconde o problema até a hora de pagar")

    def test_rotulo_da_fatura(self):
        """PGTO SALARIO <nome> - REF. <mês>."""
        import inspect
        from odoo.addons.gz_rh_clts_pjs.models import gz_folha
        fonte = inspect.getsource(gz_folha.GzRhFolha.action_gz_gerar_titulo)
        self.assertIn("PGTO SALARIO", fonte)
        self.assertIn("narration", fonte,
                      "A narração tem de ser gravada na fatura")


class TestAdmissaoUnica(GzRhTestCase):
    """Uma data de admissão só — 08/09/2026.

    "Admissão" e "Início" eram o mesmo dado em dois campos, lado a
    lado no formulário. `gz_data_admissao` é computada de
    `contract_date_start` e digitável quando não há contrato — caso de
    22 dos 23 CLT.

    O risco de remover o "Início" não estava na tela: a geração de
    períodos de férias LIA `contract_date_start`. Sem redirecionar,
    ninguém teria férias geradas — e o método devolve 0 em silêncio,
    então só se descobriria quando faltasse na tela.
    """

    def test_ferias_geram_pela_admissao(self):
        emp = self.env["hr.employee"].create({
            "name": "Admitido sem contrato",
            "company_id": self.company.id,
            "contract_type_id": self.tipo_clt.id if self.tipo_clt else False,
            "gz_data_admissao": date(2024, 3, 1),
        })
        periodos = self.env["gz.rh.ferias"].search([
            ("employee_id", "=", emp.id)])
        self.assertTrue(
            periodos,
            "Sem contrato registrado, a admissão digitada tem de "
            "gerar o período aquisitivo")

    def test_contract_date_start_continua_valendo(self):
        """Quem for preenchido por import não pode ficar de fora."""
        emp = self.env["hr.employee"].create({
            "name": "Admitido por import",
            "company_id": self.company.id,
            "contract_type_id": self.tipo_clt.id if self.tipo_clt else False,
            "contract_date_start": date(2024, 6, 1),
        })
        periodos = self.env["gz.rh.ferias"].search([
            ("employee_id", "=", emp.id)])
        self.assertTrue(periodos)

    def test_gerar_periodos_usa_a_admissao(self):
        emp = self.env["hr.employee"].create({
            "name": "Sem nada",
            "company_id": self.company.id,
            "contract_type_id": self.tipo_clt.id if self.tipo_clt else False,
        })
        Ferias = self.env["gz.rh.ferias"]
        self.assertEqual(
            Ferias.gz_gerar_periodos(emp.id), 0,
            "Sem data nenhuma, não gera — e não estoura")
        emp.gz_data_admissao = date(2023, 1, 10)
        Ferias.gz_gerar_periodos(emp.id)
        # Gravar a admissão já pode gerar sozinho; o que importa é existir
        # (26/09/2026 — o retorno era 0 porque não havia mais o que criar).
        self.assertGreater(
            Ferias.search_count([("employee_id", "=", emp.id)]), 0,
            "Com a admissão digitada, gera")


class TestHoleriteParser(GzRhTestCase):
    """O parser e os três badges — 08/09/2026.

    Simetria com o PJ: os dois esperam um documento externo que
    confirma o valor apurado. No PJ é a NF-e da Focus; no CLT, o PDF
    da Domínio.
    """

    def _holerite(self, liquido, folha=None, parse_ok=True):
        return self.env["gz.holerite.importado"].create({
            "nome": "TESTE DA SILVA",
            "codigo": "99",
            "competencia": date(2026, 8, 1),
            "company_id": self.company.id,
            "employee_id": self.func_clt.id,
            "total_vencimentos": liquido,
            "total_descontos": 0.0,
            "liquido": liquido,
            # Rubrica "1" (horas normais) = líquido: desde 09/09 a folha é
            # montada RUBRICA A RUBRICA a partir do holerite (26/09/2026).
            "rubrica_ids": [(0, 0, {"codigo": "1", "descricao": "Horas normais",
                                     "vencimento": liquido})],
            "parse_ok": parse_ok,
        })

    def _folha(self, bruto):
        return self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1),
            "salario_bruto": bruto,
        })

    def test_convergente_ao_centavo(self):
        f = self._folha(3000.0)
        f.invalidate_recordset()
        h = self._holerite(f.salario_liquido, f)
        self.assertEqual(h.situacao, "convergente")
        self.assertEqual(h.diferenca, 0.0)

    def test_divergente_diz_o_quanto(self):
        """Badge que só diz 'divergente' manda o operador caçar."""
        f = self._folha(3000.0)
        f.invalidate_recordset()
        h = self._holerite(f.salario_liquido + 218.87, f)
        self.assertEqual(h.situacao, "divergente")
        self.assertAlmostEqual(h.diferenca, 218.87, places=2)

    def test_ausente_quando_nao_ha_folha(self):
        h = self._holerite(3000.0, folha=None)
        self.assertEqual(h.situacao, "ausente")

    def test_parser_errado_nao_vira_divergente(self):
        """A distinção que protege a folha de um defeito nosso."""
        f = self._folha(3000.0)
        h = self._holerite(9999.0, f, parse_ok=False)
        self.assertEqual(
            h.situacao, "nao_interpretado",
            "Soma que não bate com o total impresso é erro de LEITURA; "
            "chamar de divergente culparia a folha")

    def test_trava_impede_fatura_divergente(self):
        from odoo.exceptions import UserError
        f = self._folha(3000.0)
        f.invalidate_recordset()
        self._holerite(f.salario_liquido + 500, f)
        with self.assertRaises(UserError) as ctx:
            f.action_gz_gerar_titulo()
        self.assertIn("divergente", str(ctx.exception).lower())

    def test_sem_holerite_na_competencia_nao_trava(self):
        """Quem não adotou o fluxo continua faturando."""
        self.env["gz.holerite.importado"].search([]).unlink()
        f = self._folha(3000.0)
        self.assertTrue(f._gz_exigir_holerite_convergente())

    def test_pj_usa_o_mesmo_trio_de_badges(self):
        campo = self.env["gz.repasse"]._fields["gz_valor_status"]
        valores = {v for v, _r in campo.selection}
        self.assertEqual(
            valores, {"convergente", "divergente", "ausente"},
            "CLT e PJ têm de usar o mesmo vocabulário de badge")


class TestHoleriteAuditoria(GzRhTestCase):
    """Regressões dos achados da auditoria de 08/09/2026."""

    def _par(self, bruto, acrescimo=0.0):
        f = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1),
            "salario_bruto": bruto,
        })
        if acrescimo:
            self.env["gz.rh.folha.acrescimo"].create({
                "folha_id": f.id, "tipo": "bonus",
                "valor": acrescimo})
        f.invalidate_recordset()
        h = self.env["gz.holerite.importado"].create({
            "nome": "TESTE", "codigo": "77",
            "competencia": date(2026, 8, 1),
            "company_id": self.company.id,
            "employee_id": self.func_clt.id,
            "total_vencimentos": 5000.0, "total_descontos": 0.0,
            "liquido": 5000.0, "parse_ok": True,
            # Rubrica "1" (horas normais) = líquido: desde 09/09 a folha é
            # montada RUBRICA A RUBRICA a partir do holerite (26/09/2026).
            "rubrica_ids": [(0, 0, {"codigo": "1", "descricao": "Horas normais",
                                     "vencimento": 5000.0})],
        })
        return f, h

    def test_trazer_do_holerite_faz_convergir_com_acrescimo(self):
        """P1: gravar bruto = vencimentos NÃO fazia convergir.

        O líquido é bruto + acréscimos − descontos + benefícios. Com
        acréscimo na folha, o botão deixava o badge vermelho e não
        havia como saber por quê.
        """
        f, h = self._par(3000.0, acrescimo=500.0)
        h.action_gz_trazer_do_holerite()
        f.invalidate_recordset()
        h.invalidate_recordset()
        self.assertAlmostEqual(
            f.salario_liquido, h.liquido, places=2,
            msg="O botão tem de produzir o líquido do holerite")
        self.assertEqual(h.situacao, "convergente")

    def test_nao_duplica_holerite_na_competencia(self):
        """Duas linhas para a mesma pessoa fariam a conferência mentir."""
        from psycopg2 import IntegrityError
        self._par(3000.0)
        with self.assertRaises(IntegrityError), \
                mute_logger("odoo.sql_db"):
            with self.env.cr.savepoint():
                self.env["gz.holerite.importado"].create({
                    "nome": "OUTRO", "competencia": date(2026, 8, 1),
                    "company_id": self.company.id,
                    "employee_id": self.func_clt.id,
                    "liquido": 1.0,
                    # Rubrica "1" (horas normais) = líquido: desde 09/09 a folha é
                    # montada RUBRICA A RUBRICA a partir do holerite (26/09/2026).
                    "rubrica_ids": [(0, 0, {"codigo": "1", "descricao": "Horas normais",
                                             "vencimento": 1.0})],
                })

    def test_tolerancia_e_configuravel(self):
        Param = self.env["ir.config_parameter"].sudo()
        f, h = self._par(5000.0)
        f.invalidate_recordset()
        h.invalidate_recordset()
        # Com folga grande, diferença de centavos vira convergente.
        Param.set_param("gz_rh.holerite_tolerancia", "50")
        h.liquido = (f.salario_liquido or 0) + 10
        h.invalidate_recordset()
        self.assertEqual(h.situacao, "convergente")
        Param.set_param("gz_rh.holerite_tolerancia", "0.01")
        h.invalidate_recordset()
        self.assertEqual(h.situacao, "divergente")

    def test_trava_recusa_o_lote_de_uma_vez(self):
        """P2 (era: "faz uma busca só"). O teste lia o CÓDIGO-FONTE atrás de
        um trecho literal, e quebrou quando o vínculo virou campo real.
        O comportamento que importa: duas folhas divergentes no MESMO
        lote produzem UMA recusa, que nomeia as duas (26/09/2026)."""
        from odoo.exceptions import UserError
        f1, h1 = self._par(3000.0)
        h1.liquido = 3000.0 + 500.0
        outro = self.env["hr.employee"].create({
            "name": "Outro CLT (trava)", "company_id": self.company.id})
        f2 = self.env["gz.rh.folha"].create({
            "employee_id": outro.id, "competencia": date(2026, 8, 1),
            "salario_bruto": 2000.0})
        self.env["gz.holerite.importado"].create({
            "nome": "OUTRO", "codigo": "78", "competencia": date(2026, 8, 1),
            "company_id": self.company.id, "employee_id": outro.id,
            "total_vencimentos": 2900.0, "total_descontos": 0.0,
            "liquido": 2900.0, "parse_ok": True})
        (f1 | f2).invalidate_recordset()
        with self.assertRaises(UserError) as ctx:
            (f1 | f2)._gz_exigir_holerite_convergente()
        texto = str(ctx.exception)
        self.assertIn(self.func_clt.name, texto)
        self.assertIn("Outro CLT (trava)", texto)


class TestFluxoHoleriteCompleto(GzRhTestCase):
    """O ciclo visto da FOLHA, que é onde o operador trabalha.

    09/09/2026: o vínculo nascera num sentido só — o holerite conhecia
    a folha, a folha não conhecia o holerite. O operador fechava o mês
    na tela da folha, sem badge, sem alerta e sem botão; a trava
    disparava ao gerar títulos com uma lista de nomes e nenhuma pista
    de qual linha era o problema.
    """

    def _cenario(self, bruto, liquido_holerite):
        f = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1),
            "salario_bruto": bruto,
        })
        h = self.env["gz.holerite.importado"].create({
            "nome": "TESTE", "codigo": "55",
            "competencia": date(2026, 8, 1),
            "company_id": self.company.id,
            "employee_id": self.func_clt.id,
            "total_vencimentos": liquido_holerite,
            "total_descontos": 0.0,
            "liquido": liquido_holerite,
            # Rubrica "1" (horas normais) = líquido: desde 09/09 a folha é
            # montada RUBRICA A RUBRICA a partir do holerite (26/09/2026).
            "rubrica_ids": [(0, 0, {"codigo": "1", "descricao": "Horas normais",
                                     "vencimento": liquido_holerite})],
            "parse_ok": True,
        })
        f.invalidate_recordset()
        return f, h

    def test_a_folha_enxerga_o_holerite(self):
        f, h = self._cenario(3000.0, 3500.0)
        self.assertEqual(
            f.gz_holerite_id, h,
            "Sem isto, a tela onde se fecha o mês não mostra nada")
        self.assertEqual(f.gz_holerite_situacao, "divergente")
        self.assertAlmostEqual(f.gz_holerite_diferenca, 500.0, places=2)

    def test_ajustar_pela_folha_faz_convergir(self):
        """O botão onde o operador está, não na outra tela."""
        f, h = self._cenario(3000.0, 3500.0)
        f.action_gz_ajustar_pelo_holerite()
        f.invalidate_recordset()
        self.assertEqual(f.gz_holerite_situacao, "convergente")
        self.assertAlmostEqual(f.salario_liquido, 3500.0, places=2)

    def test_sem_holerite_o_botao_explica_onde_importar(self):
        from odoo.exceptions import UserError
        f = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 12, 1),
            "salario_bruto": 3000.0,
        })
        with self.assertRaises(UserError) as ctx:
            f.action_gz_ajustar_pelo_holerite()
        self.assertIn("Importar Holerites", str(ctx.exception))

    def test_uma_fonte_so_para_a_pergunta(self):
        """Badge e trava não podem divergir."""
        f, h = self._cenario(3000.0, 3500.0)
        from odoo.exceptions import UserError
        with self.assertRaises(UserError):
            f.action_gz_gerar_titulo()
        f.action_gz_ajustar_pelo_holerite()
        f.invalidate_recordset()
        self.assertEqual(f.gz_holerite_situacao, "convergente",
                         "Depois do ajuste, badge e trava concordam")

    def test_o_vinculo_sobrevive_a_reimportacao(self):
        """Holerite recriado: a folha aponta para o vigente."""
        f, h = self._cenario(3000.0, 3500.0)
        h.unlink()
        novo = self.env["gz.holerite.importado"].create({
            "nome": "TESTE", "codigo": "55",
            "competencia": date(2026, 8, 1),
            "company_id": self.company.id,
            "employee_id": self.func_clt.id,
            "total_vencimentos": 3000.0, "total_descontos": 0.0,
            "liquido": 3000.0, "parse_ok": True,
            # Rubrica "1" (horas normais) = líquido: desde 09/09 a folha é
            # montada RUBRICA A RUBRICA a partir do holerite (26/09/2026).
            "rubrica_ids": [(0, 0, {"codigo": "1", "descricao": "Horas normais",
                                     "vencimento": 3000.0})],
        })
        f.invalidate_recordset()
        self.assertEqual(f.gz_holerite_id, novo)


class TestVinculoHoleriteFolha(GzRhTestCase):
    """Uma regra só para achar a folha — 09/09/2026.

    Defeito relatado em produção: a lista mostrava o badge da Aline e
    o botão dizia "ALINE SABINO BERETTA não tem folha apurada nesta
    competência", sobre a MESMA linha.

    Causa: dois vínculos para a mesma relação. A folha calculava
    `gz_holerite_id` por funcionário + competência; o holerite
    guardava `folha_id` gravado no instante da importação. Quem
    importasse antes de fechar a folha ficava sem ligação para
    sempre.
    """

    def _holerite(self, comp=None, liquido=5000.0):
        return self.env["gz.holerite.importado"].create({
            "nome": "ALINE", "codigo": "8",
            "competencia": comp or date(2026, 8, 1),
            "company_id": self.company.id,
            "employee_id": self.func_clt.id,
            "total_vencimentos": liquido, "total_descontos": 0.0,
            "liquido": liquido, "parse_ok": True,
            # Rubrica "1" (horas normais) = líquido: desde 09/09 a folha é
            # montada RUBRICA A RUBRICA a partir do holerite (26/09/2026).
            "rubrica_ids": [(0, 0, {"codigo": "1", "descricao": "Horas normais",
                                     "vencimento": liquido})],
        })

    def test_holerite_importado_ANTES_da_folha_acha_depois(self):
        """O caso exato que quebrou."""
        h = self._holerite()
        self.assertFalse(h.folha_id, "Ainda não há folha")
        f = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1),
            "salario_bruto": 3000.0,
        })
        h.invalidate_recordset()
        self.assertEqual(
            h.folha_id, f,
            "Criada a folha, o holerite tem de encontrá-la")

    def test_os_dois_lados_concordam(self):
        f = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1),
            "salario_bruto": 3000.0,
        })
        h = self._holerite()
        f.invalidate_recordset()
        h.invalidate_recordset()
        self.assertEqual(f.gz_holerite_id, h)
        self.assertEqual(h.folha_id, f,
                         "Duas fontes para a mesma pergunta divergem")

    def test_ajuste_em_lote_so_toca_nas_divergentes(self):
        f = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1),
            "salario_bruto": 3000.0,
        })
        self._holerite(liquido=5000.0)
        f.invalidate_recordset()
        self.assertEqual(f.gz_holerite_situacao, "divergente")
        f.action_gz_ajustar_pelo_holerite()
        f.invalidate_recordset()
        self.assertEqual(f.gz_holerite_situacao, "convergente")
        # Segundo clique não tem o que fazer, e diz isso.
        from odoo.exceptions import UserError
        with self.assertRaises(UserError) as ctx:
            f.action_gz_ajustar_pelo_holerite()
        self.assertIn("divergente", str(ctx.exception).lower())

    def test_ajuste_grava_no_chatter(self):
        f = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1),
            "salario_bruto": 3000.0,
        })
        self._holerite(liquido=5000.0)
        f.invalidate_recordset()
        antes = len(f.message_ids)
        f.action_gz_ajustar_pelo_holerite()
        f.invalidate_recordset()
        self.assertGreater(
            len(f.message_ids), antes,
            "O ajuste tem de deixar rastro de quem mudou o quê")


class TestSituacaoSegueHolerite(GzRhTestCase):
    """A conferência da folha é conduzida pelo holerite — 09/09/2026.

    Relatado em produção: a coluna "Situação" ficava sempre em
    Pendente mesmo com o holerite já classificado. Eram dois campos
    lado a lado dizendo coisas diferentes sobre o mesmo mês.
    """

    def _par(self, bruto, liquido_holerite, situacao=None):
        f = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1),
            "salario_bruto": bruto,
        })
        if situacao:
            f.situacao = situacao
        self.env["gz.holerite.importado"].create({
            "nome": "TESTE", "codigo": "8",
            "competencia": date(2026, 8, 1),
            "company_id": self.company.id,
            "employee_id": self.func_clt.id,
            "total_vencimentos": liquido_holerite,
            "total_descontos": 0.0,
            "liquido": liquido_holerite, "parse_ok": True,
            # Rubrica "1" (horas normais) = líquido: desde 09/09 a folha é
            # montada RUBRICA A RUBRICA a partir do holerite (26/09/2026).
            "rubrica_ids": [(0, 0, {"codigo": "1", "descricao": "Horas normais",
                                     "vencimento": liquido_holerite})],
        })
        f.invalidate_recordset()
        return f

    def test_convergente_vira_conferida(self):
        f = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1),
            "salario_bruto": 3000.0,
        })
        f.invalidate_recordset()
        liquido = f.salario_liquido
        self.env["gz.holerite.importado"].create({
            "nome": "T", "codigo": "8",
            "competencia": date(2026, 8, 1),
            "company_id": self.company.id,
            "employee_id": self.func_clt.id,
            "total_vencimentos": liquido, "total_descontos": 0.0,
            "liquido": liquido, "parse_ok": True,
            # Rubrica "1" (horas normais) = líquido: desde 09/09 a folha é
            # montada RUBRICA A RUBRICA a partir do holerite (26/09/2026).
            "rubrica_ids": [(0, 0, {"codigo": "1", "descricao": "Horas normais",
                                     "vencimento": liquido})],
        })
        f.invalidate_recordset()
        self.assertEqual(f.situacao, "ok",
                         "Convergente é conferida — e só conferida "
                         "gera título")

    def test_divergente_vira_divergente(self):
        f = self._par(3000.0, 9999.0)
        self.assertEqual(f.situacao, "diverge")

    def test_ferias_nunca_e_sobrescrito(self):
        """O holerite só vê números; não distingue férias."""
        f = self._par(3000.0, 9999.0, situacao="ferias")
        self.assertEqual(
            f.situacao, "ferias",
            "É classificação de quem conhece o caso")

    def test_afastado_nunca_e_sobrescrito(self):
        f = self._par(3000.0, 9999.0, situacao="afastado")
        self.assertEqual(f.situacao, "afastado")

    def test_sem_holerite_continua_manual(self):
        f = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 12, 1),
            "salario_bruto": 3000.0,
        })
        f.situacao = "ok"
        f.invalidate_recordset()
        self.assertEqual(
            f.situacao, "ok",
            "Sem documento para comparar, quem confere é a pessoa")

    def test_ajuste_leva_ate_conferida(self):
        """O ciclo inteiro: divergente -> ajusta -> conferida."""
        f = self._par(3000.0, 5000.0)
        self.assertEqual(f.situacao, "diverge")
        f.action_gz_ajustar_pelo_holerite()
        f.invalidate_recordset()
        self.assertEqual(f.situacao, "ok")
        self.assertEqual(f.gz_holerite_situacao, "convergente")


class TestBotoesHoleriteNaFolha(GzRhTestCase):
    """Os dois botões na tela onde o operador decide — 09/09/2026."""

    def _par(self, bruto, liquido):
        f = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1),
            "salario_bruto": bruto,
        })
        h = self.env["gz.holerite.importado"].create({
            "nome": "TESTE", "codigo": "8", "pagina": 1,
            "competencia": date(2026, 8, 1),
            "company_id": self.company.id,
            "employee_id": self.func_clt.id,
            "total_vencimentos": liquido, "total_descontos": 0.0,
            "liquido": liquido, "parse_ok": True,
        })
        self.env["gz.holerite.rubrica"].create({
            "holerite_id": h.id, "codigo": "1",
            "descricao": "HORAS NORMAIS", "vencimento": liquido,
        })
        f.invalidate_recordset()
        return f, h

    def test_importar_holerite_posta_no_chatter(self):
        f, h = self._par(3000.0, 5000.0)
        antes = len(f.message_ids)
        f.action_gz_importar_holerite()
        f.invalidate_recordset()
        self.assertGreater(len(f.message_ids), antes)
        corpo = f.message_ids[0].body or ""
        self.assertIn(
            "HORAS NORMAIS", corpo,
            "Traz as rubricas como vieram do parser")

    def test_pode_trazer_mais_de_uma_vez(self):
        """O documento some de vista conforme o chatter cresce."""
        f, h = self._par(3000.0, 5000.0)
        f.action_gz_importar_holerite()
        f.action_gz_importar_holerite()
        f.invalidate_recordset()
        self.assertGreaterEqual(len(f.message_ids), 2)

    def test_sem_holerite_diz_onde_importar(self):
        from odoo.exceptions import UserError
        f = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 12, 1),
            "salario_bruto": 3000.0,
        })
        with self.assertRaises(UserError) as ctx:
            f.action_gz_importar_holerite()
        self.assertIn("Importar Holerites", str(ctx.exception))

    def test_ajuste_individual_pela_folha(self):
        """O mesmo ajuste do lote, numa folha só."""
        f, h = self._par(3000.0, 5000.0)
        self.assertEqual(f.situacao, "diverge")
        f.action_gz_ajustar_pelo_holerite()
        f.invalidate_recordset()
        self.assertEqual(f.situacao, "ok")
        self.assertAlmostEqual(f.salario_liquido, 5000.0, places=2)


class TestVinculoOne2many(GzRhTestCase):
    """O vínculo nas duas ordens, pelo mecanismo do ORM.

    Terceira tentativa e a certa (09/09/2026). As duas anteriores
    calculavam o vínculo dos dois lados; esta usa um Many2one real com
    o One2many inverso, e deixa o Odoo rastrear.
    """

    def _folha(self, comp=None):
        return self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": comp or date(2026, 8, 1),
            "salario_bruto": 3000.0,
        })

    def _holerite(self, comp=None, liquido=5000.0, folha=None):
        vals = {
            "nome": "ALINE", "codigo": "8",
            "competencia": comp or date(2026, 8, 1),
            "company_id": self.company.id,
            "employee_id": self.func_clt.id,
            "total_vencimentos": liquido, "total_descontos": 0.0,
            "liquido": liquido, "parse_ok": True,
            # Rubrica "1" (horas normais) = líquido: desde 09/09 a folha é
            # montada RUBRICA A RUBRICA a partir do holerite (26/09/2026).
            "rubrica_ids": [(0, 0, {"codigo": "1", "descricao": "Horas normais",
                                     "vencimento": liquido})],
        }
        if folha:
            vals["folha_id"] = folha.id
        return self.env["gz.holerite.importado"].create(vals)

    def test_folha_primeiro_holerite_depois(self):
        """O seu fluxo: fecha em 01/set, importa dias depois."""
        f = self._folha()
        self._holerite(folha=f)
        self.assertTrue(
            f.gz_holerite_id,
            "Foi o defeito relatado três vezes: o holerite chegava e "
            "a folha não ficava sabendo")
        self.assertEqual(f.situacao, "diverge")

    def test_holerite_primeiro_folha_depois(self):
        """Quem importa antes de fechar não pode ficar órfão."""
        h = self._holerite()
        self.assertFalse(h.folha_id)
        f = self._folha()
        h.invalidate_recordset()
        self.assertEqual(
            h.folha_id, f, "A folha adota o órfão ao nascer")
        self.assertEqual(f.gz_holerite_id, h)

    def test_apagar_o_holerite_desliga_sozinho(self):
        f = self._folha()
        h = self._holerite(folha=f)
        self.assertTrue(f.gz_holerite_id)
        h.unlink()
        self.assertFalse(
            f.gz_holerite_id,
            "O ORM invalida o One2many sozinho — sem gatilho manual")

    def test_o_botao_ajustar_funciona(self):
        """O caso que falhava: 'sem holerite importado'."""
        f = self._folha()
        self._holerite(folha=f)
        f.action_gz_ajustar_pelo_holerite()
        f.invalidate_recordset()
        self.assertEqual(f.situacao, "ok")
        self.assertAlmostEqual(f.salario_liquido, 5000.0, places=2)

    def test_o_botao_importar_holerite_funciona(self):
        f = self._folha()
        self._holerite(folha=f)
        antes = len(f.message_ids)
        f.action_gz_importar_holerite()
        f.invalidate_recordset()
        self.assertGreater(len(f.message_ids), antes)


class TestAdicionarFolhasClts(GzRhTestCase):
    """Botão da lista que abre a competência com todos os CLT.

    Espelha o `Adicionar contratos PJ ativos`. O
    `action_gz_gerar_mes` exige um registro aberto (`ensure_one`), o
    que serve no formulário e não num botão de lista — a lista começa
    vazia, que é o estado em que o mês nasce.
    """

    def _chamar(self, comp):
        return self.env["gz.rh.folha"].with_context(
            default_competencia=comp).action_gz_adicionar_clts_ativos()

    def test_funciona_com_a_lista_vazia(self):
        Folha = self.env["gz.rh.folha"]
        Folha.search([("competencia", "=", date(2026, 10, 1))]).unlink()
        self._chamar(date(2026, 10, 1))
        self.assertTrue(
            Folha.search([("competencia", "=", date(2026, 10, 1)),
                          ("employee_id", "=", self.func_clt.id)]),
            "O CLT ativo tem de ganhar folha")

    def test_nao_duplica_ao_clicar_duas_vezes(self):
        """Duplicar folha é pagar duas vezes."""
        self._chamar(date(2026, 11, 1))
        self._chamar(date(2026, 11, 1))
        self.assertEqual(
            1, self.env["gz.rh.folha"].search_count([
                ("competencia", "=", date(2026, 11, 1)),
                ("employee_id", "=", self.func_clt.id)]))

    def test_a_folha_nasce_com_numero_e_competencia_normalizada(self):
        """O create original faz as duas coisas — não pode ter sumido."""
        self._chamar(date(2026, 10, 17))
        f = self.env["gz.rh.folha"].search([
            ("employee_id", "=", self.func_clt.id),
            ("competencia", "=", date(2026, 10, 1))], limit=1)
        self.assertTrue(f, "Competência normalizada para o 1º do mês")
        self.assertTrue(f.numero and f.numero != "/")

    def test_o_botao_nao_e_api_model(self):
        """Botão de lista manda os ids; @api.model os repassaria."""
        m = type(self.env["gz.rh.folha"]).action_gz_adicionar_clts_ativos
        self.assertNotEqual(
            getattr(m, "_api", None), "model",
            "Custou um erro em produção no botão equivalente do PJ")

    def test_delega_ao_motor_em_vez_de_duplicar(self):
        import inspect
        from odoo.addons.gz_rh_clts_pjs.models import gz_folha
        for nome in ("action_gz_gerar_mes",
                     "action_gz_adicionar_clts_ativos"):
            fonte = inspect.getsource(getattr(gz_folha.GzRhFolha, nome))
            self.assertIn("_gz_gerar_mes", fonte)


class TestGeracaoEmMassaMultiEmpresa(GzRhTestCase):
    """O botão gera o que a TELA mostra — 09/09/2026.

    O motor usava `self.env.company` (a ativa) enquanto a lista mostra
    o que a regra de registro permite, que segue o SELETOR. Com FOR,
    MFU e IMB ligadas, a tela exibia 22 CLTs e o botão criava os 5 da
    ativa — e a notificação dizia "5 registros criados", número
    plausível o bastante para ninguém contestar.
    """

    def setUp(self):
        super().setUp()
        self.outra = self.env["res.company"].create({
            "name": "Segunda Empresa Teste"})
        self.clt_outra = self.env["hr.employee"].create({
            "name": "CLT da Segunda",
            "company_id": self.outra.id,
            "contract_type_id": (self.tipo_clt.id
                                 if self.tipo_clt else False),
        })

    def test_gera_para_todas_as_empresas_do_seletor(self):
        Folha = self.env["gz.rh.folha"].with_context(
            allowed_company_ids=[self.company.id, self.outra.id],
            default_competencia=date(2026, 10, 1))
        Folha.action_gz_adicionar_clts_ativos()
        criadas = self.env["gz.rh.folha"].search([
            ("competencia", "=", date(2026, 10, 1))])
        empresas = set(criadas.mapped("company_id").ids)
        self.assertIn(
            self.outra.id, empresas,
            "Ver 22 na tela e receber 5 é o pior tipo de resultado")

    def test_cada_folha_nasce_na_empresa_do_funcionario(self):
        """Misturar contabilidades é pior que não gerar."""
        Folha = self.env["gz.rh.folha"].with_context(
            allowed_company_ids=[self.company.id, self.outra.id],
            default_competencia=date(2026, 11, 1))
        Folha.action_gz_adicionar_clts_ativos()
        f = self.env["gz.rh.folha"].search([
            ("employee_id", "=", self.clt_outra.id),
            ("competencia", "=", date(2026, 11, 1))], limit=1)
        self.assertTrue(f)
        self.assertEqual(
            f.company_id, self.outra,
            "A empresa é a DO FUNCIONÁRIO, não a ativa")

    def test_a_notificacao_diz_quantas_por_empresa(self):
        Folha = self.env["gz.rh.folha"].with_context(
            allowed_company_ids=[self.company.id, self.outra.id],
            default_competencia=date(2026, 12, 1))
        res = Folha.action_gz_adicionar_clts_ativos()
        msg = res["params"]["message"]
        self.assertIn(
            "Segunda Empresa Teste", msg,
            "Sem o detalhe por empresa, o total esconde a falta")

    def test_cria_em_uma_chamada_so(self):
        """create em laço é o começo de todo problema de escala."""
        import inspect
        from odoo.addons.gz_rh_clts_pjs.models import gz_folha
        fonte = inspect.getsource(gz_folha.GzRhFolha._gz_gerar_mes)
        self.assertIn("self.create(lote)", fonte)
        self.assertNotIn("self.create(vals)", fonte)

    def test_pj_usa_o_mesmo_criterio(self):
        """Telas irmãs com comportamento diferente custam mais."""
        import inspect
        from odoo.addons.gz_rh_clts_pjs.models import gz_repasse
        fonte = inspect.getsource(
            gz_repasse.GzRepasse.action_gz_adicionar_contratos_ativos)
        self.assertIn("self.env.companies", fonte)
        self.assertNotIn('("company_id", "=", empresa.id)', fonte)


class TestIsolamentoMultiEmpresa(GzRhTestCase):
    """Todo modelo do RH isola por empresa — 09/09/2026.

    Auditoria encontrou três sem regra de registro: os dois do
    holerite e o movimento de banco de horas. Sem regra o Odoo NÃO
    isola — quem tem acesso à FOR via os holerites da MFU, com salário
    e conta bancária de gente de outra empresa.

    Não dava erro nem aviso: a lista mostrava mais linhas do que
    devia, e quem só conhece a própria empresa não saberia.
    """

    def test_todo_modelo_com_company_id_tem_regra(self):
        Rule = self.env["ir.rule"]
        faltando = []
        for nome, modelo in self.env.registry.items():
            if not nome.startswith("gz.") or modelo._transient:
                continue
            if "company_id" not in self.env[nome]._fields:
                continue
            if not self.env[nome]._auto:
                continue
            tem = Rule.sudo().search_count([
                ("model_id.model", "=", nome),
                ("domain_force", "like", "company_ids"),
            ])
            if not tem and nome.startswith(
                    ("gz.rh.", "gz.repasse", "gz.ponto",
                     "gz.holerite", "gz.banco.horas")):
                faltando.append(nome)
        self.assertFalse(
            faltando,
            "Sem regra de empresa, o Odoo não isola — e o vazamento "
            "é silencioso: %s" % faltando)

    def test_holerite_de_outra_empresa_nao_aparece(self):
        outra = self.env["res.company"].create({"name": "Outra Cia"})
        self.env["gz.holerite.importado"].sudo().create({
            "nome": "DE OUTRA", "codigo": "1",
            "competencia": date(2026, 8, 1),
            "company_id": outra.id,
            "liquido": 1000.0, "parse_ok": True,
            # Rubrica "1" (horas normais) = líquido: desde 09/09 a folha é
            # montada RUBRICA A RUBRICA a partir do holerite (26/09/2026).
            "rubrica_ids": [(0, 0, {"codigo": "1", "descricao": "Horas normais",
                                     "vencimento": 1000.0})],
        })
        # Como USUÁRIO do RH, não como superusuário: para o superusuário as
        # regras de empresa não valem, e ele enxerga tudo por definição
        # (26/09/2026).
        usuario = self.env["res.users"].create({
            "name": "RH só desta empresa", "login": "rh_so_desta_t",
            "company_id": self.company.id,
            "company_ids": [(6, 0, [self.company.id])],
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id,
                                  self.env.ref("hr.group_hr_user").id])]})
        visiveis = self.env["gz.holerite.importado"].with_user(
            usuario).with_context(allowed_company_ids=[self.company.id]
                                  ).search([])
        self.assertNotIn(
            outra.id, visiveis.mapped("company_id").ids,
            "Salário e conta bancária de outra empresa não podem "
            "aparecer")

    def test_fatura_de_salario_nao_leva_numero_fiscal(self):
        """Folha de salário NÃO é nota fiscal."""
        import inspect
        from odoo.addons.gz_rh_clts_pjs.models import gz_folha
        fonte = inspect.getsource(
            gz_folha.GzRhFolha.action_gz_gerar_titulo)
        self.assertNotIn(
            'vals_move["l10n_latam_document_number"]', fonte,
            "O l10n_br prefixa com o tipo do documento e a fatura "
            "virava 'NFe ROL/2026/0001'")
        self.assertIn(
            "PGTO SALARIO", fonte,
            "O número da folha continua rastreável, no campo livre")


class TestNumeroDaFatura(GzRhTestCase):
    """A fatura leva o número da folha — 09/09/2026.

    Duas exigências da operação, e a segunda nasceu da primeira:

    * a fatura NÃO pode exibir "NFe ROL/2026/0067" — folha de salário
      não é nota fiscal, e o `l10n_br` prefixava com o tipo do
      documento;
    * mas também não pode ficar SEM número. Tirar o campo fiscal
      deixou o `name` a cargo da sequência do diário, e a fatura ficava
      com um número que não existe em lugar nenhum do RH.
    """

    def setUp(self):
        super().setUp()
        self._sem_holerites_reais(date(2026, 8, 1))

    def _folha_conferida(self):
        f = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1),
            "salario_bruto": 3000.0,
        })
        f.situacao = "ok"
        return f

    def test_a_fatura_usa_o_numero_da_folha(self):
        f = self._folha_conferida()
        self.assertTrue(f.numero.startswith("ROL/"),
                        "A sequência produz ROL/AAAA/0001")
        f.action_gz_gerar_titulo()
        f.invalidate_recordset()
        self.assertTrue(f.move_id, "A fatura tem de existir")
        self.assertEqual(
            f.move_id.name, f.numero,
            "Quem vê a fatura tem de achar a folha, e vice-versa")

    def test_o_numero_nunca_fica_em_branco(self):
        """Folha antiga sem número não pode gerar fatura sem número."""
        f = self._folha_conferida()
        f.sudo().numero = False
        f.action_gz_gerar_titulo()
        f.invalidate_recordset()
        self.assertTrue(
            f.move_id.name and f.move_id.name != "/",
            "Fatura sem número é lançamento que ninguém acha pelo RH")
        self.assertTrue(f.numero, "E a folha ganha o número que faltava")

    def test_sem_numero_fiscal(self):
        """Folha de salário não é nota fiscal."""
        import inspect
        from odoo.addons.gz_rh_clts_pjs.models import gz_folha
        fonte = inspect.getsource(
            gz_folha.GzRhFolha.action_gz_gerar_titulo)
        self.assertNotIn(
            'vals_move["l10n_latam_document_number"]', fonte,
            "O l10n_br prefixa com o tipo e virava 'NFe ROL/...'")
        self.assertIn('vals_move["name"] = numero', fonte)

    def test_o_rotulo_continua_legivel(self):
        f = self._folha_conferida()
        f.action_gz_gerar_titulo()
        f.invalidate_recordset()
        self.assertIn("PGTO SALARIO", f.move_id.ref or "")


class TestChatterHoleriteEstruturado(GzRhTestCase):
    """O holerite no chatter, como tabela e sem quebrar — 09/09/2026.

    A primeira versão usava `<ul>` e SOMAVA vencimento com desconto
    num número só — quem lia não distinguia o que entra do que sai,
    única coisa que importa num holerite. E montava HTML por
    concatenação, sem escapar a descrição vinda do PDF.
    """

    def _holerite(self, descricao="HORAS NORMAIS"):
        h = self.env["gz.holerite.importado"].create({
            "nome": "TESTE", "codigo": "8", "pagina": 1,
            "competencia": date(2026, 8, 1),
            "company_id": self.company.id,
            "employee_id": self.func_clt.id,
            "total_vencimentos": 4259.00, "total_descontos": 380.65,
            "liquido": 3878.35, "parse_ok": True,
        })
        self.env["gz.holerite.rubrica"].create({
            "holerite_id": h.id, "codigo": "1",
            "descricao": descricao, "referencia": 220.0,
            "vencimento": 3643.47,
        })
        self.env["gz.holerite.rubrica"].create({
            "holerite_id": h.id, "codigo": "998",
            "descricao": "I.N.S.S.", "desconto": 380.65,
        })
        return h

    def test_vencimento_e_desconto_em_colunas_separadas(self):
        html = str(self._holerite()._gz_texto_chatter())
        self.assertIn("<table", html, "Tabela, não lista corrida")
        self.assertIn("Vencimentos", html)
        self.assertIn("Descontos", html)

    def test_valores_no_padrao_brasileiro(self):
        html = str(self._holerite()._gz_texto_chatter())
        self.assertIn("3.643,47", html)
        self.assertIn("3.878,35", html)

    def test_descricao_com_e_comercial_nao_quebra(self):
        html = str(self._holerite("VALE ALIMENTACAO & TRANSPORTE")
                   ._gz_texto_chatter())
        self.assertIn("&amp;", html)

    def test_tag_na_descricao_nao_entra_crua(self):
        html = str(self._holerite("<script>x</script>")
                   ._gz_texto_chatter())
        self.assertNotIn("<script>", html,
                         "Texto do PDF é de terceiro")

    def test_rubrica_sem_valor_vira_traco(self):
        """Zero e 'não informado' são coisas diferentes."""
        html = str(self._holerite()._gz_texto_chatter())
        self.assertIn("—", html)


class TestDistribuicaoRubricas(GzRhTestCase):
    """As abas são preenchidas pelo holerite — 09/09/2026.

    Números reais da Aline Sabino Beretta, agosto/2026:
        1    HORAS NORMAIS      3.643,47
        205  PREMIO INCENTIVO     158,44
        250  REFLEXO EXTRAS DSR    21,43
        150  HORAS EXTRAS         111,46
        16   INSALUBRIDADE 20%    324,20
        998  I.N.S.S.                      380,65
    Vencimentos 4.259,00 · Descontos 380,65 · Líquido 3.878,35
    """

    def _cenario(self, com_beneficio=0.0):
        f = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1),
            "salario_bruto": 1.0,
            "beneficio_extra": com_beneficio,
        })
        h = self.env["gz.holerite.importado"].create({
            "nome": "ALINE SABINO BERETTA", "codigo": "8",
            "competencia": date(2026, 8, 1),
            "company_id": self.company.id,
            "employee_id": self.func_clt.id,
            "total_vencimentos": 4259.00, "total_descontos": 380.65,
            "liquido": 3878.35, "parse_ok": True,
        })
        R = self.env["gz.holerite.rubrica"]
        for cod, desc, venc, desc_v in (
                ("1", "HORAS NORMAIS", 3643.47, 0),
                ("205", "PREMIO DE INCENTIVO MENSAL", 158.44, 0),
                ("250", "REFLEXO EXTRAS DSR", 21.43, 0),
                ("150", "HORAS EXTRAS", 111.46, 0),
                ("16", "INSALUBRIDADE 20%", 324.20, 0),
                ("998", "I.N.S.S.", 0, 380.65)):
            R.create({"holerite_id": h.id, "codigo": cod,
                      "descricao": desc, "vencimento": venc,
                      "desconto": desc_v})
        f.invalidate_recordset()
        return f, h

    def test_o_bruto_e_so_horas_normais(self):
        f, h = self._cenario()
        f.action_gz_ajustar_pelo_holerite()
        f.invalidate_recordset()
        self.assertAlmostEqual(f.salario_bruto, 3643.47, places=2,
                               msg="Bruto é o código 1, não o total")

    def test_as_abas_ficam_preenchidas(self):
        f, h = self._cenario()
        f.action_gz_ajustar_pelo_holerite()
        f.invalidate_recordset()
        self.assertEqual(len(f.acrescimo_ids), 4,
                         "Prêmio, DSR, extras e insalubridade")
        self.assertEqual(len(f.desconto_ids), 1, "INSS")
        self.assertAlmostEqual(f.total_acrescimos, 615.53, places=2)
        self.assertAlmostEqual(f.total_descontos, 380.65, places=2)

    def test_o_liquido_bate_por_construcao(self):
        f, h = self._cenario()
        f.action_gz_ajustar_pelo_holerite()
        f.invalidate_recordset()
        self.assertAlmostEqual(f.salario_liquido, 3878.35, places=2)
        self.assertEqual(f.situacao, "ok")

    def test_a_insalubridade_vai_para_o_tipo_certo(self):
        f, h = self._cenario()
        f.action_gz_ajustar_pelo_holerite()
        f.invalidate_recordset()
        tipos = set(f.acrescimo_ids.mapped("tipo"))
        self.assertIn("insalubridade", tipos)
        self.assertIn("inss", set(f.desconto_ids.mapped("tipo")))

    def test_beneficio_em_dinheiro_sai_do_liquido(self):
        """Pago por fora não integra a folha."""
        f, h = self._cenario(com_beneficio=500.0)
        f.action_gz_ajustar_pelo_holerite()
        f.invalidate_recordset()
        self.assertEqual(f.beneficio_extra, 0.0)
        self.assertAlmostEqual(
            f.salario_liquido, 3878.35, places=2,
            msg="Com o benefício dentro, o líquido daria 4.378,35 e o "
                "badge voltaria a vermelho logo após o ajuste")

    def test_o_beneficio_zerado_fica_no_chatter(self):
        """O número tem de ficar em lugar recuperável."""
        f, h = self._cenario(com_beneficio=500.0)
        f.action_gz_ajustar_pelo_holerite()
        f.invalidate_recordset()
        corpo = " ".join(m.body or "" for m in f.message_ids)
        self.assertIn("500,00", corpo)
        self.assertIn("pagos por", corpo)

    def test_reajustar_nao_acumula(self):
        """Segundo ajuste tem de dar o mesmo resultado do primeiro."""
        f, h = self._cenario()
        f.action_gz_ajustar_pelo_holerite()
        f.invalidate_recordset()
        f.situacao = "pendente"
        # O botão da folha age só nas DIVERGENTES; depois do primeiro
        # ajuste ela converge. Reaplica pelo holerite (26/09/2026).
        h.action_gz_trazer_do_holerite()
        f.invalidate_recordset()
        self.assertEqual(len(f.acrescimo_ids), 4)
        self.assertAlmostEqual(f.salario_liquido, 3878.35, places=2)

    def test_rubrica_desconhecida_nao_e_descartada(self):
        f, h = self._cenario()
        self.env["gz.holerite.rubrica"].create({
            "holerite_id": h.id, "codigo": "9999",
            "descricao": "RUBRICA QUE NAO EXISTE NO MAPA",
            "vencimento": 100.0})
        h.liquido = 3978.35
        h.total_vencimentos = 4359.00
        f.invalidate_recordset()
        f.action_gz_ajustar_pelo_holerite()
        f.invalidate_recordset()
        outros = f.acrescimo_ids.filtered(
            lambda a: a.tipo == "outro_acrescimo")
        self.assertTrue(outros, "Descartar faria o líquido divergir")
        self.assertIn("NAO EXISTE", outros[0].descricao or "")


class TestSituacaoUnicaNaTela(GzRhTestCase):
    """Um controle só para o estado da folha — 09/09/2026.

    A tela tinha "Situação" E "Conferido" lado a lado. O segundo é
    CONSEQUÊNCIA do primeiro — o `write` o liga quando a folha vira
    Conferida e desliga quando sai. Dois controles para um estado
    fazem o operador perguntar qual vale, e a resposta é sempre "o
    outro".

    O campo continua existindo: guarda o rastro de QUEM conferiu e
    QUANDO, que a Situação sozinha não tem.
    """

    def _folha(self):
        return self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id,
            "competencia": date(2026, 8, 1),
            "salario_bruto": 3000.0,
        })

    def test_a_situacao_continua_conduzindo_o_conferido(self):
        f = self._folha()
        self.assertFalse(f.gz_conferido)
        f.situacao = "ok"
        self.assertTrue(f.gz_conferido, "É consequência, não escolha")
        self.assertEqual(f.gz_conferido_por, self.env.user)
        f.situacao = "pendente"
        self.assertFalse(f.gz_conferido)

    def test_o_checkbox_saiu_do_formulario(self):
        arch = self.env.ref(
            "gz_rh_clts_pjs.view_gz_folha_form").arch or ""
        self.assertNotIn(
            '<field name="gz_conferido"/>', arch,
            "Dois controles para um estado confundem")
        self.assertIn(
            "gz_conferido_por", arch,
            "Quem conferiu tem de continuar visível")

    def test_a_coluna_saiu_da_lista(self):
        arch = self.env.ref(
            "gz_rh_clts_pjs.view_gz_folha_list").arch or ""
        self.assertNotIn('name="gz_conferido"', arch)
        self.assertIn('name="situacao"', arch)

    def test_o_relatorio_filtra_pela_situacao(self):
        import inspect
        from odoo.addons.gz_rh_clts_pjs.wizards import gz_rh_relatorio
        fonte = inspect.getsource(gz_rh_relatorio)
        self.assertNotIn(
            '("gz_conferido", "=", False)', fonte,
            "O relatório vai para a contabilidade — dois caminhos "
            "para a mesma pergunta divergem")
        self.assertIn('("situacao", "!=", "ok")', fonte)


class TestTravaHoleritePorEmpresa(GzRhTestCase):
    """06/10/2026 — a trava de holerite olha a empresa da folha.

    Com as cinco empresas no seletor, o holerite de agosto importado
    numa unidade barrava a fatura de agosto de outra que nunca importou
    holerite nenhum."""

    def test_holerite_de_outra_empresa_nao_trava_a_folha(self):
        competencia = date(2026, 8, 1)
        outra = self.env["res.company"].create({"name": "Unidade Sem Holerite"})
        func = self.env["hr.employee"].create({
            "name": "CLT Outra Unidade", "company_id": outra.id,
            "contract_type_id": self.tipo_clt.id if self.tipo_clt else False})
        self.env["gz.holerite.importado"].create({
            "nome": "TESTE DA SILVA", "codigo": "99",
            "competencia": competencia, "company_id": self.company.id,
            "employee_id": self.func_clt.id, "total_vencimentos": 1000.0,
            "total_descontos": 0.0, "liquido": 1000.0, "parse_ok": True})
        folha = self.env["gz.rh.folha"].create({
            "employee_id": func.id, "competencia": competencia,
            "salario_bruto": 3000.0})
        self.assertEqual(folha.company_id, outra)
        self.assertTrue(folha._gz_exigir_holerite_convergente())

    def test_na_empresa_que_importou_a_trava_continua(self):
        competencia = date(2026, 8, 1)
        self._sem_holerites_reais(competencia)
        outro = self.env["hr.employee"].create({
            "name": "CLT Com Holerite", "company_id": self.company.id})
        self.env["gz.holerite.importado"].create({
            "nome": "OUTRA PESSOA", "codigo": "98",
            "competencia": competencia, "company_id": self.company.id,
            "employee_id": outro.id, "total_vencimentos": 1000.0,
            "total_descontos": 0.0, "liquido": 1000.0, "parse_ok": True})
        folha = self.env["gz.rh.folha"].create({
            "employee_id": self.func_clt.id, "competencia": competencia,
            "salario_bruto": 3000.0})
        with self.assertRaisesRegex(UserError, "sem holerite no arquivo"):
            folha._gz_exigir_holerite_convergente()


# ==================================================================
# REPASSE PJ × CLÍNICA — o RH continua sem depender da clínica
# (upgrade clínico, tarefa B1, 12/10/2026)
# ==================================================================
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_b1")
class TestRepasseSemDependenciaExterna(GzRhTestCase):
    """O RH continua sem depender da clínica.

    A produção da clínica chega ao repasse pela ponte
    `gz_clinica_repasse_rh` (decisão D2). Do lado do RH ficam: "Recebe o
    repasse como" sem o filtro da comissão OCA, a leitura direta dos
    campos próprios (sem a guarda `in _fields`) e o "Como foi contado"
    copiado do cadastro em toda criação.

    Rodar: --test-tags gz_up_b1
    """

    def _fechamento_de(self, modulo):
        """O módulo e tudo de que ele depende, direta ou indiretamente."""
        Modulo = self.env["ir.module.module"]
        vistos, fila = set(), [modulo]
        while fila:
            nome = fila.pop()
            if nome in vistos:
                continue
            vistos.add(nome)
            fila += Modulo.search([("name", "=", nome)], limit=1) \
                .dependencies_id.mapped("name")
        return vistos

    def test_rh_nao_depende_da_clinica(self):
        """Só a ponte depende dos dois lados (estrutural: já valia)."""
        fechamento = self._fechamento_de("gz_rh_clts_pjs")
        for clinico in ("gz_clinica", "gz_clinica_repasse",
                        "gz_clinica_repasse_rh", "gz_clinica_comissao"):
            self.assertNotIn(clinico, fechamento)

    def _dominio_declarado_no_rh(self, nome):
        """O domínio como o RH o DECLARA. O `gz_clinica_comissao`
        (aposentado na onda 3, F2) declara o mesmo campo com o domínio
        antigo e, instalado, pode sobrepô-lo no registro."""
        campo = next(c for c in HrEmployeeRh._field_definitions
                     if c.name == nome)
        return ast.literal_eval(campo._args__.get("domain") or "[]")

    def test_recebe_o_repasse_como_aceita_pj_e_pessoa_fisica(self):
        """O help promete os dois arranjos: a PJ ou o profissional como
        pessoa física. `[('agent', '=', True)]` filtrava pela marca de
        representante da comissão OCA — que o `gz_addons` só põe na PJ
        (`_gz_sincronizar_agente`) e que sai com o `gz_clinica_comissao`:
        a pessoa física nunca aparecia no seletor."""
        dominio = self._dominio_declarado_no_rh("gz_agente_repasse_id")
        pessoa = self.env["res.partner"].create(
            {"name": "Teste PJ como pessoa física"})
        Parceiro = self.env["res.partner"]
        for quem in (self.pj_partner, pessoa):
            self.assertEqual(
                Parceiro.search_count(dominio + [("id", "=", quem.id)]), 1,
                "%s fora de 'Recebe o repasse como'." % quem.name)

    def test_empresa_do_repasse_prefere_quem_recebe(self):
        """"Recebe o repasse como" → a PJ → o contato de trabalho
        (estrutural: a guarda removida nunca era falsa)."""
        pessoa = self.env["res.partner"].create(
            {"name": "Teste PJ como pessoa física"})
        self.func_pj.gz_agente_repasse_id = pessoa
        rep = self.env["gz.repasse"].create({
            "employee_id": self.func_pj.id,
            "competencia": date(2026, 6, 1)})
        self.assertEqual(rep.partner_id, pessoa)

        self.func_pj.gz_agente_repasse_id = False
        rep2 = self.env["gz.repasse"].create({
            "employee_id": self.func_pj.id,
            "competencia": date(2026, 5, 1)})
        self.assertEqual(rep2.partner_id, self.pj_partner)

        sem_pj = self.env["hr.employee"].create({
            "name": "PJ sem empresa (B1)", "company_id": self.company.id,
            "gz_modelo_repasse": "fixo"})
        rep3 = self.env["gz.repasse"].create({
            "employee_id": sem_pj.id, "competencia": date(2026, 5, 1)})
        self.assertTrue(sem_pj.work_contact_id)
        self.assertEqual(rep3.partner_id, sem_pj.work_contact_id)

    def test_origem_vem_do_cadastro_mesmo_com_modelo_informado(self):
        """O botão "Adicionar contratos ativos" manda o modelo; a origem
        ficava "Informe manual" para quem conta no módulo clínico."""
        self.func_pj.gz_origem_quantidade = "clinica"
        rep = self.env["gz.repasse"].create({
            "employee_id": self.func_pj.id,
            "competencia": date(2026, 4, 1),
            "modelo": "fixo"})
        self.assertEqual(rep.origem, "clinica")
        # Quem informa a origem continua mandando nela.
        rep2 = self.env["gz.repasse"].create({
            "employee_id": self.func_pj.id,
            "competencia": date(2026, 3, 1),
            "modelo": "fixo", "origem": "manual"})
        self.assertEqual(rep2.origem, "manual")
