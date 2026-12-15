# -*- coding: utf-8 -*-
"""Valores por unidade (`gz.pj.valor`) e o repasse por unidade — 04/12/2026.

Os valores esperados são calculados à mão, com os acordos reais:
* Jebsen: Ortopedia R$ 1.740,19 por período na MFU, R$ 1.776,32 na ICA;
  direção técnica R$ 4.300/mês na MFU e na IMB;
* Gamal: Vascular R$ 1.740,19 por período; direção técnica R$ 4.300 na ICA e
  R$ 2.500 na GPR (na MFU, sem direção técnica);
* reajuste 1.600,00 → 1.676,32 (+4,77%) → 1.740,19.

Vermelho no código antigo (19.0.36.12.0): o modelo não existe; o repasse da
ICA sai com o valor do cadastro (1.600,00); a direção técnica não entra; a
unidade só com direção técnica não apura ("total zerado"); dois repasses do
mesmo PJ em unidades diferentes no mesmo mês são acusados como duplicados.
"""
from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install", "gz_rh_valores")
class TestPjValor(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.for_ = cls.env.company
        moeda = cls.for_.currency_id
        Empresa = cls.env["res.company"]
        cls.mfu = Empresa.create({"name": "MFU teste", "currency_id": moeda.id})
        cls.ica = Empresa.create({"name": "ICA teste", "currency_id": moeda.id})
        cls.imb = Empresa.create({"name": "IMB teste", "currency_id": moeda.id})
        cls.gpr = Empresa.create({"name": "GPR teste", "currency_id": moeda.id})
        cls.todas = cls.for_ | cls.mfu | cls.ica | cls.imb | cls.gpr
        tipo_pj = cls.env.ref("gz_addons.contract_type_pj")
        pj = cls.env["res.partner"].create({
            "name": "Clínica do Jebsen Ltda", "is_company": True})
        cls.jebsen = cls.env["hr.employee"].create({
            "name": "Jebsen Teste", "company_id": cls.for_.id,
            "contract_type_id": tipo_pj.id, "gz_pj_partner_id": pj.id,
            "gz_modelo_repasse": "fixo_variavel", "gz_valor_turno": 1600.0})
        cls.gamal = cls.env["hr.employee"].create({
            "name": "Gamal Teste", "company_id": cls.for_.id,
            "contract_type_id": tipo_pj.id, "gz_pj_partner_id": pj.id})
        cls.sem_tabela = cls.env["hr.employee"].create({
            "name": "Sem Tabela Teste", "company_id": cls.for_.id,
            "contract_type_id": tipo_pj.id, "gz_pj_partner_id": pj.id,
            "gz_modelo_repasse": "fixo_variavel", "gz_valor_turno": 1087.62})
        cls.Valor = cls.env["gz.pj.valor"]
        cls.com_ponte = "especialidade_id" in cls.Valor._fields
        cls.ortopedia = cls.vascular = False
        if cls.com_ponte:
            Esp = cls.env["gz.clinica.especialidade"]
            cls.ortopedia = Esp.create({"name": "Ortopedia (teste valores)"})
            cls.vascular = Esp.create({"name": "Vascular (teste valores)"})
        cls.comp = date(2026, 12, 1)

    # ------------------------------------------------------------------
    def _linha(self, emp, unidade, valor, inicio=date(2026, 1, 1), fim=None,
               tipo="especialidade", forma="turno", especialidade=None,
               descricao=None):
        vals = {
            "employee_id": emp.id, "company_id": unidade.id, "tipo": tipo,
            "forma": forma, "valor": valor, "vigencia_inicio": inicio,
            "vigencia_fim": fim,
        }
        if tipo == "especialidade":
            if self.com_ponte:
                vals["especialidade_id"] = (especialidade or self.ortopedia).id
            else:
                vals["descricao"] = descricao or "Ortopedia"
        elif descricao:
            vals["descricao"] = descricao
        return self.Valor.create(vals)

    def _dt(self, emp, unidade, valor, inicio=date(2026, 1, 1)):
        return self._linha(emp, unidade, valor, inicio=inicio,
                           tipo="direcao_tecnica", forma="mensal")

    def _repasse(self, emp, unidade, comp=None, **kw):
        vals = {"employee_id": emp.id, "company_id": unidade.id,
                "competencia": comp or self.comp}
        vals.update(kw)
        return self.env["gz.repasse"].create(vals)

    def _tabela_jebsen(self):
        self._linha(self.jebsen, self.mfu, 1740.19)
        self._linha(self.jebsen, self.ica, 1776.32)
        self._dt(self.jebsen, self.mfu, 4300.0)
        self._dt(self.jebsen, self.imb, 4300.0)

    def _tabela_gamal(self):
        for unidade in (self.mfu, self.ica, self.gpr):
            self._linha(self.gamal, unidade, 1740.19,
                        especialidade=self.vascular, descricao="Vascular")
        self._dt(self.gamal, self.ica, 4300.0)
        self._dt(self.gamal, self.gpr, 2500.0)

    # ------------------------------------------------------------------
    # Precedência linha × padrão
    # ------------------------------------------------------------------
    def test_linha_da_unidade_vence_o_padrao_do_cadastro(self):
        self._tabela_jebsen()
        ica = self._repasse(self.jebsen, self.ica, qtd_turnos=4)
        self.assertEqual(ica.valor_turno, 1776.32)
        self.assertEqual(ica.modelo, "fixo_variavel")
        self.assertEqual(ica.valor_total, 7105.28, "4 × 1.776,32")
        # FOR: o profissional tem tabela, mas não linha na FOR → padrão.
        casa = self._repasse(self.jebsen, self.for_, qtd_turnos=1)
        self.assertEqual(casa.valor_turno, 1600.0)
        self.assertFalse(casa.gz_valor_ids)

    def test_sem_tabela_nada_muda(self):
        rep = self._repasse(self.sem_tabela, self.for_, qtd_turnos=2)
        self.assertEqual(rep.valor_turno, 1087.62)
        self.assertEqual(rep.modelo, "fixo_variavel")
        self.assertEqual(rep.valor_total, 2175.24)
        self.assertFalse(rep.gz_valor_ids)
        self.assertFalse(rep.acrescimo_ids)

    def test_valor_explicito_de_quem_chama_e_respeitado(self):
        self._tabela_jebsen()
        rep = self._repasse(self.jebsen, self.ica, valor_turno=1500.0)
        self.assertEqual(rep.valor_turno, 1500.0)

    def test_aviso_quando_a_tabela_difere_do_padrao(self):
        self._linha(self.jebsen, self.ica, 1776.32,
                    inicio=date(2020, 1, 1))
        aviso = self.jebsen.gz_valores_aviso
        self.assertIn("ICA teste", aviso)
        self.assertIn("R$ 1.776,32", aviso)
        self.assertIn("R$ 1.600,00", aviso)
        self._linha(self.jebsen, self.mfu, 1600.0, inicio=date(2020, 1, 1))
        self.assertNotIn("MFU teste", self.jebsen.gz_valores_aviso,
                         "igual ao padrão: sem aviso")

    # ------------------------------------------------------------------
    # Regras da linha
    # ------------------------------------------------------------------
    def test_sobreposicao_bloqueada(self):
        self._linha(self.jebsen, self.ica, 1740.19, inicio=date(2026, 1, 1),
                    fim=date(2026, 6, 30))
        with self.assertRaises(ValidationError):
            self._linha(self.jebsen, self.ica, 1776.32,
                        inicio=date(2026, 6, 1))
        # Encostada (começa no dia seguinte): pode.
        self._linha(self.jebsen, self.ica, 1776.32, inicio=date(2026, 7, 1))
        # Outra unidade, outra forma, outra função: podem.
        self._linha(self.jebsen, self.mfu, 1740.19)
        self._linha(self.jebsen, self.ica, 120.0, forma="atendimento")
        self._dt(self.jebsen, self.ica, 4300.0)
        with self.assertRaises(ValidationError):
            self._dt(self.jebsen, self.ica, 2500.0, inicio=date(2026, 3, 1))

    def test_regras_da_linha(self):
        with self.assertRaises(ValidationError):
            self._linha(self.jebsen, self.ica, 0.0)
        with self.assertRaises(ValidationError):
            self._linha(self.jebsen, self.ica, 4300.0,
                        tipo="direcao_tecnica", forma="turno")
        with self.assertRaises(ValidationError):
            self._linha(self.jebsen, self.ica, 300.0, tipo="outro",
                        forma="mensal")
        with self.assertRaises(ValidationError):
            self._linha(self.jebsen, self.ica, 100.0,
                        inicio=date(2026, 5, 1), fim=date(2026, 4, 30))
        clt = self.env["hr.employee"].create({
            "name": "CLT Teste", "company_id": self.for_.id,
            "contract_type_id": self.env.ref("gz_addons.contract_type_clt").id})
        with self.assertRaises(ValidationError):
            self._linha(clt, self.ica, 100.0)

    # ------------------------------------------------------------------
    # Vigência e reajuste
    # ------------------------------------------------------------------
    def test_reajuste_encerra_e_cria(self):
        velha = self._linha(self.jebsen, self.ica, 1600.0)
        wiz = self.env["gz.pj.valor.reajuste"].create({
            "valor_ids": [(6, 0, velha.ids)], "data": date(2026, 6, 1),
            "modo": "percentual", "percentual": 4.77})
        wiz.action_aplicar()
        self.assertEqual(velha.vigencia_fim, date(2026, 5, 31))
        self.assertEqual(velha.valor, 1600.0, "o valor antigo não muda")
        nova = self.Valor.valor_vigente(self.jebsen, self.ica,
                                        date(2026, 6, 1), "especialidade")
        self.assertEqual(nova.valor, 1676.32, "1.600 × 1,0477")
        self.assertEqual(nova.vigencia_inicio, date(2026, 6, 1))
        self.assertFalse(nova.vigencia_fim)
        # Segundo reajuste, por valor.
        wiz = self.env["gz.pj.valor.reajuste"].create({
            "valor_ids": [(6, 0, nova.ids)], "data": date(2026, 10, 1),
            "modo": "valor", "valor_novo": 1740.19})
        wiz.action_aplicar()
        valores = [self.Valor.valor_vigente(
            self.jebsen, self.ica, date(2026, m, 1), "especialidade").valor
            for m in (5, 6, 9, 10)]
        self.assertEqual(valores, [1600.0, 1676.32, 1676.32, 1740.19])

    def test_reajuste_pelo_cadastro_pega_as_vigentes(self):
        self._tabela_jebsen()
        wiz = self.env["gz.pj.valor.reajuste"].with_context(
            default_employee_id=self.jebsen.id).create({
                "data": date(2026, 6, 1), "percentual": 10.0})
        self.assertEqual(len(wiz.valor_ids), 2,
                         "sugere só a especialidade (MFU e ICA), não a DT")

    def test_competencia_no_meio_da_troca_vale_o_dia_primeiro(self):
        velha = self._linha(self.jebsen, self.ica, 1676.32)
        self.env["gz.pj.valor.reajuste"].create({
            "valor_ids": [(6, 0, velha.ids)], "data": date(2026, 6, 15),
            "modo": "valor", "valor_novo": 1740.19}).action_aplicar()
        junho = self._repasse(self.jebsen, self.ica, comp=date(2026, 6, 1))
        julho = self._repasse(self.jebsen, self.ica, comp=date(2026, 7, 1))
        self.assertEqual(junho.valor_turno, 1676.32,
                         "em 1º/06 ainda valia o antigo")
        self.assertEqual(julho.valor_turno, 1740.19)
        self.assertFalse(self.Valor.valor_vigente(
            self.jebsen, self.mfu, date(2026, 6, 1), "especialidade"))

    # ------------------------------------------------------------------
    # Direção técnica
    # ------------------------------------------------------------------
    def test_direcao_tecnica_entra_como_acrescimo(self):
        self._tabela_gamal()
        ica = self._repasse(self.gamal, self.ica, qtd_turnos=2)
        gpr = self._repasse(self.gamal, self.gpr, qtd_turnos=2)
        mfu = self._repasse(self.gamal, self.mfu, qtd_turnos=2)
        dt_ica = ica.acrescimo_ids.filtered(lambda a: a.tipo == "direcao_tecnica")
        self.assertEqual(dt_ica.mapped("valor"), [4300.0])
        self.assertEqual(dt_ica.descricao, "Direção técnica")
        self.assertEqual(gpr.acrescimo_ids.mapped("valor"), [2500.0])
        self.assertFalse(mfu.acrescimo_ids, "MFU: sem direção técnica")
        # Bruto 2 × 1.740,19 = 3.480,38; o que se paga e a nota cobra soma a DT.
        self.assertEqual(ica.valor_total, 3480.38)
        self.assertEqual(ica._gz_total_apuravel(), 7780.38)
        self.assertEqual(gpr._gz_total_apuravel(), 5980.38)
        self.assertEqual(ica.valor_liquido, 7780.38)

    def test_unidade_so_com_direcao_tecnica_apura(self):
        self._tabela_jebsen()
        imb = self._repasse(self.jebsen, self.imb)
        self.assertEqual(imb.valor_total, 0.0)
        imb.action_apurar()
        self.assertEqual(imb.state, "apurado")
        self.assertEqual(imb._gz_total_apuravel(), 4300.0)

    def test_apurar_nao_devolve_acrescimo_apagado_a_mao(self):
        self._tabela_gamal()
        ica = self._repasse(self.gamal, self.ica, qtd_turnos=1)
        ica.acrescimo_ids.unlink()        # mês sem direção técnica
        ica.action_apurar()
        self.assertFalse(ica.acrescimo_ids)
        ica.action_voltar_rascunho()
        ica.action_gz_atualizar_valores()
        self.assertEqual(ica.acrescimo_ids.mapped("valor"), [4300.0],
                         "o botão explícito devolve")

    # ------------------------------------------------------------------
    # Repasse fechado não muda
    # ------------------------------------------------------------------
    def test_repasse_conferido_nao_e_alterado(self):
        self._tabela_jebsen()
        rep = self._repasse(self.jebsen, self.ica, qtd_turnos=3)
        rep.action_apurar()
        rep.action_conferir()
        linha = rep.gz_valor_ids.filtered(lambda l: l.forma == "turno")
        # A linha que pagou não muda de valor nem some.
        with self.assertRaises(UserError):
            linha.valor = 1900.0
        with self.assertRaises(UserError):
            linha.unlink()
        with self.assertRaises(UserError):
            linha.vigencia_fim = date(2026, 11, 30)
        # Reajuste daqui para a frente pode.
        self.env["gz.pj.valor.reajuste"].create({
            "valor_ids": [(6, 0, linha.ids)], "data": date(2027, 1, 1),
            "modo": "valor", "valor_novo": 1850.0}).action_aplicar()
        rep._gz_aplicar_valores_combinados("tudo")
        self.assertEqual(rep.valor_turno, 1776.32)
        self.assertEqual(rep.state, "conferido")
        with self.assertRaises(UserError):
            rep.action_gz_atualizar_valores()
        # Gravar o mesmo valor (a tela manda o registro inteiro) não é mudança.
        linha.write({"valor": 1776.32, "company_id": self.ica.id})

    # ------------------------------------------------------------------
    # Duplicidade e geração da competência
    # ------------------------------------------------------------------
    def test_unidades_diferentes_nao_sao_duplicidade(self):
        self._tabela_jebsen()
        ica = self._repasse(self.jebsen, self.ica)
        mfu = self._repasse(self.jebsen, self.mfu)
        self.assertFalse(ica.gz_duplicado)
        self.assertFalse(mfu.gz_duplicado)
        outra = self._repasse(self.jebsen, self.ica)
        self.assertTrue(outra.gz_duplicado, "a mesma unidade duas vezes, sim")

    def test_gerar_competencia_com_previa(self):
        self._tabela_jebsen()
        Gerar = self.env["gz.repasse.gerar"].with_context(
            allowed_company_ids=self.todas.ids)
        wiz = Gerar.create({"competencia": date(2026, 12, 10)})
        previa = {(l.employee_id, l.company_id): l for l in wiz.linha_ids}
        self.assertEqual(previa[(self.jebsen, self.ica)].valor_turno, 1776.32)
        self.assertEqual(previa[(self.jebsen, self.imb)].valor_acrescimos,
                         4300.0)
        self.assertNotIn((self.jebsen, self.for_), previa,
                         "com tabela, só as unidades com linha vigente")
        self.assertEqual(previa[(self.sem_tabela, self.for_)].origem_valores,
                         "cadastro")
        self.assertFalse(self.env["gz.repasse"].search([
            ("employee_id", "=", self.jebsen.id)]), "prévia não cria")
        wiz.action_gerar()
        criados = self.env["gz.repasse"].search([
            ("employee_id", "=", self.jebsen.id),
            ("competencia", "=", self.comp)])
        self.assertEqual(set(criados.mapped("company_id").ids),
                         {self.mfu.id, self.ica.id, self.imb.id})
        self.assertEqual(criados.filtered(
            lambda r: r.company_id == self.mfu).acrescimo_ids.mapped("valor"),
            [4300.0])
        # Segunda vez: nada de novo.
        wiz2 = Gerar.create({"competencia": self.comp})
        self.assertFalse(wiz2.linha_ids.filtered(
            lambda l: l.employee_id == self.jebsen and l.situacao == "criar"))
        self.assertEqual(set(wiz2.linha_ids.filtered(
            lambda l: l.employee_id == self.jebsen).mapped("situacao")),
            {"existe"})

    def test_unidade_fora_do_seletor_nao_gera(self):
        self._tabela_jebsen()
        plano = self.env["gz.repasse"]._gz_plano_competencia(
            self.comp, self.for_ | self.ica)
        situacoes = {(i["employee"], i["company"]): i["situacao"]
                     for i in plano}
        self.assertEqual(situacoes[(self.jebsen, self.ica)], "criar")
        self.assertEqual(situacoes[(self.jebsen, self.mfu)], "fora_seletor")

    # ------------------------------------------------------------------
    # Acesso
    # ------------------------------------------------------------------
    def test_usuario_sem_grupo_nao_le(self):
        self._tabela_jebsen()
        comum = new_test_user(self.env, login="sem_rh_valores",
                              groups="base.group_user",
                              company_id=self.for_.id,
                              company_ids=[(6, 0, self.todas.ids)])
        with self.assertRaises(AccessError):
            self.Valor.with_user(comum).search([]).read(["valor"])

    def test_regra_unidade_da_linha_ou_do_profissional(self):
        self._tabela_jebsen()
        rh_ica = new_test_user(self.env, login="rh_ica_valores",
                               groups="base.group_user,hr.group_hr_user",
                               company_id=self.ica.id,
                               company_ids=[(6, 0, self.ica.ids)])
        vistas = self.Valor.with_user(rh_ica).with_context(
            allowed_company_ids=self.ica.ids).search([
                ("employee_id", "=", self.jebsen.id)])
        self.assertEqual(vistas.mapped("company_id"), self.ica,
                         "a ICA vê só o que é dela")
        rh_for = new_test_user(self.env, login="rh_for_valores",
                               groups="base.group_user,hr.group_hr_user",
                               company_id=self.for_.id,
                               company_ids=[(6, 0, self.for_.ids)])
        vistas = self.Valor.with_user(rh_for).with_context(
            allowed_company_ids=self.for_.ids).search([
                ("employee_id", "=", self.jebsen.id)])
        self.assertEqual(len(vistas), 4,
                         "a FOR (unidade do cadastro) vê todas as linhas")

    def test_regra_do_mcp_semeada(self):
        if "ai.tool.access" not in self.env:
            self.skipTest("gz_mcp ausente")
        from odoo.addons.gz_rh_clts_pjs.hooks import gz_semear_acessos_mcp
        gz_semear_acessos_mcp(self.env, nomes={"gz.pj.valor"})
        regra = self.env["ai.tool.access"].sudo().with_context(
            active_test=False).search([("model_id.model", "=", "gz.pj.valor")])
        self.assertTrue(regra.allow_read and regra.allow_update)
        self.assertFalse(regra.allow_delete)

    # ------------------------------------------------------------------
    # Achados da revisão (REV-1 a REV-10, 04/12/2026)
    # ------------------------------------------------------------------
    def test_reajuste_entre_criar_e_apurar_nao_paga_duas_vezes(self):
        """REV-1: a DT e o turno reajustados no próprio mês, depois de criado
        o repasse: o "Apurar" troca, não soma."""
        turno = self._linha(self.gamal, self.ica, 1740.19,
                            especialidade=self.vascular, descricao="Vascular")
        dt = self._dt(self.gamal, self.ica, 4300.0)
        rep = self._repasse(self.gamal, self.ica, qtd_turnos=1)
        # A troca vale no 1º/12: encerra em 30/11 e cria a partir de 1º/12.
        for linha, novo in ((dt, 4500.0), (turno, 1800.0)):
            self.env["gz.pj.valor.reajuste"].create({
                "valor_ids": [(6, 0, linha.ids)], "data": date(2026, 12, 1),
                "modo": "valor", "valor_novo": novo}).action_aplicar()
        rep.action_apurar()
        self.assertEqual(rep.acrescimo_ids.mapped("valor"), [4500.0])
        self.assertEqual(rep.valor_turno, 1800.0)
        self.assertEqual(rep._gz_total_apuravel(), 6300.0, "1.800 + 4.500")

    def test_valor_digitado_a_mao_nao_e_desfeito_no_apurar(self):
        self._tabela_jebsen()
        rep = self._repasse(self.jebsen, self.ica, qtd_turnos=1)
        rep.valor_turno = 1500.0                     # ajuste do mês
        rep.action_apurar()
        self.assertEqual(rep.valor_turno, 1500.0)

    def test_duplicar_repasse_nao_dobra_a_direcao_tecnica(self):
        """REV-2."""
        self._tabela_gamal()
        rep = self._repasse(self.gamal, self.ica, qtd_turnos=1)
        copia = rep.copy()
        self.assertEqual(copia.acrescimo_ids.mapped("valor"), [4300.0])

    def test_analista_de_rh_atualiza_valores(self):
        """REV-3: o analista (sem excluir acréscimo pela ACL) atualiza o
        repasse cuja DT mudou."""
        dt = self._dt(self.gamal, self.ica, 4300.0)
        self._linha(self.gamal, self.ica, 1740.19,
                    especialidade=self.vascular, descricao="Vascular")
        rep = self._repasse(self.gamal, self.ica, qtd_turnos=1)
        self.env["gz.pj.valor.reajuste"].create({
            "valor_ids": [(6, 0, dt.ids)], "data": date(2026, 12, 1),
            "modo": "valor", "valor_novo": 4500.0}).action_aplicar()
        analista = new_test_user(
            self.env, login="analista_rh_valores",
            groups="base.group_user,hr.group_hr_user",
            company_id=self.for_.id, company_ids=[(6, 0, self.todas.ids)])
        rep.with_user(analista).with_context(
            allowed_company_ids=self.todas.ids).action_gz_atualizar_valores()
        self.assertEqual(rep.acrescimo_ids.mapped("valor"), [4500.0])

    def test_filtro_vigentes(self):
        """REV-4: o filtro padrão do menu (`= True`, que chega como `in`)."""
        atual = self._linha(self.jebsen, self.ica, 1776.32,
                            inicio=date(2020, 1, 1))
        velha = self._linha(self.jebsen, self.mfu, 1600.0,
                            inicio=date(2019, 1, 1), fim=date(2019, 12, 31))
        achadas = self.Valor.search([("vigente_hoje", "=", True),
                                     ("employee_id", "=", self.jebsen.id)])
        self.assertEqual(achadas, atual)
        fora = self.Valor.search([("vigente_hoje", "=", False),
                                  ("employee_id", "=", self.jebsen.id)])
        self.assertEqual(fora, velha)
        self.assertEqual(self.Valor.search([
            ("vigente_hoje", "!=", True),
            ("employee_id", "=", self.jebsen.id)]), velha)

    def test_cadastro_fora_do_seletor_aparece_na_previa(self):
        """REV-5: a FOR desmarcada não faz o PJ dela sumir do plano."""
        self._tabela_jebsen()
        rh_ica = new_test_user(self.env, login="rh_ica_plano",
                               groups="base.group_user,hr.group_hr_user",
                               company_id=self.ica.id,
                               company_ids=[(6, 0, self.ica.ids)])
        plano = self.env["gz.repasse"].with_user(rh_ica).with_context(
            allowed_company_ids=self.ica.ids)._gz_plano_competencia(
                self.comp, self.ica)
        jebsen = [i for i in plano if i["employee"].id == self.jebsen.id]
        self.assertTrue(jebsen)
        self.assertEqual({i["situacao"] for i in jebsen}, {"cadastro_fora"})

    def test_repasse_fechado_nao_troca_linhas_pela_api(self):
        """REV-7."""
        self._tabela_jebsen()
        rep = self._repasse(self.jebsen, self.ica, qtd_turnos=1)
        rep.action_apurar()
        with self.assertRaises(UserError):
            rep.write({"gz_valor_ids": [(5, 0, 0)]})

    def test_valor_novo_unico_para_funcoes_diferentes_e_recusado(self):
        """REV-9."""
        self._tabela_jebsen()
        linhas = self.Valor.search([("employee_id", "=", self.jebsen.id),
                                    ("company_id", "=", self.mfu.id)])
        self.assertEqual(len(linhas), 2)
        wiz = self.env["gz.pj.valor.reajuste"].create({
            "valor_ids": [(6, 0, linhas.ids)], "data": date(2026, 6, 1),
            "modo": "valor", "valor_novo": 1800.0})
        with self.assertRaises(UserError):
            wiz.action_aplicar()

    def test_apagar_linha_de_rascunho_leva_o_acrescimo(self):
        """REV-10: sem erro de banco."""
        dt = self._dt(self.gamal, self.ica, 4300.0)
        rep = self._repasse(self.gamal, self.ica)
        self.assertTrue(rep.acrescimo_ids)
        self.assertEqual(rep.valor_liquido, 4300.0)
        dt.unlink()
        rep.invalidate_recordset()
        self.assertFalse(rep.acrescimo_ids)
        self.assertEqual(rep.valor_liquido, 0.0, "REV2-2: o líquido acompanha")

    # ------------------------------------------------------------------
    # Reauditoria (REV-7 e REV2-1 a REV2-7)
    # ------------------------------------------------------------------
    def test_reabrir_o_repasse_nao_solta_a_linha(self):
        """REV-7: apurado uma vez, a linha não muda nem com o repasse reaberto."""
        self._tabela_jebsen()
        rep = self._repasse(self.jebsen, self.ica, qtd_turnos=1)
        rep.action_apurar()
        rep.action_voltar_rascunho()
        linha = rep.gz_valor_ids.filtered(lambda l: l.forma == "turno")
        with self.assertRaises(UserError):
            linha.valor = 1900.0

    def test_so_direcao_tecnica_na_tabela_mantem_a_unidade_do_cadastro(self):
        """REV2-1: a tabela só com a DT noutra unidade não some com o
        repasse do atendimento, que é o do cadastro."""
        self._dt(self.sem_tabela, self.ica, 2500.0)
        plano = self.env["gz.repasse"]._gz_plano_competencia(
            self.comp, self.todas)
        unidades = {i["company"] for i in plano
                    if i["employee"] == self.sem_tabela}
        self.assertEqual(unidades, {self.for_, self.ica})

    def test_dt_corrigida_na_linha_chega_pelo_atualizar(self):
        """REV2-3."""
        dt = self._dt(self.gamal, self.ica, 4300.0)
        rep = self._repasse(self.gamal, self.ica)
        dt.valor = 4400.0                     # rascunho: a linha ainda corrige
        rep.action_gz_atualizar_valores()
        self.assertEqual(rep.acrescimo_ids.mapped("valor"), [4400.0])

    def test_repasse_do_cadastro_nao_marca_linha_que_nao_usou(self):
        """REV2-4: nascido do cadastro antes da carga da tabela, o repasse
        fica com o valor do cadastro e não trava a linha nova."""
        rep = self._repasse(self.jebsen, self.ica, qtd_turnos=1)
        self.assertEqual(rep.valor_turno, 1600.0)
        linha = self._linha(self.jebsen, self.ica, 1776.32)
        rep.action_apurar()
        self.assertEqual(rep.valor_turno, 1600.0, "valor digitado/vindo do "
                         "cadastro não é trocado pelo Apurar")
        self.assertNotIn(linha, rep.gz_valor_ids)
        linha.valor = 1780.0                  # continua corrigível

    def test_cadastro_fora_com_repasse_existente_diz_que_existe(self):
        """REV2-7 e REV2-5."""
        self._tabela_jebsen()
        self._repasse(self.jebsen, self.ica)
        rh_ica = new_test_user(self.env, login="rh_ica_existe",
                               groups="base.group_user,hr.group_hr_user",
                               company_id=self.ica.id,
                               company_ids=[(6, 0, self.ica.ids)])
        plano = self.env["gz.repasse"].with_user(rh_ica).with_context(
            allowed_company_ids=self.ica.ids)._gz_plano_competencia(
                self.comp, self.ica)
        item = [i for i in plano if i["employee"].id == self.jebsen.id][0]
        self.assertEqual(item["situacao"], "existe")
        self.assertEqual(item["resumo"]["valores"]["valor_turno"], 1776.32)

    def test_liquido_acompanha_acrescimo_e_desconto(self):
        """Vermelho no 19.0.36.12.0: dois `@api.depends` empilhados no
        `_compute_totais_pj` deixavam o líquido gravado parado."""
        rep = self._repasse(self.sem_tabela, self.for_, qtd_turnos=2)
        self.assertEqual(rep.valor_liquido, 2175.24)
        rep.write({"desconto_ids": [(0, 0, {"tipo": "irrf", "valor": 32.63})],
                   "acrescimo_ids": [(0, 0, {"tipo": "bonus", "valor": 100.0})]})
        self.assertEqual(rep.total_descontos, 32.63)
        self.assertEqual(rep.total_acrescimos, 100.0)
        self.assertEqual(rep.valor_liquido, 2242.61, "2.175,24 + 100 − 32,63")
